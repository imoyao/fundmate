# -*- coding: utf-8 -*-
"""银行理财目录落库与本地检索（#3407 二期）。

为什么值得单测：这张表是「把付费接口变成一次性成本」的全部依据，它的错法都是**静默**的——

1. **份额合并**：``symbol`` 若退回产品登记编码，A/B/C 三款会并成一条持仓（市值碰巧对、
   收益与费率必错），且不会报任何错。
2. **详情被清空**：目录同步若用 ``INSERT OR REPLACE``，每次刷新都会把用户补过的到期日
   抹成 NULL —— 一期「封闭式按到期日结算」随之失效，且界面上只表现为「到期日没了」。
3. **单位错位**：业绩基准若在落库时乘 100，展示层再拼一个「%」就变成 900%。
4. **通配符未转义**：用户输入 ``50%`` 会变成「50 开头任意」，把整库都搜出来。
"""

import json
from datetime import date, datetime

import pytest

from app.models.bank_wealth_product import BankWealthProduct
from app.services.bank import bank_wealth_store as store

#: 实测行（2026-12-03 采样，招银理财 002 号 C 款）
_WIDE_ROW = {
    '统计日期': '2026-12-02',
    '产品ID': '80039020',
    '产品登记编码': 'Z7001620000047',
    '产品名称': '招银理财招睿青葵系列一年定开002号固定收益类理财计划C款',
    '发行机构': '招银理财有限责任公司',
    '机构类型': '全国性银行',
    '运作模式': '开放式',
    '募集方式': '公募',
    '投资类型一级': '固定收益类',
    '投资类型二级': '固收+权益+衍生品',
    '期限类型': '2年以上',
    '风险等级': '中低',
    '币种': '人民币',
    '存续余额(亿元)': 12.34,
    '近1月年化收益率': 0.88,
    '近1年最大回撤率': None,
    '写入时间': '2026-12-02T22:47:39',
}

#: 同一登记编码的另外两个份额（A/B 款，金牛代码不同）
_WIDE_ROW_A = {**_WIDE_ROW, '产品ID': '80039021', '产品名称': '招银理财…002号…A款', '存续余额(亿元)': 3.0}
_WIDE_ROW_B = {**_WIDE_ROW, '产品ID': '80039022', '产品名称': '招银理财…002号…B款', '存续余额(亿元)': 1.0}

_DETAIL_ROW = {
    '金牛代码': 80039020,
    '产品登记编码': 'Z7001620000047',
    '产品代码': '301080C',
    '产品名称': '招银理财招睿青葵系列一年定开002号固定收益类理财计划C款',
    '产品名称简称（新华）': '招睿青葵系列一年定开002号C款',
    '产品状态(在售、存续、终止等)': '运行期',
    '产品成立日期': '20191025',
    '产品到期日': '20291025',
    '业绩比较基准下限': 0.9,
    '业绩比较基准上限': 1.9,
    '业绩基准描述': '83.5%×中债-新综合全价（1年以下）指数收益率',
    '产品最低持有期(或投资运作周期)带单位': '1年',
    '开放周期': '每年',
    '最低认购金额（万元）': 0.01,
    '产品销售对象（个人、机构）': '机构',
    '产品发行机构名称': '招银理财有限责任公司',
    '产品风险等级': '中低',
}


def _all(db):
    return db.query(BankWealthProduct).order_by(BankWealthProduct.symbol).all()


# ── 字段映射 ─────────────────────────────────────────────────────────────


def test_wide_row_maps_chinese_fields(db):
    store.upsert_wide_rows(db, [_WIDE_ROW])

    row = store.get_by_symbol(db, '80039020')
    assert row is not None
    # 金牛代码上游是整数，落库必须转 str —— positions.symbol 是字符串，类型混用会静默失配
    assert isinstance(row.symbol, str)
    assert row.reg_code == 'Z7001620000047'
    assert row.name.endswith('C款')
    assert row.issuer == '招银理财有限责任公司'
    assert row.operation_mode == '开放式'
    assert row.invest_type == '固定收益类'
    assert row.risk_level == '中低'
    assert row.balance_yi == pytest.approx(12.34)
    assert row.snapshot_date == date(2026, 12, 2)
    assert row.synced_at is not None


