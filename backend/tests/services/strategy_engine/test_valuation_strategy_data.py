# -*- coding: utf-8 -*-
"""策略引擎的本地估值供给（价值投资数据底座）与诊断接线测试。

全部走本地库，无网络请求：
- `DataProvider.valuation_snapshot`：ETF / 联接基金 → 跟踪指数映射、
  乐咕月频分位优先、样本不足退回华泰分位列、无数据返回 None；
- `diagnose_symbol` 默认包含价值投资策略，有映射时产出估值信号、无估值时 WATCH。
"""

from datetime import date, timedelta

import pytest

from app.services.index.index_percentile import (
    DIRECTION_ASC,
    MIN_BASELINE_POINTS,
    compute_percentile,
)
from app.services.strategy_engine.data_provider import DataProvider
from app.services.strategy_engine.diagnosis import diagnose_symbol


def _today() -> date:
    return date.today()


def _mk_valuation(db, index_code: str, day: date, *, pe_ttm=None, pe_1=None, pe_ttm_percentile=None):
    from app.domains.indices.models import IndexValuation

    row = IndexValuation(
        index_code=index_code,
        trade_date=day,
        pe_ttm=pe_ttm,
        pe_1=pe_1,
        pe_ttm_percentile=pe_ttm_percentile,
    )
    db.add(row)
    db.flush()
    return row


def _mk_baseline(db, index_code: str, values):
    """按月频窗口造基线：日期从今天往前推，保证落在 `window_cutoff()` 内。"""
    from app.domains.indices.models import IndexValuationBaseline

    total = len(values)
    for i, value in enumerate(values):
        day = _today() - timedelta(days=30 * (total - 1 - i))
        db.add(
            IndexValuationBaseline(
                index_code=index_code,
                trade_date=day,
                pe_ttm=value,
                index_name='沪深300',
                source='lg',
            )
        )
    db.flush()


def _mk_worth(db, code: str, days: int = 260):
    from app.domains.funds.models import DailyWorth

    start = _today() - timedelta(days=days)
    for i in range(days):
        db.add(
            DailyWorth(
                fund_code=code,
                date=start + timedelta(days=i),
                unit_nav=round(1.0 + i * 0.001, 6),
            )
        )
    db.flush()


def _mk_links(db):
    from app.domains.funds.models import ChannelLink

    db.add_all(
        [
            ChannelLink(link_type='index_etf', from_symbol='000300', to_symbol='510300'),
            ChannelLink(link_type='etf_feeder', from_symbol='510300', to_symbol='000051'),
        ]
    )
    db.flush()


# ── DataProvider.valuation_snapshot ───────────────────────────────────────


def test_valuation_snapshot_etf_and_feeder_map_to_index_baseline(app, db):
    _mk_links(db)
    series = [10.0 + i for i in range(MIN_BASELINE_POINTS)]
    _mk_baseline(db, '000300', series)
    latest_day = _today()
    _mk_valuation(db, '000300', latest_day, pe_ttm=22.5, pe_ttm_percentile=11.1)
    provider = DataProvider(db)

    # 乐咕月频样本 >= 12 点 ⇒ 分位以基线现算为准（不取华泰分位列），PE 取最新 pe_ttm
    expected_pct = compute_percentile(series[-1], series, DIRECTION_ASC)
    direct = provider.valuation_snapshot('000300')
    etf = provider.valuation_snapshot('SH510300')
    feeder = provider.valuation_snapshot('OTC:000051')

    for got in (direct, etf, feeder):
        assert got is not None
        assert got['index_code'] == '000300'
        assert got['pe'] == pytest.approx(22.5)
        assert got['pe_percentile'] == pytest.approx(expected_pct)
        assert got['percentile_source'] == 'lg_baseline'
        assert got['as_of'] == latest_day


def test_valuation_snapshot_falls_back_to_htbr_column_when_baseline_short(app, db):
    _mk_links(db)
    _mk_baseline(db, '000300', [10.0, 11.0, 12.0])  # 不足 12 点
    day = _today()
    _mk_valuation(db, '000300', day, pe_1=13.5, pe_ttm_percentile=42.5)
    got = DataProvider(db).valuation_snapshot('SH510300')
    assert got is not None
    assert got['pe'] == pytest.approx(13.5)  # pe_ttm 缺失时退回中证 pe_1
    assert got['pe_percentile'] == pytest.approx(42.5)
    assert got['percentile_source'] == 'htbr_column'


def test_valuation_snapshot_no_mapping_or_no_data_returns_none(app, db):
    provider = DataProvider(db)
    assert provider.valuation_snapshot('999999') is None
    assert provider.valuation_snapshot('') is None
    # 有映射但库内无估值 ⇒ None（不编造）
    _mk_links(db)
    assert DataProvider(db).valuation_snapshot('510300') is None


def test_valuation_snapshot_ignores_missing_percentile(app, db):
    day = _today()
    _mk_valuation(db, '000300', day, pe_ttm=15.0, pe_ttm_percentile=None)
    got = DataProvider(db).valuation_snapshot('000300')
    assert got is not None
    assert got['pe'] == pytest.approx(15.0)
    assert got['pe_percentile'] is None
    assert got['percentile_source'] is None
    assert got['as_of'] == day


def test_valuation_snapshot_caches_per_request(app, db):
    _mk_valuation(db, '000300', _today(), pe_ttm=15.0, pe_ttm_percentile=20.0)
    provider = DataProvider(db)
    first = provider.valuation_snapshot('000300')
    second = provider.valuation_snapshot('000300')
    assert first is second


# ── 诊断接线 ──────────────────────────────────────────────────────────────


def test_diagnose_symbol_includes_value_investing_and_degrades_without_valuation(app, db):
    _mk_worth(db, '000001')
    result = diagnose_symbol(DataProvider(db), symbol='000001', name='测试基金', asset_type='fund')
    codes = {s['strategy_code']: s for s in result['signals']}
    assert set(codes) == {'trend_following', 'long_term_hold', 'swing_trading', 'value_investing'}
    value_signal = codes['value_investing']
    assert value_signal['action'] == 'watch'
    assert '暂无对应指数估值数据' in value_signal['reason']


def test_diagnose_symbol_uses_mapped_valuation_when_available(app, db):
    _mk_worth(db, '510300')
    _mk_links(db)
    _mk_valuation(db, '000300', _today(), pe_ttm=12.0, pe_ttm_percentile=10.0)
    result = diagnose_symbol(DataProvider(db), symbol='SH510300', name='沪深300ETF', asset_type='etf')
    signals = {s['strategy_code']: s for s in result['signals']}
    value_signal = signals['value_investing']
    assert value_signal['action'] == 'buy'
    assert value_signal['metrics']['index_code'] == '000300'
    assert value_signal['metrics']['pe'] == pytest.approx(12.0)
    assert value_signal['metrics']['pe_percentile'] == pytest.approx(10.0)
    assert value_signal['as_of'] == _today().isoformat()


def test_diagnose_symbol_valuation_fetch_failure_degrades(app, db, monkeypatch):
    """估值取数异常不阻断其余策略，价值投资降级为 WATCH。"""
    _mk_worth(db, '000001')
    provider = DataProvider(db)

    def _boom(symbol):
        raise RuntimeError('boom')

    monkeypatch.setattr(provider, 'valuation_snapshot', _boom)
    result = diagnose_symbol(provider, symbol='000001', name='测试基金', asset_type='fund')
    signals = {s['strategy_code']: s for s in result['signals']}
    assert signals['value_investing']['action'] == 'watch'
    assert signals['trend_following']['action'] != 'watch'
