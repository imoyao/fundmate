# -*- coding: utf-8 -*-
"""超额形态诊断：月度超额集中度、波动、超额回撤与上下行捕获（纯函数，无 IO）。

回答「超额是细水长流，还是靠少数几个月爆发」——这是 α/t 值与四判据都回答不了的问题。
原料只用 ``_assemble`` 已算好的基金日收益与基准日收益，不新增任何外部数据源，
也不改动因子回归口径（同一份日收益序列）。
"""

from __future__ import annotations

import math
from datetime import date
from typing import Any, Dict, List, Mapping, Optional, Tuple

#: 一个自然月至少要有这么多个共同交易日才计入月度统计，避免半截月/建仓期造出极端值
MIN_DAYS_PER_MONTH = 10
#: 至少这么多完整月才给出形态判断
MIN_MONTHS = 6
#: 集中度取前 N 个正超额月（参考研究档的「最好 5 个月贡献」）
TOP_MONTHS = 5
#: 两口径差额达到这个百分点才算「明显不同」，避免用四舍五入噪音写解读
GAP_MATERIAL_PP = 0.5


def _empty_block(reason: str) -> Dict[str, Any]:
    return {
        'coverage': 'unavailable',
        'available': False,
        'sample_months': 0,
        'top_months': TOP_MONTHS,
        'top5_share_pct': None,
        'monthly_excess_std_pct': None,
        'excess_max_drawdown_pct': None,
        'up_capture_pct': None,
        'down_capture_pct': None,
        'positive_months': 0,
        'negative_months': 0,
        'monthly': [],
        'reason': reason,
        'basis': (
            '月度收益按共同交易日复利，月度超额=基金累计收益−基准累计收益（百分点）；'
            f'最好 {TOP_MONTHS} 个月贡献占比=前 {TOP_MONTHS} 大正超额月之和 ÷ 所有正超额月之和；'
            '上下行捕获按基准上涨/下跌月分组的均值比；仅用本地日频净值与基准序列，不补缺失日。'
        ),
    }


def _monthly_compound(daily: Mapping[date, float], month: str) -> Optional[Tuple[float, int]]:
    """同月日收益复利：返回 (累计收益, 交易日数)；任一日缺失/异常则该月作废。"""
    product = 1.0
    count = 0
    for day, ret in daily.items():
        if day.strftime('%Y-%m') != month:
            continue
        if ret is None or isinstance(ret, bool) or not isinstance(ret, (int, float)):
            return None
        val = float(ret)
        if not math.isfinite(val) or val <= -1.0:
            return None
        product *= 1.0 + val
        count += 1
    return (product - 1.0, count) if count else None


def _collect_monthly_rows(
    fund_returns: Mapping[date, float],
    benchmark_returns: Mapping[date, float],
    months: List[str],
) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for month in months:
        f = _monthly_compound(fund_returns, month)
        b = _monthly_compound(benchmark_returns, month)
        if f is None or b is None or min(f[1], b[1]) < MIN_DAYS_PER_MONTH:
            continue
        rows.append(
            {
                'month': month,
                'fund_pct': round(f[0] * 100.0, 2),
                'bench_pct': round(b[0] * 100.0, 2),
                'excess_pct': round((f[0] - b[0]) * 100.0, 2),
            }
        )
    return rows


def _max_drawdown_of_excess(excess_pcts: List[float]) -> Optional[float]:
    """累计超额净值的最大回撤（百分点）；超额本身可负，回撤按净值 1→∏(1+e) 计算。"""
    if not excess_pcts:
        return None
    nav = 1.0
    peak = 1.0
    worst = 0.0
    for e in excess_pcts:
        nav *= 1.0 + e / 100.0
        peak = max(peak, nav)
        worst = min(worst, (nav / peak - 1.0) * 100.0) if peak > 0 else worst
    return round(worst, 2)


def _capture(fund: List[float], bench: List[float]) -> Optional[float]:
    if not fund or not bench:
        return None
    avg_bench = sum(bench) / len(bench)
    if abs(avg_bench) < 1e-9:
        return None
    return round((sum(fund) / len(fund)) / avg_bench * 100.0, 2)


def _top_share(excesses: List[float]) -> Optional[float]:
    positives = sorted((e for e in excesses if e > 0), reverse=True)
    if len(positives) < TOP_MONTHS or sum(positives) <= 0:
        return None
    return round(sum(positives[:TOP_MONTHS]) / sum(positives) * 100.0, 2)


def _excess_volatility(excesses: List[float]) -> Optional[float]:
    if len(excesses) < 2:
        return None
    mean = sum(excesses) / len(excesses)
    variance = sum((e - mean) ** 2 for e in excesses) / (len(excesses) - 1)
    return round(math.sqrt(variance), 2)


def build_excess_shape(
    fund_returns: Mapping[date, float],
    benchmark_returns: Mapping[date, float],
) -> Dict[str, Any]:
    """按共同交易日聚合月度超额，输出形态诊断块（缺数显式 None + reason）。"""
    common = sorted(set(fund_returns) & set(benchmark_returns))
    if len(common) < MIN_DAYS_PER_MONTH * MIN_MONTHS:
        return _empty_block('基金与基准共同交易日不足，无法计算月度超额形态')
    months = sorted({d.strftime('%Y-%m') for d in common})
    rows = _collect_monthly_rows(fund_returns, benchmark_returns, months)
    if len(rows) < MIN_MONTHS:
        return _empty_block(f'完整共同交易日月度样本不足 {MIN_MONTHS} 个月（{len(rows)} 个）')
    excesses = [r['excess_pct'] for r in rows]
    up = [(r['fund_pct'], r['bench_pct']) for r in rows if r['bench_pct'] > 0]
    down = [(r['fund_pct'], r['bench_pct']) for r in rows if r['bench_pct'] < 0]
    return {
        **_empty_block(''),
        'coverage': 'available',
        'available': True,
        'sample_months': len(rows),
        'top5_share_pct': _top_share(excesses),
        'monthly_excess_std_pct': _excess_volatility(excesses),
        'excess_max_drawdown_pct': _max_drawdown_of_excess(excesses),
        'up_capture_pct': _capture([x[0] for x in up], [x[1] for x in up]),
        'down_capture_pct': _capture([x[0] for x in down], [x[1] for x in down]),
        'positive_months': sum(1 for e in excesses if e > 0),
        'negative_months': sum(1 for e in excesses if e < 0),
        'monthly': rows,
        'reason': None,
    }


__all__ = [
    'GAP_MATERIAL_PP',
    'MIN_DAYS_PER_MONTH',
    'MIN_MONTHS',
    'TOP_MONTHS',
    'build_excess_shape',
]