def test_metrics_go_into_json(db):
    store.upsert_wide_rows(db, [_WIDE_ROW])

    row = store.get_by_symbol(db, '80039020')
    metrics = json.loads(row.metrics_json)
    assert metrics['近1月年化收益率'] == pytest.approx(0.88)
    # 上游给 null 的指标不入 JSON（存 null 等于「算出来是 0」的错觉）
    assert '近1年最大回撤率' not in metrics


def test_rows_without_symbol_are_dropped(db):
    """身份键为空会让所有无编码产品并成一行 —— 宁可少一条，也不能静默合并两笔钱。"""
    assert store.upsert_wide_rows(db, [{**_WIDE_ROW, '产品ID': None}]) == 0
    assert _all(db) == []


def test_rows_without_name_are_dropped(db):
    assert store.upsert_wide_rows(db, [{**_WIDE_ROW, '产品名称': '   '}]) == 0
    assert _all(db) == []


# ── 份额类别（用户裁定：与基金同等对待，一类份额一条持仓） ────────────────


def test_share_classes_are_separate_rows(db):
    """A/B/C 三款登记编码相同、金牛代码不同 ⇒ 三行，不是一行。"""
    store.upsert_wide_rows(db, [_WIDE_ROW, _WIDE_ROW_A, _WIDE_ROW_B])

    rows = _all(db)
    assert [r.symbol for r in rows] == ['80039020', '80039021', '80039022']
    # 登记编码三行相同：它是产品级字段，不能当身份键
    assert {r.reg_code for r in rows} == {'Z7001620000047'}
    assert len({r.name for r in rows}) == 3


def test_search_by_reg_code_returns_all_share_classes(db):
    """用户手里只有说明书上的登记编码 ⇒ 粘进来要能看到三个份额。"""
    store.upsert_wide_rows(db, [_WIDE_ROW, _WIDE_ROW_A, _WIDE_ROW_B])

    got = store.search_local(db, 'Z7001620000047')

    assert len(got) == 3
    assert all(g['code'].startswith('80039') for g in got)


# ── upsert 语义（详情列不能被目录刷新抹掉） ──────────────────────────────


def test_catalog_refresh_keeps_detail_columns(db):
    """目录同步只写目录列；已补的到期日/状态/基准必须原样保留。

    这条是 ``INSERT OR REPLACE`` 与 ``ON CONFLICT DO UPDATE`` 的分水岭：
    前者是删行再插，宽表没有的列一律变 NULL —— 用户补过的到期日会凭空消失。
    """
    store.upsert_wide_rows(db, [_WIDE_ROW])
    store.upsert_detail(db, store._detail_row_to_values(_DETAIL_ROW))

    # 次日快照刷新：余额变了
    store.upsert_wide_rows(db, [{**_WIDE_ROW, '存续余额(亿元)': 99.9}])

    row = store.get_by_symbol(db, '80039020')
    assert row.balance_yi == pytest.approx(99.9)  # 目录列更新
    assert row.maturity_date == date(2029, 10, 25)  # 详情列保留
    assert row.status == '运行期'
    assert row.product_code == '301080C'
    assert row.detail_fetched_at is not None


def test_upsert_is_idempotent(db):
    store.upsert_wide_rows(db, [_WIDE_ROW])
    store.upsert_wide_rows(db, [_WIDE_ROW])

    assert len(_all(db)) == 1


# ── 详情映射 ─────────────────────────────────────────────────────────────


def test_detail_maps_dates_and_status(db):
    values = store._detail_row_to_values(_DETAIL_ROW)
    store.upsert_detail(db, values)

    row = store.get_by_symbol(db, '80039020')
    assert row.status == '运行期'
    assert row.established_on == date(2019, 10, 25)
    assert row.maturity_date == date(2029, 10, 25)
    assert row.min_holding == '1年'
    assert row.sale_target == '机构'


