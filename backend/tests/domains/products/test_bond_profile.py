# -*- coding: utf-8 -*-
"""`GET /api/products/bond-profile/` 契约测试（#1875）。

覆盖 issue 验收的四条 + 关键边界：

1. **下修历史按股东大会日倒序**返回（多行时顺序不能反）；
2. **无记录时 `adjust.rows` 是空数组**（不是 `null`），且 `coverage` 把
   「未回填（null）」与「确无下修（no_records / no_adjust）」分开——这是 D68
   那条已知限制的解法，两个都显示 `—` 就白做了；
3. **缺数据字段为 `null` 不编 0**（转股价 / 溢价率 / 强赎计数 / 评级…全空时）；
4. **不返回有列没有写入源的两个字段**（`put_convert_price` / `change_pct`）——
   它们恒为 null，摆到页面上是一排没有意义的「—」；
5. 端点边界：条款不存在 404 / 缺 symbol 422 / 多种代码形态都能读（裸码、
   `SH113050`、`113050.SH`）；无行情也是 200（`quote.trading_days == 0`）。

⚠️ 测试数据一律造在 **market 域**（三张转债表与 price_history 都在 market 域）。
"""

from contextlib import closing
from datetime import date
from decimal import Decimal

import pytest

import app.core.db_factory as db_factory
from app.domains.price_history.models import PriceHistory
from app.domains.securities.models import (
    ConvertibleBondAdjustCoverage,
    ConvertibleBondAdjustLog,
    ConvertibleBondTerm,
    Security,
)
from app.services.bond.bond_profile import build_bond_profile, normalize_bond_symbol

URL = '/api/products/bond-profile/'
SYMBOL = 'SH113050'

_TERMS_TABLES = (ConvertibleBondTerm, ConvertibleBondAdjustLog, ConvertibleBondAdjustCoverage)


@pytest.fixture(autouse=True)
def _isolate_bond_rows(client):
    """每个用例前清掉本文件关心的行（market 域残留是 conftest clean_db 的已知盲区）。"""
    with closing(db_factory.market_session_factory()()) as db:
        for model in _TERMS_TABLES:
            db.query(model).filter(model.symbol == SYMBOL).delete()
        db.commit()
    yield


def _market_db():
    return db_factory.market_session_factory()()


def _seed_term(**over):
    """种一条条款快照（默认把「有数据」的字段都填上，用例按需置 None）。"""
    base = dict(
        symbol=SYMBOL,
        bond_code='113050',
        name='测试转债',
        stock_symbol='SH600000',
        stock_name='测试正股',
        price=Decimal('116.036'),
        convert_price=Decimal('11.110'),
        convert_value=Decimal('494.690'),
        premium_rate=Decimal('63.440'),
        force_redeem_price=Decimal('14.440'),
        redeem_trigger_ratio=Decimal('130.00'),
        redeem_count=13,
        redeem_required=15,
        redeem_status='公告要强赎',
        redeem_clause='连续三十个交易日中至少十五个交易日收盘价不低于当期转股价格的 130%，公司有权赎回。',
        rating='A+',
        maturity_date=date(2027, 12, 31),
        issue_size=Decimal('5.0000'),
        remain_size=Decimal('1.0200'),
        stock_pb=Decimal('2.1500'),
        ytm=Decimal('-3.2500'),
    )
    base.update(over)
    with closing(_market_db()) as db:
        db.query(ConvertibleBondTerm).filter(ConvertibleBondTerm.symbol == SYMBOL).delete()
        db.add(ConvertibleBondTerm(**base))
        db.commit()


def _seed_adjust_rows(rows):
    """种下修历史（rows: [(股东大会日, 前, 后, 底价, 生效日)]）。"""
    with closing(_market_db()) as db:
        db.query(ConvertibleBondAdjustLog).filter(ConvertibleBondAdjustLog.symbol == SYMBOL).delete()
        for meeting, before, after, floor, effective in rows:
            db.add(
                ConvertibleBondAdjustLog(
                    symbol=SYMBOL,
                    bond_code='113050',
                    name='测试转债',
                    shareholder_meeting_date=meeting,
                    convert_price_before=Decimal(before),
                    convert_price_after=Decimal(after),
                    adjust_floor_price=Decimal(floor),
                    effective_date=effective,
                    source='jisilu_adj_logs',
                )
            )
        db.commit()


def _seed_coverage(status):
    """种一条回填覆盖标记（None = 不种，即「未回填」）。"""
    with closing(_market_db()) as db:
        db.query(ConvertibleBondAdjustCoverage).filter(ConvertibleBondAdjustCoverage.symbol == SYMBOL).delete()
        if status is not None:
            db.add(
                ConvertibleBondAdjustCoverage(
                    symbol=SYMBOL,
                    bond_code='113050',
                    status=status,
                    detail_rows=3 if status == 'with_records' else 0,
                    source='jisilu_adj_logs',
                )
            )
        db.commit()


# ── 1. 下修历史：倒序 + 空数组（不是 null） ──────────────────────────────────


