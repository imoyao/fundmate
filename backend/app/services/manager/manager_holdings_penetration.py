# -*- coding: utf-8 -*-
"""持仓穿透对照：重仓股 vs 基准同期涨幅 + 集中度趋势（#4041）。

## 回答谁的什么问题

归因回答「超额来自哪些因子」，但回答不了「具体押注跑赢还是跑输」。这一块把最新报告期的
前十大逐只与**同一时间窗**的市场基准比一比，并把近几期的前十大集中度排成一条趋势——
用户能看出「他是靠几只票赌赢了，还是靠分散拿到平均分」。

## 三个口径约束（每一条都对应一次真实的踩坑）

1. **日期必须对齐到「个股与基准都有收盘价」的共同交易日**。个股停牌、基准缺行时，
   各算各的窗口会得出「个股涨 10%、基准涨 3%」，而这两天根本不是同一天起的。
   故取 `common = sorted(个股日期 ∩ 基准日期)`，两端都用 common 的首尾。
2. **收益用前复权（`adj_close`）**，缺失才回落 `close` 并在明细里标 `price_basis`。
   `close` 未复权，除权日会造出不存在的跌幅（同 `price_history` 的 #1104 口径）。
3. **`holding_basis` 要标、不要藏**：季报只有前十大（`top10`）、半年报/年报是全量（`full`）。
   集中度用的是「**前十大合计占净值比**」，这个指标在两种口径下含义相同（都是最大的十只），
   故趋势线可以跨口径——但**每一点都要标出它来自哪种披露**，且 `stock_count` 一并给出
   （10 vs 56 的差别必须看得见）。明细表则只取最新一期的口径，不把两种口径的行混在一起。
   反过来说，如果哪天要算「前十大以外的持仓」或「持有只数」，那就**不能**跨口径，
   这也是 `stock_count` 必须暴露的原因。

## 缺行情就如实说，不插值

本地 `price_history` 只覆盖「持仓 + 自选」标的（2026-12-24 实测 305 个 symbol，
与基金重仓股交集为 0）。故本模块**逐只**给 `quote.available=false` + `reason`，
并在块级给 `quote_coverage`。补数据走 `scripts/backfill_holdings_stock_prices.py`
（按基金拉一次前十大个股日线），不在请求链路里抓。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

from sqlalchemy.orm import Session

#: 集中度趋势看近几期（季报频，6 期 = 1.5 年）
CONCENTRATION_PERIODS = 6
#: 前十大（季报口径固定 10 只；全量口径也只看前 10 只，保持两条线可比）
TOP_N = 10
#: 个股与基准的共同交易日下限：少于此天数不给收益（几天内的涨跌是噪音，不是结论）
MIN_QUOTE_POINTS = 5
#: 收益计算的价格口径：优先前复权
_PRICE_FIELDS = ('adj_close', 'close')

BASIS_NOTE = (
    '同期涨幅 = 报告期截止日（或该股首个可得交易日）至最新交易日；'
    '基准与个股取**共同交易日**首尾，个股停牌不下沉到别的窗口；'
    '价格用前复权（缺失才回落未复权，逐只标注）'
)


def _prefixed(code: str) -> Optional[str]:
    """持仓里的裸代码 → `price_history.symbol` 形态（`SZ300207`）。

    港股（5 位）与非 A 股返回 `None`：本地没有港股日线，硬拼一个前缀只会查空。
    """
    from app.core.symbol_utils import market_of_cn_a_code  # noqa: PLC0415 - 保持顶层轻量

    market = market_of_cn_a_code(code)
    return f'{market}{code}' if market else None


def _load_price_series(
    db: Session, symbols: Sequence[str], since
) -> Tuple[Dict[str, List[Tuple[Any, float]]], Dict[str, bool]]:
    """一次取回多只个股的 `[(trade_date, price)]`（升序）+ 是否用了前复权。

    返回 `(series, has_adj)`：`has_adj[symbol]` 只在该股至少有一行 `adj_close` 时为 True。
    两者一起返回是为了**避免逐只再查一次**（10 只 = 10 条多余查询），明细里的
    `price_basis` 也才能如实标注。
    """
    from app.domains.price_history.models import PriceHistory  # noqa: PLC0415

    if not symbols:
        return {}, {}
    rows = (
        db.query(
            PriceHistory.symbol,
            PriceHistory.trade_date,
            PriceHistory.adj_close,
            PriceHistory.close,
        )
        .filter(PriceHistory.symbol.in_(list(symbols)), PriceHistory.trade_date >= since)
        .order_by(PriceHistory.symbol, PriceHistory.trade_date)
        .all()
    )
    out: Dict[str, List[Tuple[Any, float]]] = {}
    has_adj: Dict[str, bool] = {}
    for symbol, trade_date, adj_close, close in rows:
        price = adj_close if adj_close is not None else close
        if price is None:
            continue
        if adj_close is not None:
            has_adj[symbol] = True
        out.setdefault(symbol, []).append((trade_date, float(price)))
    return out, has_adj


def _benchmark_level(benchmark_returns: Dict[Any, float]) -> Dict[Any, float]:
    """日收益 → 归一化净值（首日 = 1）。基准与个股的日期对齐都用它做键集合。"""
    level = 1.0
    out: Dict[Any, float] = {}
    for day in sorted(benchmark_returns):
        level *= 1.0 + float(benchmark_returns[day])
        out[day] = level
    return out


def _quote_for(
    series: List[Tuple[Any, float]],
    bench_level: Dict[Any, float],
    has_adj: bool,
) -> Dict[str, Any]:
    """个股与基准在**共同交易日**上的同期涨幅。不足 `MIN_QUOTE_POINTS` 即不可用。"""
    if not series:
        return {'available': False, 'reason': '本地无该股日线（先跑回填脚本）'}
    common = [(d, p) for d, p in series if d in bench_level]
    if len(common) < MIN_QUOTE_POINTS:
        return {
            'available': False,
            'points': len(common),
            'reason': f'与基准的共同交易日不足（{len(common)} < {MIN_QUOTE_POINTS}）',
        }
    start_day, start_price = common[0]
    end_day, end_price = common[-1]
    if not start_price:
        return {'available': False, 'reason': '起始日价格缺失'}
    stock_return = end_price / start_price - 1.0
    bench_return = bench_level[end_day] / bench_level[start_day] - 1.0
    return {
        'available': True,
        'start_date': start_day.isoformat() if hasattr(start_day, 'isoformat') else str(start_day)[:10],
        'end_date': end_day.isoformat() if hasattr(end_day, 'isoformat') else str(end_day)[:10],
        'points': len(common),
        'return_pct': round(stock_return * 100, 2),
        'benchmark_pct': round(bench_return * 100, 2),
        'excess_pct': round((stock_return - bench_return) * 100, 2),
        'price_basis': 'adj_close' if has_adj else 'close',
    }


def _concentration(db: Session, fund_code: str, periods: int) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], str]:
    """近 `periods` 期「前十大合计占净值比」趋势（跨口径但逐点标注披露口径）。

    口径说明见模块 docstring 第 3 条：指标本身跨口径可比，**披露口径必须逐点可见**。
    `skipped` 只收「一期里一条占比都没有」的期次（数据问题，不是口径问题）。
    """
    from app.domains.funds.models import FundHolding  # noqa: PLC0415

    rows = (
        db.query(
            FundHolding.report_period,
            FundHolding.report_date,
            FundHolding.holding_basis,
            FundHolding.stock_code,
            FundHolding.ratio,
            FundHolding.rank,
        )
        .filter(FundHolding.fund_code == fund_code)
        .order_by(FundHolding.report_date.desc(), FundHolding.rank)
        .all()
    )
    if not rows:
        return [], [], '该基金无持仓披露'

    # 趋势线按指标本身跨口径；**明细表**的口径由最新一期决定（下面按 latest['basis'] 过滤）
    by_period: Dict[str, Dict[str, Any]] = {}
    skipped: List[Dict[str, Any]] = []
    for period, report_date, basis, _code, ratio, _rank in rows:
        bucket = by_period.setdefault(
            period,
            {'period': period, 'report_date': report_date, 'basis': basis, 'ratios': []},
        )
        if ratio is not None:
            bucket['ratios'].append(float(ratio))

    series: List[Dict[str, Any]] = []
    # 先剔除「一条占比都没有」的期次：它们进不了趋势（否则会画出一个 None 点），
    # 但**必须**在 skipped 里留下原因，否则用户会以为这期压根没有披露。
    usable = [b for b in by_period.values() if b['ratios']]
    ordered = sorted(
        usable,
        key=lambda b: b['report_date'].isoformat() if hasattr(b['report_date'], 'isoformat') else str(b['report_date']),
        reverse=True,
    )[:periods]
    for bucket in reversed(ordered):  # 时间正序，趋势线从左到右
        ratios = sorted(bucket['ratios'], reverse=True)
        series.append(
            {
                'period': bucket['period'],
                'report_date': bucket['report_date'].isoformat()
                if hasattr(bucket['report_date'], 'isoformat')
                else str(bucket['report_date'])[:10],
                'basis': bucket['basis'],
                'stock_count': len(ratios),
                # 前十大合计占净值比：集中度的主口径（含权越高越集中）
                'top10_ratio': round(sum(ratios[:TOP_N]), 2) if ratios else None,
            }
        )
    for bucket in by_period.values():
        if not bucket['ratios']:
            skipped.append(
                {
                    'period': bucket['period'],
                    'basis': bucket['basis'],
                    'reason': '该期所有持仓行都没有占净值比，无法计算集中度',
                }
            )
    if len(series) >= 2:
        bases = {p['basis'] for p in series}
        note = (
            '前十大合计在两种披露口径下含义相同（都是最大的十只），故跨口径可比；每点标注披露口径与覆盖只数'
            if len(bases) > 1
            else ''
        )
    else:
        note = '仅一期有占比数据，趋势还看不出方向'
    return series, skipped, note


def build_holdings_penetration(
    db: Session,
    fund_code: Optional[str],
    *,
    benchmark_returns: Optional[Dict[Any, float]] = None,
    periods: int = CONCENTRATION_PERIODS,
) -> Dict[str, Any]:
    """组装 `holdings` 块。无基金 / 无披露时返回 `available=False` + 原因。"""
    if not fund_code:
        return {'available': False, 'reason': '无可分析的在管基金'}

    from app.domains.funds.models import FundHolding  # noqa: PLC0415

    base = {'fund_code': fund_code, 'basis_note': BASIS_NOTE}
    series, skipped, trend_note = _concentration(db, fund_code, periods)
    if not series:
        return {**base, 'available': False, 'reason': trend_note or '该基金无持仓披露'}

    latest = series[-1]
    if not benchmark_returns:
        return {**base, 'available': False, 'reason': '基准序列缺失（指数日线不足），无法做同期对照'}

    rows = (
        db.query(
            FundHolding.stock_code,
            FundHolding.stock_name,
            FundHolding.ratio,
            FundHolding.rank,
        )
        .filter(
            FundHolding.fund_code == fund_code,
            FundHolding.report_period == latest['period'],
            FundHolding.holding_basis == latest['basis'],
        )
        .order_by(FundHolding.ratio.desc())
        .limit(TOP_N)
        .all()
    )

    bench_level = _benchmark_level(benchmark_returns)
    since = min(bench_level) if bench_level else None
    symbols = {}
    for code, *_rest in rows:
        symbol = _prefixed(code)
        if symbol:
            symbols[code] = symbol
    price_series, adj_flags = _load_price_series(db, list(symbols.values()), since) if since else ({}, {})

    items: List[Dict[str, Any]] = []
    for code, name, ratio, rank in rows:
        symbol = symbols.get(code)
        if symbol is None:
            quote = {'available': False, 'reason': '非 A 股（港股等）本地无日线'}
        else:
            quote = _quote_for(price_series.get(symbol, []), bench_level, adj_flags.get(symbol, False))
        items.append(
            {
                'stock_code': code,
                'stock_name': name,
                'ratio_in_nv': None if ratio is None else round(float(ratio), 2),
                'rank': rank,
                'symbol': symbol,
                'quote': quote,
            }
        )

    covered = sum(1 for i in items if i['quote'].get('available'))
    return {
        **base,
        'available': True,
        'period': latest['period'],
        'report_date': latest['report_date'],
        'holding_basis': latest['basis'],
        'items': items,
        'concentration': series,
        'concentration_note': trend_note,
        'skipped_periods': skipped,
        'quote_coverage': {'covered': covered, 'total': len(items)},
        'reason': None if covered else '本地无这些个股的日线，先跑 scripts/backfill_holdings_stock_prices.py',
    }


__all__ = [
    'BASIS_NOTE',
    'CONCENTRATION_PERIODS',
    'MIN_QUOTE_POINTS',
    'TOP_N',
    'build_holdings_penetration',
]