def test_benchmark_kept_as_percentage_points(db):
    """上游 0.9 表示 0.9%（对应描述里的 0.0090~0.0190）——落库不乘 100，换算归展示层。"""
    store.upsert_wide_rows(db, [_WIDE_ROW])
    store.upsert_detail(db, store._detail_row_to_values(_DETAIL_ROW))

    row = store.get_by_symbol(db, '80039020')
    assert row.bench_low == pytest.approx(0.9)
    assert row.bench_high == pytest.approx(1.9)


def test_detail_creates_row_when_catalog_missing(db):
    """用户直接手填编码（目录里没有）时，详情仍要能落下来。"""
    store.upsert_detail(db, store._detail_row_to_values(_DETAIL_ROW))

    row = store.get_by_symbol(db, '80039020')
    assert row is not None
    assert row.name.endswith('C款')


# ── 哨兵与数值宽容 ───────────────────────────────────────────────────────


def test_maturity_sentinel_becomes_none():
    """2099-12-31 是「无固定期限」，不是真实到期日（否则「距到期」显示两万多天）。"""
    assert store.normalize_date('20991231') is None
    assert store.normalize_date('2099-12-31') is None


def test_normalize_date_parses_both_formats():
    assert store.normalize_date('20291025') == date(2029, 10, 25)
    assert store.normalize_date('2029-10-25') == date(2029, 10, 25)
    assert store.normalize_date(None) is None
    assert store.normalize_date('not-a-date') is None
    # 不猜：非法月日不抛异常，返回 None
    assert store.normalize_date('20291345') is None


# ── 本地检索 ─────────────────────────────────────────────────────────────


def test_search_local_matches_name_and_issuer(db):
    store.upsert_wide_rows(db, [_WIDE_ROW])

    assert store.search_local(db, '青葵')
    assert store.search_local(db, '招银理财')


def test_search_local_escapes_like_wildcards(db):
    """用户输入 ``%`` 不能变成「任意」——否则一次搜索返回整库。"""
    store.upsert_wide_rows(
        db,
        [
            {**_WIDE_ROW, '产品ID': '1', '产品名称': '50%折扣专享'},
            {**_WIDE_ROW, '产品ID': '2', '产品名称': '50X折扣专享'},
        ],
    )

    got = store.search_local(db, '50%')

    assert [g['code'] for g in got] == ['1']


def test_search_local_orders_by_balance_desc(db):
    store.upsert_wide_rows(db, [_WIDE_ROW_B, _WIDE_ROW])

    got = store.search_local(db, '招银理财')

    assert [g['code'] for g in got] == ['80039020', '80039022']


def test_search_local_requires_two_chars(db):
    store.upsert_wide_rows(db, [_WIDE_ROW])

    assert store.search_local(db, '招') == []


def test_candidate_carries_detail_ready_flag(db):
    store.upsert_wide_rows(db, [_WIDE_ROW])
    assert store.search_local(db, '青葵')[0]['extra']['detail_ready'] is False

    store.upsert_detail(db, store._detail_row_to_values(_DETAIL_ROW))
    item = store.search_local(db, '青葵')[0]
    assert item['extra']['detail_ready'] is True
    assert item['extra']['maturity_date'] == '2029-10-25'
    assert item['extra']['reg_code'] == 'Z7001620000047'


# ── 详情补全的缓存语义 ───────────────────────────────────────────────────


def test_ensure_detail_skips_upstream_when_cached(db, monkeypatch):
    """补过一次就不再计费 —— 这是「11 万只产品、每只一生一次」的成本承诺。"""
    store.upsert_wide_rows(db, [_WIDE_ROW])
    store.upsert_detail(db, store._detail_row_to_values(_DETAIL_ROW))

    def _boom(*_a, **_kw):
        raise AssertionError('已缓存却仍打上游')

    monkeypatch.setattr(store, 'fetch_detail', _boom)

    row = store.ensure_detail(db, '80039020')
    assert row.maturity_date == date(2029, 10, 25)