def test_adjust_rows_sorted_by_meeting_date_desc(client):
    """有下修历史时明细**按股东大会日倒序**返回（最近一次在最前）。"""
    _seed_term()
    _seed_adjust_rows(
        [
            (date(2019, 11, 20), '9.970', '8.000', '3.100', date(2019, 11, 21)),
            (date(2021, 2, 23), '3.100', '2.320', '2.320', date(2021, 2, 24)),
            (date(2020, 6, 29), '8.000', '3.120', '3.120', date(2020, 6, 30)),
        ]
    )
    _seed_coverage('with_records')

    resp = client.get(URL, query_string={'symbol': SYMBOL})
    assert resp.status_code == 200
    adjust = resp.get_json()['data']['adjust']

    assert adjust['coverage'] == 'with_records'
    assert [row['shareholder_meeting_date'] for row in adjust['rows']] == [
        '2021-02-23',
        '2020-06-29',
        '2019-11-20',
    ]
    latest = adjust['rows'][0]
    assert latest['convert_price_before'] == 3.10
    assert latest['convert_price_after'] == 2.32
    assert latest['adjust_floor_price'] == 2.32
    assert latest['effective_date'] == '2021-02-24'


def test_adjust_rows_empty_is_list_not_null(client):
    """无下修记录 ⇒ ``rows`` 是空数组 ``[]``（**不是** null）。"""
    _seed_term()
    _seed_coverage('no_records')

    resp = client.get(URL, query_string={'symbol': SYMBOL})
    adjust = resp.get_json()['data']['adjust']

    assert adjust['rows'] == []
    assert adjust['coverage'] == 'no_records'


# ── 2. 「未回填」与「确无下修」必须区分得开（D68 的已知限制） ───────────────


def test_coverage_distinguishes_not_backfilled_from_no_adjust(client):
    """同一个空 rows，``coverage`` 不同就是不同结论。

    - 从未抓过 ⇒ ``coverage: null``（**未回填**，可能有下修只是没取）；
    - 抓过且源侧「暂无数据」/ 有行但无已生效 ⇒ ``no_records`` / ``no_adjust``。
    """
    _seed_term()

    _seed_coverage(None)
    blank = client.get(URL, query_string={'symbol': SYMBOL}).get_json()['data']['adjust']
    assert blank['rows'] == []
    assert blank['coverage'] is None
    assert blank['checked_at'] is None

    _seed_coverage('no_records')
    none_found = client.get(URL, query_string={'symbol': SYMBOL}).get_json()['data']['adjust']
    assert none_found['rows'] == []
    assert none_found['coverage'] == 'no_records'

    _seed_coverage('no_adjust')
    no_adjust = client.get(URL, query_string={'symbol': SYMBOL}).get_json()['data']['adjust']
    assert no_adjust['coverage'] == 'no_adjust'


def test_coverage_failed_is_not_no_records(client):
    """抓取失败（``failed``）与「确无下修」不同——前者结论不可信。"""
    _seed_term()
    _seed_coverage('failed')

    adjust = client.get(URL, query_string={'symbol': SYMBOL}).get_json()['data']['adjust']

    assert adjust['coverage'] == 'failed'
    assert adjust['rows'] == []


# ── 3. 缺数据字段为 null（不编 0）────────────────────────────────────────


def test_missing_fields_are_null_not_zero(client):
    """条款只有 code/name，其余全空 ⇒ 字段是 ``null``，**不是 0**。"""
    _seed_term(
        price=None,
        convert_price=None,
        convert_value=None,
        premium_rate=None,
        force_redeem_price=None,
        redeem_trigger_ratio=None,
        redeem_count=None,
        redeem_required=None,
        redeem_status=None,
        redeem_clause=None,
        rating=None,
        maturity_date=None,
        issue_size=None,
        remain_size=None,
        stock_pb=None,
        ytm=None,
    )

    data = client.get(URL, query_string={'symbol': SYMBOL}).get_json()['data']

    for key in (
        'price',
        'convert_price',
        'convert_value',
        'premium_rate',
        'force_redeem_price',
        'redeem_trigger_ratio',
        'redeem_count',
        'redeem_required',
        'redeem_status',
        'redeem_clause',
        'rating',
        'maturity_date',
        'issue_size',
        'remain_size',
        'stock_pb',
        'ytm',
    ):
        assert data[key] is None, f'{key} 应为 null（缺数据），实际 {data[key]!r}'

    # 行情缺失同样是 null / 0 条，不是 0 元
    quote = data['quote']
    assert quote['close'] is None
    assert quote['change_pct'] is None
    assert quote['trading_days'] == 0


def test_redeem_clause_and_counters_passed_through(client):
    """「条款与强赎」卡要的三样：强赎状态 / 计数 / **条款原文** 都下发。"""
    _seed_term()

    data = client.get(URL, query_string={'symbol': SYMBOL}).get_json()['data']

    assert data['redeem_status'] == '公告要强赎'
    assert data['redeem_count'] == 13
    assert data['redeem_required'] == 15
    assert '130%' in (data['redeem_clause'] or '')
    assert data['redeem_trigger_ratio'] == 130.0
    assert data['force_redeem_price'] == 14.44


