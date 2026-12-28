# -*- coding: utf-8 -*-
"""持仓穿透对照（#4041）判据。

钉住四件事：

1. **日期对齐**：个股停牌 / 基准缺行时，两端都取「个股与基准共同交易日」的首尾——
   各算各的窗口会得出「个股涨 10%、基准涨 3%」，而这两天不是同一天起的；
2. **口径不混**：`top10` 与 `full` 两套 `holding_basis` 不能并进同一条趋势线；
3. **缺行情如实降级**：逐只给原因、块级给覆盖率，不插值、不跨源拼接；
4. **价格口径**：有前复权用 `adj_close` 并标注，缺失回落 `close` 也要标注。
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from app.domains.funds.models import Fund, FundHolding
from app.domains.price_history.models import PriceHistory
from app.domains.securities.models import Security
from app.services.manager.manager_holdings_penetration import (
    MIN_QUOTE_POINTS,
    build_holdings_penetration,
)

FUND = '100001'
START = date(2026, 9, 30)


def _fund(db, code=FUND):
    db.add(Fund(fund_code=code, name='测试基金'))
    db.commit()


def _holding(db, period, report_date, basis, code, name, ratio, rank, fund=FUND):
    db.add(
        FundHolding(
            fund_code=fund,
            report_period=period,
            report_date=report_date,
            holding_basis=basis,
            stock_code=code,
            stock_name=name,
            ratio=ratio,
            rank=rank,
            source='eastmoney',
        )
    )
    db.commit()


def _prices(db, symbol, rows, adj=True):
    """造日线：`rows = [(date, price)]`；`adj=False` 时只给未复权价。"""
    db.add(Security(symbol=symbol, name=symbol, market='SZ', type='stock'))
    db.flush()
    sec = db.query(Security).filter(Security.symbol == symbol).one()
    for day, price in rows:
        db.add(
            PriceHistory(
                security_id=sec.id,
                symbol=symbol,
                trade_date=day,
                close=price,
                adj_close=price if adj else None,
                source='test',
            )
        )
    db.commit()


def _days(n, start=START):
    return [start + timedelta(days=i) for i in range(n)]


def _bench(days, rate=0.001):
    """基准日收益：每天固定 +0.1%。"""
    return {d: rate for d in days}


def test_concentration_spans_bases_but_labels_each_point(db):
    """前十大合计跨口径可比，但每个点必须标出它来自哪种披露（10 只 vs 56 只）。

    变异探针：把 `basis` 从趋势点里去掉 → 本用例转红——「看不见口径」就是口径拼接。
    """
    _fund(db)
    _holding(db, '2026Q3', date(2026, 9, 30), 'top10', '300207', '欣旺达', 8.0, 1)
    _holding(db, '2026Q3', date(2026, 9, 30), 'top10', '300171', '东富龙', 4.0, 2)
    _holding(db, '2026Q2', date(2026, 6, 30), 'full', '300207', '欣旺达', 7.0, 1)
    _holding(db, '2026Q2', date(2026, 6, 30), 'full', '600519', '贵州茅台', 3.0, 2)
    _holding(db, '2026Q1', date(2026, 3, 31), 'top10', '300207', '欣旺达', 6.0, 1)

    block = build_holdings_penetration(db, FUND, benchmark_returns=_bench(_days(10)))
    periods = [c['period'] for c in block['concentration']]
    assert periods == ['2026Q1', '2026Q2', '2026Q3'], '时间正序，跨口径也都要在'
    by_period = {c['period']: c for c in block['concentration']}
    assert by_period['2026Q1']['top10_ratio'] == 6.0
    assert by_period['2026Q2']['top10_ratio'] == 10.0
    assert by_period['2026Q3']['top10_ratio'] == 12.0
    assert by_period['2026Q2']['basis'] == 'full'
    assert by_period['2026Q3']['basis'] == 'top10'
    assert by_period['2026Q2']['stock_count'] == 2
    assert '跨口径可比' in block['concentration_note']


def test_detail_items_only_use_latest_period_basis(db):
    """明细表不混口径：只取最新一期那一套（这里最新是 top10，full 的行不得出现）。"""
    _fund(db)
    _holding(db, '2026Q3', date(2026, 9, 30), 'top10', '300207', '欣旺达', 8.0, 1)
    _holding(db, '2026Q2', date(2026, 6, 30), 'full', '600519', '贵州茅台', 3.0, 1)

    block = build_holdings_penetration(db, FUND, benchmark_returns=_bench(_days(10)))
    codes = [i['stock_code'] for i in block['items']]
    assert codes == ['300207']
    assert block['holding_basis'] == 'top10'


def test_period_without_any_ratio_is_skipped_with_reason(db):
    """整期没有占净值比（数据问题）时跳过并说明——这不是口径差异。"""
    _fund(db)
    _holding(db, '2026Q3', date(2026, 9, 30), 'top10', '300207', '欣旺达', 8.0, 1)
    _holding(db, '2026Q2', date(2026, 6, 30), 'full', '600519', '贵州茅台', None, 1)

    block = build_holdings_penetration(db, FUND, benchmark_returns=_bench(_days(10)))
    assert [c['period'] for c in block['concentration']] == ['2026Q3']
    assert block['skipped_periods'][0]['period'] == '2026Q2'
    assert '占净值比' in block['skipped_periods'][0]['reason']


def test_quote_aligns_to_common_trading_days(db):
    """个股少了一天（停牌），收益仍按共同交易日首尾算，且基准用同一对日期。"""
    _fund(db)
    _holding(db, '2026Q3', START, 'top10', '300207', '欣旺达', 8.0, 1)
    days = _days(10)
    # 个股缺第 3 天（停牌）
    stock_days = [d for i, d in enumerate(days) if i != 3]
    _prices(db, 'SZ300207', [(d, 10.0 + i) for i, d in enumerate(stock_days)])

    block = build_holdings_penetration(db, FUND, benchmark_returns=_bench(days))
    quote = block['items'][0]['quote']
    assert quote['available'] is True
    # 共同交易日：首 = days[0]，尾 = days[-1]（个股缺的那天不在两端）
    assert quote['start_date'] == days[0].isoformat()
    assert quote['end_date'] == days[-1].isoformat()
    assert quote['points'] == len(stock_days)
    assert quote['price_basis'] == 'adj_close'
    # 个股 10→18 = +80%；基准 9 个 +0.1% ≈ +0.9%
    assert quote['return_pct'] == pytest.approx(80.0, abs=0.1)
    assert quote['benchmark_pct'] == pytest.approx(0.9, abs=0.05)
    assert quote['excess_pct'] == pytest.approx(79.1, abs=0.2)


def test_missing_quote_degrades_per_stock_with_reason(db):
    """没有本地日线的个股：逐只给原因，块级给覆盖率；能算的照算。"""
    _fund(db)
    _holding(db, '2026Q3', START, 'top10', '300207', '欣旺达', 8.0, 1)
    _holding(db, '2026Q3', START, 'top10', '600519', '贵州茅台', 5.0, 2)
    days = _days(10)
    _prices(db, 'SZ300207', [(d, 10.0 + i) for i, d in enumerate(days)])

    block = build_holdings_penetration(db, FUND, benchmark_returns=_bench(days))
    by_code = {i['stock_code']: i for i in block['items']}
    assert by_code['300207']['quote']['available'] is True
    assert by_code['600519']['quote']['available'] is False
    assert by_code['600519']['quote']['reason']
    assert block['quote_coverage'] == {'covered': 1, 'total': 2}


def test_all_missing_quotes_gives_actionable_reason(db):
    """整块都缺行情时，`reason` 解释缺什么；不把回填脚本等内部操作指令暴露给用户。"""
    _fund(db)
    _holding(db, '2026Q3', START, 'top10', '300207', '欣旺达', 8.0, 1)
    block = build_holdings_penetration(db, FUND, benchmark_returns=_bench(_days(10)))
    assert block['available'] is True
    assert block['quote_coverage']['covered'] == 0
    assert '历史行情' in block['reason']
    assert 'scripts/' not in block['reason']
    assert 'backfill' not in block['reason']


def test_too_few_common_days_is_unavailable_not_noisy(db):
    """共同交易日不足阈值时不给收益——几天的涨跌是噪音，不是结论。"""
    _fund(db)
    _holding(db, '2026Q3', START, 'top10', '300207', '欣旺达', 8.0, 1)
    days = _days(MIN_QUOTE_POINTS - 1)
    _prices(db, 'SZ300207', [(d, 10.0) for d in days])
    block = build_holdings_penetration(db, FUND, benchmark_returns=_bench(days))
    quote = block['items'][0]['quote']
    assert quote['available'] is False
    assert str(MIN_QUOTE_POINTS) in quote['reason']


def test_non_a_share_gets_explicit_reason(db):
    """港股（5 位码）本地没日线：直接说明，不去拼一个查不到的前缀。"""
    _fund(db)
    _holding(db, '2026Q3', START, 'top10', '00700', '腾讯控股', 9.0, 1)
    block = build_holdings_penetration(db, FUND, benchmark_returns=_bench(_days(10)))
    quote = block['items'][0]['quote']
    assert quote['available'] is False
    assert '非 A 股' in quote['reason']
    assert block['items'][0]['symbol'] is None


def test_unadjusted_prices_are_labelled(db):
    """只有未复权价时必须标注 `price_basis='close'`，不能让读者以为是复权收益。"""
    _fund(db)
    _holding(db, '2026Q3', START, 'top10', '300207', '欣旺达', 8.0, 1)
    days = _days(10)
    _prices(db, 'SZ300207', [(d, 10.0 + i) for i, d in enumerate(days)], adj=False)
    block = build_holdings_penetration(db, FUND, benchmark_returns=_bench(days))
    assert block['items'][0]['quote']['price_basis'] == 'close'


def test_missing_benchmark_disables_the_block(db):
    _fund(db)
    _holding(db, '2026Q3', START, 'top10', '300207', '欣旺达', 8.0, 1)
    block = build_holdings_penetration(db, FUND, benchmark_returns=None)
    assert block['available'] is False
    assert '基准' in block['reason']


def test_unknown_fund_or_no_holdings_is_unavailable(db):
    assert build_holdings_penetration(db, None)['available'] is False
    _fund(db)
    block = build_holdings_penetration(db, FUND, benchmark_returns=_bench(_days(5)))
    assert block['available'] is False
    assert block['reason']