def test_ensure_detail_fetches_once_when_missing(db, monkeypatch):
    store.upsert_wide_rows(db, [_WIDE_ROW])
    calls = []

    def _fake(symbol, timeout=0):
        calls.append(symbol)
        return _DETAIL_ROW

    monkeypatch.setattr(store, 'fetch_detail', _fake)

    row = store.ensure_detail(db, '80039020')

    assert calls == ['80039020']
    assert row.maturity_date == date(2029, 10, 25)
    # 第二次直接命中缓存
    store.ensure_detail(db, '80039020')
    assert calls == ['80039020']


def test_ensure_detail_returns_row_on_upstream_failure(db, monkeypatch):
    """上游失败不能让搜索候选消失 —— 返回目录行（缺详情），不是 None。"""
    store.upsert_wide_rows(db, [_WIDE_ROW])
    monkeypatch.setattr(store, 'fetch_detail', lambda *_a, **_kw: None)

    row = store.ensure_detail(db, '80039020')

    assert row is not None
    assert row.maturity_date is None
    assert row.detail_fetched_at is None


# ── 同步编排 ─────────────────────────────────────────────────────────────


def test_sync_snapshot_follows_next_offset(db, monkeypatch):
    """翻页必须以上游 ``下一页offset`` 为准：服务端会按 900KB 预算收敛单页条数。"""
    pages = {
        0: {'记录': [_WIDE_ROW], '满足条件总数': 2, '下一页offset': 1},
        1: {'记录': [_WIDE_ROW_A], '满足条件总数': 2, '下一页offset': 2},
        2: {'记录': [], '满足条件总数': 2},
    }
    seen = []

    def _fake(offset=0, **_kw):
        seen.append(offset)
        return pages.get(offset)

    monkeypatch.setattr(store, 'fetch_wide_page', _fake)

    stats = store.sync_snapshot(db)

    assert seen == [0, 1, 2]
    assert stats['rows'] == 2
    assert stats['completed'] is True
    assert len(_all(db)) == 2


def test_sync_snapshot_stops_when_offset_not_advancing(db, monkeypatch):
    """上游分页元信息异常时不能死循环 —— 每页都是一次计费。"""
    monkeypatch.setattr(
        store,
        'fetch_wide_page',
        lambda offset=0, **_kw: {'记录': [_WIDE_ROW], '满足条件总数': 999, '下一页offset': 0},
    )

    stats = store.sync_snapshot(db, max_pages=5)

    assert stats['pages'] == 1
    assert stats['completed'] is False


def test_sync_snapshot_respects_max_pages(db, monkeypatch):
    monkeypatch.setattr(
        store,
        'fetch_wide_page',
        lambda offset=0, **_kw: {'记录': [_WIDE_ROW], '满足条件总数': 10**6, '下一页offset': offset + 1},
    )

    stats = store.sync_snapshot(db, max_pages=3)

    assert stats['pages'] == 3


def test_sync_keyword_persists_rows(db, monkeypatch):
    monkeypatch.setattr(
        store,
        'fetch_wide_page',
        lambda **_kw: {'记录': [_WIDE_ROW], '满足条件总数': 1},
    )

    assert store.sync_keyword(db, '招银理财') == 1
    assert store.get_by_symbol(db, '80039020') is not None


def test_sync_keyword_ignores_short_keyword(db, monkeypatch):
    def _boom(**_kw):
        raise AssertionError('单字符不该打上游')

    monkeypatch.setattr(store, 'fetch_wide_page', _boom)

    assert store.sync_keyword(db, '招') == 0


def test_last_synced_at_reflects_latest_write(db):
    store.upsert_wide_rows(db, [_WIDE_ROW])

    assert isinstance(store.last_synced_at(db), datetime)