# ── 4. 有列没写入源的两个字段不下发 ──────────────────────────────────────


def test_never_written_columns_are_not_returned(client):
    """``put_convert_price``（回售触发价）与 ``change_pct`` **不下发**。

    两列全仓 grep 只有模型定义、从未写入（#1875 第 3 条）——下发就恒为 null，
    前端只能摆一排没有意义的「—」。故判据是「键不存在」，不是「值为 null」。
    """
    _seed_term()

    data = client.get(URL, query_string={'symbol': SYMBOL}).get_json()['data']

    assert 'put_convert_price' not in data
    assert 'change_pct' not in data


# ── 5. 行情统计（与 stock-profile 同源）──────────────────────────────────


def test_quote_stats_reuse_stock_profile_shape(client):
    """``quote`` 与 ``stock-profile`` 的区间统计同口径（60 个交易日窗口）。"""
    _seed_term()
    with closing(_market_db()) as db:
        sec = db.query(Security).filter(Security.symbol == SYMBOL).first()
        if sec is None:
            sec = Security(symbol=SYMBOL, name='测试转债', market='CN_A', type='bond', currency='CNY')
            db.add(sec)
            db.flush()
        sec_id = sec.id
        db.query(PriceHistory).filter(PriceHistory.symbol == SYMBOL).delete()
        db.add_all(
            [
                PriceHistory(
                    security_id=sec_id,
                    symbol=SYMBOL,
                    trade_date=date(2026, 12, 18),
                    close=110.0,
                    adj_close=110.0,
                    high=112.0,
                    low=109.0,
                    source='akshare',
                ),
                PriceHistory(
                    security_id=sec_id,
                    symbol=SYMBOL,
                    trade_date=date(2026, 12, 19),
                    close=116.036,
                    adj_close=116.036,
                    high=117.0,
                    low=110.5,
                    source='akshare',
                ),
            ]
        )
        db.commit()

    data = client.get(URL, query_string={'symbol': SYMBOL}).get_json()['data']
    quote = data['quote']

    assert data['window_days'] == 60
    assert quote['trading_days'] == 2
    assert quote['close'] == 116.036
    assert quote['high'] == 117.0
    assert quote['low'] == 109.0
    assert quote['change_pct'] == round((116.036 - 110.0) / 110.0 * 100, 2)


# ── 6. 端点的入参 / 404 / 入参形态 ─────────────────────────────────────────


def test_endpoint_404_when_bond_missing(client):
    """形态合法但库里没有 ⇒ 404（不是 400「入参非法」）。"""
    resp = client.get(URL, query_string={'symbol': '113999'})
    assert resp.status_code == 404
    assert resp.get_json()['error_code'] == 1002  # ErrorCode.RESOURCE_NOT_FOUND


def test_endpoint_422_when_symbol_missing(client):
    """缺 symbol ⇒ 422（与同族端点一致）。"""
    resp = client.get(URL)
    assert resp.status_code == 422


def test_endpoint_400_when_symbol_unrecognisable(client):
    """symbol 不像转债代码（既非 6 位裸码也非带前缀形态）⇒ 400。"""
    resp = client.get(URL, query_string={'symbol': 'NOT-A-BOND'})
    assert resp.status_code == 400


@pytest.mark.parametrize('raw', ['113050', 'SH113050', '113050.SH', 'sh113050'])
def test_endpoint_accepts_bond_code_forms(client, raw):
    """裸 6 位 / 标准 symbol / 带后缀形态都要能读（详情页路径段可能是裸码）。"""
    _seed_term()

    resp = client.get(URL, query_string={'symbol': raw})

    assert resp.status_code == 200
    assert resp.get_json()['data']['convert_price'] == 11.11


@pytest.mark.parametrize(
    'raw, expected',
    [
        ('113050', 'SH113050'),
        ('SH113050', 'SH113050'),
        ('113050.SH', 'SH113050'),
        ('128013', 'SZ128013'),
        ('128013.SZ', 'SZ128013'),
        ('sh128013', 'SZ128013'),
        ('SH600519', 'SZ600519'),  # 形态合法：只归一不判真伪（库内没有 → 404）
    ],
)
def test_normalize_bond_symbol(raw, expected):
    """只做**形态归一**、不判「是不是真转债」——后者是「查不到 → 404」的事。"""
    assert normalize_bond_symbol(raw) == expected


@pytest.mark.parametrize('raw', ['', '   ', 'abc', '12345', '1234567', 'SH60051', '11305X'])
def test_normalize_bond_symbol_rejects_bad_shape(raw):
    """空串 / 形态不合法（非 6 位码、非 SH|SZ + 6 位）抛 ``ValueError`` → 400。"""
    with pytest.raises(ValueError):
        normalize_bond_symbol(raw)


# ── 7. service 层直调（不经过 HTTP）─────────────────────────────────────────


def test_service_returns_none_when_term_missing(db):
    with closing(_market_db()) as market_db:
        assert build_bond_profile(market_db, 'SH999999') is None


def test_service_raises_on_empty_symbol(db):
    with closing(_market_db()) as market_db:
        with pytest.raises(ValueError):
            build_bond_profile(market_db, '')
