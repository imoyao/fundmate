# -*- coding: utf-8 -*-
"""目录搜索 Provider 的编排与成本纪律（#3407 二期）。

这张网盯的不是「能不能搜到」，而是**会不会多花钱**：

- 本地已命中却仍打上游 ⇒ 每次敲字 0.1 分；
- 同一个搜不到的关键词每次都打上游 ⇒ 用户随手打的错字在持续计费；
- 上游故障时每次搜索都等一次超时 ⇒ 界面卡住且继续失败计费。

三条都由「先本地、再定向补一次、之后记忆」的顺序保证，故逐条钉住。
"""

import json

import pytest

from app.services.bank import bank_wealth_catalog as catalog
from app.services.bank import bank_wealth_store as store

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
    '期限类型': '2年以上',
    '风险等级': '中低',
    '币种': '人民币',
    '存续余额(亿元)': 12.34,
    '写入时间': '2026-12-02T22:47:39',
}


@pytest.fixture(autouse=True)
def clean_state():
    catalog.reset_state()
    yield
    catalog.reset_state()


@pytest.fixture
def wired(db, monkeypatch):
    """默认装配：凭据可用、上游返回给定行；返回记录调用的列表。"""
    monkeypatch.setattr(store, 'is_configured', lambda _p: True)
    calls = []

    def _wire(rows, error=None):
        def _fake(**kwargs):
            calls.append(kwargs)
            if error:
                raise error
            return {'记录': rows, '满足条件总数': len(rows)}

        monkeypatch.setattr(store, 'fetch_wide_page', _fake)
        return calls

    return _wire


def test_local_hit_never_calls_upstream(db, wired):
    """目录里已有 ⇒ 一次上游都不该打（这是本期的全部意义）。"""
    calls = wired([_WIDE_ROW])
    store.upsert_wide_rows(db, [_WIDE_ROW])

    got = catalog.search_catalog_provider(db, '青葵')

    assert [g['code'] for g in got] == ['80039020']
    assert calls == []


def test_miss_fetches_once_and_persists(db, wired):
    calls = wired([_WIDE_ROW])

    got = catalog.search_catalog_provider(db, '青葵')

    assert [g['code'] for g in got] == ['80039020']
    assert len(calls) == 1
    # 关键词走 product_name（宽表按名称模糊）
    assert calls[0]['keyword'] == '青葵'
    # 落库了：下次搜索走本地
    assert store.get_by_symbol(db, '80039020') is not None


def test_second_search_hits_local_without_upstream(db, wired):
    calls = wired([_WIDE_ROW])

    catalog.search_catalog_provider(db, '青葵')
    catalog.search_catalog_provider(db, '青葵')

    assert len(calls) == 1


def test_empty_result_is_remembered(db, wired):
    """上游确实没有这个产品 ⇒ 24h 内不再为它付费（用户错字不该持续计费）。"""
    calls = wired([])

    assert catalog.search_catalog_provider(db, '不存在的产品') == []
    assert catalog.search_catalog_provider(db, '不存在的产品') == []
    assert len(calls) == 1


def test_upstream_failure_negative_caches(db, wired):
    calls = wired([], error=RuntimeError('boom'))

    assert catalog.search_catalog_provider(db, '青葵') == []
    assert catalog.search_catalog_provider(db, '青葵') == []
    assert len(calls) == 1


def test_short_keyword_does_not_call_upstream(db, wired):
    calls = wired([_WIDE_ROW])

    assert catalog.search_catalog_provider(db, '招') == []
    assert calls == []


def test_unavailable_credential_is_silent(db, monkeypatch):
    monkeypatch.setattr(store, 'is_configured', lambda _p: False)
    called = []
    monkeypatch.setattr(store, 'fetch_wide_page', lambda **_kw: called.append(1))

    assert catalog.search_catalog_provider(db, '青葵') == []
    assert called == []


def test_provider_returns_envelope_contract(db, wired):
    wired([_WIDE_ROW])

    item = catalog.search_catalog_provider(db, '青葵')[0]

    assert item['asset_type'] == 'bank_wealth'
    assert item['code'] == '80039020'
    # 理财无市场与场所归属（core/venues 的 NO_VENUE）
    assert item['market'] == ''
    assert item['venue'] == ''
    assert item['extra']['reg_code'] == 'Z7001620000047'
    assert item['extra']['detail_ready'] is False


def test_rollback_before_write(db, wired, monkeypatch):
    """写库前必须放弃请求读快照 —— WAL 下过期读快照不能升级为写锁（core/retry.py 同坑）。"""
    wired([_WIDE_ROW])
    order = []
    real_rollback = db.rollback

    def _track_rollback():
        order.append('rollback')
        return real_rollback()

    monkeypatch.setattr(db, 'rollback', _track_rollback)

    catalog.search_catalog_provider(db, '青葵')

    assert order == ['rollback']


def test_upstream_error_is_not_swallowed_silently(db, wired, monkeypatch):
    """失败可以降级，但必须留痕 —— 否则「搜不到」会被误读成「上游没有这个产品」。

    项目用 loguru 而非标准 logging，故直接截获 ``logger.warning``（caplog 抓不到）。
    """
    wired([], error=RuntimeError('boom'))
    warnings = []
    monkeypatch.setattr(catalog.logger, 'warning', lambda msg: warnings.append(msg))

    catalog.search_catalog_provider(db, '青葵')

    assert any('定向补拉失败' in w for w in warnings)


def test_payload_shape_mismatch_returns_empty(db, monkeypatch):
    """上游返回结构变了（不是 dict / 没有记录）时不能抛，也不能把脏数据当候选。"""
    monkeypatch.setattr(store, 'is_configured', lambda _p: True)
    monkeypatch.setattr(store, 'fetch_wide_page', lambda **_kw: {'unexpected': json.dumps([])})

    assert catalog.search_catalog_provider(db, '青葵') == []
