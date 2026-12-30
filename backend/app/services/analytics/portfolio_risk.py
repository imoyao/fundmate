# -*- coding: utf-8 -*-
"""组合级风险三件套（#1941 原卡顺序）：年化波动率 / 夏普 / VaR 95% / 最大回撤。

**单一标的**的风险指标早已有出口（``pro_risk`` → ``analytics/var.py``、``fund_risk_metrics``），
但「我这一篮子」的波动和「按我的市值，95% 单日最坏亏多少」一直没有——组合层只有
``benchmark_comparison`` 的最大回撤。本模块补上组合级波动率 / 夏普 / VaR，**零新数据源**：
序列就是 ``pnl_calendar.build_daily_pnl_series`` 的逐日行（``daily_pnl`` / ``net_worth``）。

## 口径（改之前先读）

- **日收益因子** = ``daily_pnl / |前一日 net_worth|``（与 ``performance/twr.py``
  ``chain_twr`` **同源同算式**；不用 ``rate`` 字段——它是 2 位小数的百分比，连乘/统计
  会把舍入误差放大）。任一天缺 ``daily_pnl`` 或前一日 ``net_worth`` 为 0 ⇒ 该日跳过。
- **年化波动率** = 日收益样本标准差（ddof=1）× √252 × 100，与
  ``fund_performance._annualized_volatility`` / ``analytics/var.py`` 同常数。
- **年化收益** = ``(Π(1 + r_i)) ** (365 / 跨度天数) − 1``，与 ``chain_twr`` 的年化同口径
  （自然日 365，不用 252 —— 同一页面不许两个年化基数）。
- **夏普** = （年化收益 − 无风险利率）/ 年化波动率；无风险利率取
  ``fund_risk_metrics.RISK_FREE_RATE_ANNUAL``（1.5%，与基金级夏普同一个常量）；
  波动率为 0 时不出值（不造 inf）。
- **VaR 95%** = 历史模拟法 nearest-rank（``k = ceil(0.05 × n)``，取升序第 k 小的日收益，
  与 ``analytics/var.py`` 同一算法、不插值）；金额 = VaR% × 期末净资产。
- **最小样本 60 个日收益**（``analytics/var.py::MIN_RETURNS``）：不足只给
  ``insufficient_reason``，不缩窗口凑数。
- **最大回撤** 复用 ``benchmark_comparison._max_drawdown_pct``（同一查表函数，
  不再写第二份峰谷算法）。
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

from app.services.analytics.benchmark_comparison import _max_drawdown_pct
from app.services.analytics.var import MIN_RETURNS, VAR_CONFIDENCE
from app.services.fund.fund_risk_metrics import RISK_FREE_RATE_ANNUAL, TRADING_DAYS_PER_YEAR

#: 窗口（自然日）：1 年 —— 与 ``pro_risk._RISK_RANGE`` / ``volatility_1y`` 同窗。
WINDOW_DAYS = 365

_CAVEATS = [
    '组合级指标由账户净资产与当日盈亏逐日派生（与收益日历同源），不是逐只基金加权',
    '波动率与 VaR 是历史分布的外推：假设过去一年的日收益分布重现，分布漂移时失效',
    '最大回撤沿日收益连乘曲线计算，缺数据日跳过不填 0',
]


def _daily_returns(days: Sequence[Dict[str, Any]]) -> List[Tuple[str, float]]:
    """``days`` → ``[(date, 日收益小数)]``（与 ``chain_twr`` 的 ``pnl / |前一日净资产|`` 同口径）。

    用 ``daily_pnl / |前一日 net_worth|``，不用 ``rate`` 字段（2 位小数百分比）；
    缺 ``daily_pnl`` / 缺 ``net_worth`` / 前一日 ``net_worth`` 为 0 的日子整日跳过。
    """
    out: List[Tuple[str, float]] = []
    prev_net_worth: Optional[float] = None
    for day in days or []:
        pnl = day.get('daily_pnl')
        nw = day.get('net_worth')
        if pnl is not None and nw is not None and prev_net_worth not in (None, 0):
            out.append((str(day.get('date')), float(pnl) / abs(prev_net_worth)))
        if nw is not None:
            prev_net_worth = float(nw)
    return out


def compute_portfolio_risk(days: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """逐日序列 → 组合级风险三件套（纯函数，不碰 db）。

    Returns 里的 ``annual_volatility`` / ``sharpe`` / ``var_95`` / ``annual_return``
    均为 ``None``（样本不足时），``insufficient_reason`` 说明原因——
    「算不出来」与「正好是 0」不得混成同一个数。
    """
    pairs = _daily_returns(days)
    returns = [r for _d, r in pairs]
    result: Dict[str, Any] = {
        'annual_volatility': None,
        'sharpe': None,
        'var_95': None,
        'var_95_yuan': None,
        'annual_return': None,
        'max_drawdown_pct': None,
        'sample_returns': len(returns),
        'as_of': pairs[-1][0] if pairs else None,
        'insufficient_reason': None,
        'risk_free_rate_pct': round(RISK_FREE_RATE_ANNUAL * 100, 2),
        'caveats': list(_CAVEATS),
    }
    if len(returns) < MIN_RETURNS:
        result['insufficient_reason'] = f'窗口内可算日收益样本不足（{len(returns)} < {MIN_RETURNS}），不出组合风险指标'
        return result

    mean = sum(returns) / len(returns)
    var = sum((r - mean) ** 2 for r in returns) / (len(returns) - 1)
    vol = round(math.sqrt(var) * math.sqrt(TRADING_DAYS_PER_YEAR) * 100, 2)
    result['annual_volatility'] = vol

    factor = 1.0
    for f in returns:
        factor *= 1.0 + f
    span = _span_days(pairs)
    if factor > 0 and span > 1:
        result['annual_return'] = round((factor ** (365.0 / span) - 1) * 100, 2)
    if result['annual_return'] is not None and vol:
        result['sharpe'] = round((result['annual_return'] - RISK_FREE_RATE_ANNUAL * 100) / vol, 2)

    n = len(returns)
    k = max(1, math.ceil((1.0 - VAR_CONFIDENCE) * n))
    var_pct = round(sorted(returns)[k - 1] * 100, 2)
    result['var_95'] = var_pct
    result['max_drawdown_pct'] = _max_drawdown_pct([day.get('rate') for day in (days or [])])

    net_worth = _last_net_worth(days)
    if net_worth is not None:
        result['var_95_yuan'] = round(net_worth * var_pct / 100.0, 2)
    return result


def _span_days(pairs: Sequence[Tuple[str, float]]) -> int:
    """首末有效日的日历天数（含首尾），失败回 0（不年化）。"""
    import datetime as dt

    try:
        start = dt.date.fromisoformat(pairs[0][0])
        end = dt.date.fromisoformat(pairs[-1][0])
    except (ValueError, IndexError):
        return 0
    return (end - start).days + 1


def _last_net_worth(days: Sequence[Dict[str, Any]]) -> Optional[float]:
    """序列里最后一个非空 ``net_worth``（VaR 金额的分母基数）。"""
    for day in reversed(list(days or [])):
        nw = day.get('net_worth')
        if nw is not None:
            return float(nw)
    return None


__all__ = ['WINDOW_DAYS', 'compute_portfolio_risk']
