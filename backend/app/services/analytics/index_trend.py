# -*- coding: utf-8 -*-
"""指数趋势位置（#1944 第 4 项余项）：区间动量 + 均线偏离，**纯函数**。

回答两个客观问题：**「近 3/6/12 个月涨了多少」**与**「最新点位在近 20/60/120
交易日均线的上方还是下方、偏离多少」**。只给事实，不判断该不该买卖。

口径（改之前先读）：
1. **动量窗口与 index-returns 同一算法**：直接调 ``index_metrics.compute_period_returns``
   并传入本模块的窗口集（自然月回溯、月末钳位、锚数据日），不另写第二份窗口算法；
2. **均线是收盘价的简单算术平均**（近 N 个交易日），与 ``strategy_engine.contracts.
   simple_moving_average`` 同定义；样本 < N 个交易日 ⇒ 该窗口 ``available=False``
   + ``reason``，**不缩窗口凑数、不把早期点当均线**；
3. **偏离度** = (最新收盘 / 均线 − 1) × 100（%）：正 = 在均线上方，负 = 下方；
4. **缺数一律 None**，不补 0（「没算出来」≠「偏离 0%」）；
5. **只出事实，不出动作**：不给「突破均线该追」「动量转弱该减」这类措辞（D112）。
"""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Optional, Sequence, Tuple

DISCLAIMER = '客观参考，非投资建议'

SOURCE_TREND = 'index_daily（与 index-returns 同源日线）'

#: 均线窗口（交易日）：约 1 个月 / 1 个季度 / 半年。
MA_WINDOWS: Tuple[int, ...] = (20, 60, 120)

#: 动量窗口（自然月）：与 index-returns 同口径，其中 m6 是本块新增的窗口键。
MOMENTUM_WINDOWS: Tuple[Tuple[str, Optional[int]], ...] = (('m3', 3), ('m6', 6), ('y1', 12))

_CAVEATS = [
    '均线是近 N 个交易日收盘价的简单平均；动量按自然月回溯（与阶段性收益同一算法）',
    '均线与动量都是历史点位的描述，不是趋势预测，也不构成买卖建议',
    '指数为价格指数（不含分红），与含分红再投的基金净值口径不同',
]


def _block(*, available: bool, reason: Optional[str], as_of: Optional[str]) -> Dict[str, Any]:
    """统一块信封：每块都带这五个键，缺数目的一律 None（不补 0）。"""
    return {
        'available': available,
        'reason': reason,
        'source': SOURCE_TREND,
        'as_of': as_of,
        'age_note': '均线取近 20/60/120 个交易日收盘均值；动量按自然月回溯（锚数据日，不是日历今天）',
    }


def _ma_row(window: int, series: Sequence[Tuple[date, float]]) -> Dict[str, Any]:
    """单窗口均线行：样本不足只给原因，给不出均线就不摆数字。"""
    closes = [float(c) for _d, c in series]
    if len(closes) < window:
        return {
            'window': window,
            'ma': None,
            'close': closes[-1] if closes else None,
            'deviation_pct': None,
            'available': False,
            'reason': f'日线样本不足（{len(closes)} < {window} 个交易日）',
        }
    ma = sum(closes[-window:]) / window
    last = closes[-1]
    deviation = round((last / ma - 1) * 100, 2) if ma > 0 else None
    return {
        'window': window,
        'ma': round(ma, 4),
        'close': round(last, 4),
        'deviation_pct': deviation,
        'available': deviation is not None,
        'reason': None if deviation is not None else '均线为非正数，无法算偏离',
    }


def _momentum(series: Sequence[Tuple[date, float]]) -> Dict[str, Any]:
    """区间动量：复用 index_metrics.compute_period_returns 的窗口算法（不写第二份）。"""
    from app.services.index.index_metrics import compute_period_returns

    rows = [(d.isoformat(), float(c)) for d, c in series if c is not None]
    result = compute_period_returns(rows, windows=MOMENTUM_WINDOWS, volatility=False)
    returns = (result or {}).get('returns') or {}
    return {key: returns.get(key) for key, _months in MOMENTUM_WINDOWS}


def build_trend_position(series: Sequence[Tuple[date, float]]) -> Dict[str, Any]:
    """指数趋势位置块：动量（3/6/12 月）+ 均线偏离（20/60/120 日）。

    Args:
        series: 日线 ``[(date, close)]``（任意顺序，内部按日期升序）。

    Returns:
        块信封（available / reason / source / as_of / age_note）+ ``momentum`` +
        ``ma``（三行，样本不足的行 ``available=False`` 带原因）+ ``caveats``。
        序列为空 ⇒ 整块 ``available=False``，momentum 全 None、ma 三行皆带原因。
    """
    points = sorted(
        ((d, float(c)) for d, c in (series or []) if c is not None and float(c) > 0),
        key=lambda x: x[0],
    )
    as_of = points[-1][0].isoformat() if points else None
    ma_rows: List[Dict[str, Any]] = [_ma_row(w, points) for w in MA_WINDOWS]
    block = _block(available=False, reason=None, as_of=as_of)
    block.update(
        {
            'momentum': _momentum(points) if points else {k: None for k, _m in MOMENTUM_WINDOWS},
            'ma': ma_rows,
            'caveats': list(_CAVEATS),
        }
    )
    if not points:
        block['reason'] = '暂无该指数日线点位序列'
        return block
    if not any(row['available'] for row in ma_rows):
        block['reason'] = f'日线样本不足（{len(points)} < {min(MA_WINDOWS)} 个交易日），不出均线偏离'
        return block
    block.update({'available': True, 'reason': None})
    return block


__all__ = [
    'DISCLAIMER',
    'MA_WINDOWS',
    'MOMENTUM_WINDOWS',
    'SOURCE_TREND',
    'build_trend_position',
]
