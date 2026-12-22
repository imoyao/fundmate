# -*- coding: utf-8 -*-
"""策略诊断组装（#2225）——把「持仓 + 净值 + 策略」拼成用户能看懂的结果。

设计取向
    - **只读**：不写库、不产生副作用，用户刷新即重算，无状态残留；
    - **诚实降级**：数据不足时返回 WATCH 并说明缺什么，绝不编造信号；
    - 只陈述客观事实（「趋势成立 / 走弱 / 结束」），**不给买卖指令**——这是合规底线。

P0 不落库的原因（避免过度工程）
    诊断场景的消费方式是「用户打开页面时看一眼」，落一张信号日志表既不改善体验、
    又立刻带来迁移 / 数据域登记 / 只写不读的负担（AGENTS.md「数据策略」明确禁止）。
    状态持久化留给 P1 提醒（那时才真正需要「上次是什么状态」）。
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Mapping, Sequence

from loguru import logger

from app.services.strategy_engine import strategies as _strategy_plugins  # noqa: F401  —— 导入即完成策略注册
from app.services.strategy_engine.behavior_profile import (
    BehaviorProfile,
    TradeRecord,
    account_actual_vs_hold,
    build_behavior_profile,
    early_exit_split_summary,
)
from app.services.strategy_engine.contracts import SeriesPoint, StrategyContext
from app.services.strategy_engine.data_provider import DataProvider, extract_fund_code
from app.services.strategy_engine.registry import registry

#: 诊断默认供给：净值序列 + 本地指数估值（价值投资在无指数映射的标的上降级 WATCH）
DEFAULT_DATA_SUPPLY = ('nav', 'valuation')

#: 行为画像取净值序列时，从最早买入日回退的自然日数（#2637）。
#: 需覆盖两处**买入前**回看：`chase_buy_ratio` 的 20 个净值日、`buy_percentile`
#: 的 365 自然日窗口；取 400 天留足非交易日与数据缺口的余量。
_NAV_LOOKBACK_DAYS = 400


def list_strategies(available: Sequence[str] = DEFAULT_DATA_SUPPLY) -> list[dict]:
    """列出当前数据条件下**可运行**的策略及其元信息（供前端策略卡片与文档站引用）。"""
    return [
        {
            'code': s.meta.code,
            'name': s.meta.name,
            'family': s.meta.family.value,
            'summary': s.meta.summary,
            'discipline': s.meta.discipline,
            'params': dict(s.meta.params_schema),
            'required_data': sorted(s.meta.required_data),
        }
        for s in registry.satisfiable(available)
    ]


def _load_extras(provider: DataProvider, symbol: str, strategies: Sequence[Any]) -> dict[str, Any]:
    """按所选策略的 `required_data` 取按标的供给的额外数据；失败按缺失降级。"""
    extra: dict[str, Any] = {}
    needs_valuation = any('valuation' in s.meta.required_data for s in strategies)
    if needs_valuation:
        try:
            valuation = provider.valuation_snapshot(symbol)
        except Exception as exc:  # 估值是可选增强，取数失败不阻断净值策略
            logger.warning(f'[策略诊断] 估值取数失败，按无估值降级 {symbol!r}: {exc!r}')
            valuation = None
        if valuation:
            extra['valuation'] = valuation
    return extra


def diagnose_symbol(
    provider: DataProvider,
    symbol: str,
    name: str = '',
    asset_type: str = '',
    strategy_codes: Sequence[str] | None = None,
    params: Mapping[str, Mapping[str, object]] | None = None,
    limit: int = 260,
) -> dict:
    """诊断单个标的：返回各策略的当前信号。

    `strategy_codes` 为空 → 跑所有「当前数据可满足」的策略。
    """
    series = provider.nav_series(symbol, limit=limit)
    codes = list(strategy_codes) if strategy_codes else [s.code for s in registry.satisfiable(DEFAULT_DATA_SUPPLY)]
    strategies = [s for s in (registry.get(code) for code in codes) if s is not None]
    extra = _load_extras(provider, symbol, strategies)

    signals = []
    for strategy in strategies:
        ctx = StrategyContext(
            symbol=symbol,
            name=name,
            asset_type=asset_type,
            series=series,
            params=(params or {}).get(strategy.code, {}),
            extra=extra,
        )
        signals.append(strategy.evaluate(ctx).to_dict())

    return {
        'symbol': symbol,
        'name': name,
        'asset_type': asset_type,
        'sample_size': len(series),
        'as_of': series[-1].date.isoformat() if series else None,
        'data_sufficient': bool(series),
        'signals': signals,
    }


def diagnose_holdings(
    provider: DataProvider,
    family_id: int,
    strategy_codes: Sequence[str] | None = None,
    limit: int = 260,
) -> dict:
    """对家庭全部在持仓位做诊断。**只读**，不写库。"""
    holdings = provider.holdings(family_id)
    items = [
        diagnose_symbol(
            provider,
            symbol=h.symbol,
            name=h.name,
            asset_type=h.asset_type,
            strategy_codes=strategy_codes,
            limit=limit,
        )
        for h in holdings
    ]
    return {
        'family_id': family_id,
        'holding_count': len(holdings),
        'items': items,
    }


def _nav_start_for(trades: Sequence[TradeRecord]) -> date | None:
    """行为画像取净值序列的起点（#2637）：最早**买入日**回退 `_NAV_LOOKBACK_DAYS`。

    为何不是「从最早买入日开始取」（只补未来、不补过去）
        `chase_buy_ratio` 要看买入**前** 20 个净值日的涨幅，`buy_percentile` 要看
        买入日往前 365 自然日的同类收益；从买入日起取会让这两项在最早一笔买入上
        恒缺，等于用「修一半」的方式制造新的静默降级。

    为何只在有买入流水时才回退
        无买入流水的标的用不上 `forward_return` / `buy_percentile`，沿用默认的近端
        `limit` 即可，避免为它们做全量读。
    """
    buy_days = [t.trade_date for t in trades if t.side == 'buy']
    if not buy_days:
        return None
    return min(buy_days) - timedelta(days=_NAV_LOOKBACK_DAYS)


def behavior_profiles(
    provider: DataProvider,
    family_id: int,
    symbols: Sequence[str] | None = None,
    limit: int = 260,
) -> dict:
    """行为反推：用真实流水 + 净值，算出用户**实际**在用什么策略（#2225）。

    输出只陈述用户自己的历史事实，不给出任何未来倾向性意见。

    买入侧指标（#2382）
        - `forward_return`（买点质量）与 `buy_percentile`（是否追高）逐标的计算；
          同类分位需要同类型基金净值，由 provider 分步查询（本地库，无外部请求）；
        - 账户层 `actual_vs_hold` 进 summary：实际收益 vs「每笔买入后持有到期末」。

    净值窗口覆盖（#2637）
        逐标的按 `_nav_start_for` 回退到**最早买入日之前**再取全量，而不是固定取
        最近 `limit` 条。固定近端会让早于窗口的买入在 `forward_return` 里被错位索引，
        产出一个不报错的错误值——修复前实测 016600 的 h20 报 +77.93%（7 笔全胜），
        真实值为 −9.19%（7 笔全负），连正负号都是反的。
    """
    holdings = provider.holdings(family_id)
    target_symbols = list(symbols) if symbols else [h.symbol for h in holdings]
    name_by_symbol = {h.symbol: h.name for h in holdings}
    # 身份键映射（D193）：grouped 按身份分组，查表也必须用身份，否则同一标的的写法
    # 变体（买入 SZ001937、卖出 001937）在这里查不到任何一笔流水。
    key_by_symbol = {h.symbol: (h.symbol_key or h.symbol) for h in holdings}
    if not target_symbols:
        return {'family_id': family_id, 'profiles': [], 'summary': _empty_summary()}

    trades = provider.trades(family_id, symbols=target_symbols)
    grouped = provider.group_trades_by_symbol(trades)
    # 同类分位一次性取回（#2639）：按类型归并后每个类型只扫一次并集区间，
    # 不能等到循环里逐个买入日调——那样就退回「N 个买入日各扫一遍窗口」。
    peer_maps = _peer_year_returns_by_symbol(provider, target_symbols, grouped, key_by_symbol)

    profiles: list[dict] = []
    series_by_symbol: dict[str, tuple[SeriesPoint, ...]] = {}
    for symbol in target_symbols:
        symbol_trades = grouped.get(key_by_symbol.get(symbol, symbol), [])
        series = provider.nav_series(symbol, limit=limit, start=_nav_start_for(symbol_trades))
        series_by_symbol[symbol] = series
        profile = build_behavior_profile(
            symbol=symbol,
            trades=symbol_trades,
            series=series,
            peer_year_returns=peer_maps.get(symbol),
        )
        payload = profile.to_dict()
        payload['name'] = name_by_symbol.get(symbol, '')
        profiles.append(payload)

    summary = _summarize(profiles)
    summary['actual_vs_hold'] = account_actual_vs_hold(
        [t for t in trades if t.symbol in series_by_symbol],
        series_by_symbol,
    )
    return {
        'family_id': family_id,
        'profiles': profiles,
        'summary': summary,
    }


def _peer_year_returns_by_symbol(
    provider: DataProvider,
    symbols: Sequence[str],
    grouped: dict[str, list[TradeRecord]],
    key_by_symbol: dict[str, str],
) -> dict[str, dict[date, tuple[float, ...]]]:
    """一次请求的同类近 1 年收益率：按 `{symbol: {买入日: 同类集合}}` 返回（#2382 / #2639）。

    去重键 = `(裸码, 买入日)`：同一 symbol 同一天的多笔买入共享一次取数。
    全部标的的需求**合并成一批**交给 provider——provider 内部再按 `fund_type_id`
    归并、每个类型只扫一次并集区间。逐标的调用的写法在真库上要多读十几倍的行
    （见 `DataProvider.peer_year_returns_for` 的说明），别再改回循环里单点取。

    取数失败（库异常等）整体按「无同类数据」降级，不阻断画像其余字段。
    批量化把失败面从「一个键」放大到「整个请求」，所以失败要**留下日志**——
    否则 `buy_percentile` 整列变 None 时无从判断是「同类不足」还是「取数挂了」。
    """
    wanted: list[tuple[str, date]] = []
    buy_days_by_symbol: dict[str, tuple[date, ...]] = {}
    for symbol in symbols:
        code = extract_fund_code(symbol)
        if not code:
            continue
        days = tuple(
            sorted({t.trade_date for t in grouped.get(key_by_symbol.get(symbol, symbol), []) if t.side == 'buy'})
        )
        if not days:
            continue
        buy_days_by_symbol[symbol] = days
        wanted.extend((code, day) for day in days)
    if not wanted:
        return {}

    try:
        fetched = provider.peer_year_returns_for(wanted)
    except Exception as exc:  # 取数失败不阻断画像（诚实降级），但要留痕
        logger.warning(f'[行为画像] 同类分位取数失败，本请求降级为无同类数据：{exc!r}')
        return {}

    out: dict[str, dict[date, tuple[float, ...]]] = {}
    for symbol, days in buy_days_by_symbol.items():
        code = extract_fund_code(symbol)
        if not code:
            continue
        peers_by_day: dict[date, tuple[float, ...]] = {}
        for day in days:
            peers = fetched.get((code, day))
            if peers:
                peers_by_day[day] = peers
        if peers_by_day:
            out[symbol] = peers_by_day
    return out


def _empty_summary() -> dict:
    return {
        'symbol_count': 0,
        'total_early_exit_cost': 0.0,
        'early_exit_split': None,
        'avg_hold_days': None,
        'avg_chase_buy_ratio': None,
        'dominant_style': 'unknown',
        'dominant_label': '暂无样本',
        'actual_vs_hold': None,
    }


def _summarize(profiles: Sequence[Mapping[str, object]]) -> dict:
    """汇总画像：给出**整体风格**与代价总量。

    `total_early_exit_cost` 为负表示提前卖出总体上躲过了下跌——如实呈现，不取绝对值。
    """
    scored = [p for p in profiles if p.get('trade_count')]
    if not scored:
        return _empty_summary()

    costs = [float(p['early_exit_cost']) for p in scored if p.get('early_exit_cost') is not None]
    holds = [float(p['avg_hold_days']) for p in scored if p.get('avg_hold_days') is not None]
    chases = [float(p['chase_buy_ratio']) for p in scored if p.get('chase_buy_ratio') is not None]
    pcts = [float(p['buy_percentile']) for p in scored if p.get('buy_percentile') is not None]

    tally: dict[str, int] = {}
    for p in scored:
        tally[str(p['classified_as'])] = tally.get(str(p['classified_as']), 0) + 1
    dominant = max(tally.items(), key=lambda kv: kv[1])[0] if tally else 'unknown'
    label = next((str(p['classified_label']) for p in scored if p['classified_as'] == dominant), '')

    return {
        'symbol_count': len(scored),
        'total_early_exit_cost': round(sum(costs), 2) if costs else None,
        'early_exit_split': early_exit_split_summary(scored),
        'avg_hold_days': round(sum(holds) / len(holds), 1) if holds else None,
        'avg_chase_buy_ratio': round(sum(chases) / len(chases), 1) if chases else None,
        'avg_buy_percentile': round(sum(pcts) / len(pcts), 1) if pcts else None,
        'dominant_style': dominant,
        'dominant_label': label,
    }


def profile_to_dict(profile: BehaviorProfile) -> dict:
    return profile.to_dict()
