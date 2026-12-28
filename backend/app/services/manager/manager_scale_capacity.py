# -*- coding: utf-8 -*-
"""经理事实层 P0 维度②：规模路径与容量（#4165）。

## 回答什么问题

`scale` 块只给「最新一期规模 + 分位 + 近两季净赎回」，`scale_trend` 只给规模与滚动 α
的双轴序列。事实层还缺一条**季度规模路径**（连续几期净资产、环比/同比增速）和
可核验的**容量约束信号**，LM 因而写不出「规模变大后超额被摊薄」这类因果判断的原料。

## 信号是机械的，不含因果断言

- 规模分位超限：同市值档池分位 ≥ `SIZE_PERCENTILE_LIMIT`（80）；
- 规模快速膨胀：同比增速 ≥ `RAPID_GROWTH_YOY_PCT`；
- 净赎回负反馈：近两季净赎回 / 期初份额 ≥ `REDEEM_RATIO_LIMIT`（20%）。

每条信号都带 `observed` / `threshold` / `triggered`；输入缺失时 `triggered=None`
并给 `reason`——**不把「算不出」当成「没触发」**。

## 单位

`fund_scale_history` 上游原值即**亿元 / 亿份**（见模型注释），本块沿用并在字段名
标 `_yi`，不做换算。规模对策略影响只写「哪些信号被触发 / 哪些不可用」，不替用户下结论。
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any, Dict, List, Mapping, Optional, Sequence

from sqlalchemy.orm import Session

from app.services.manager.manager_scale import (
    REDEEM_RATIO_LIMIT,
    SCALE_HISTORY_MISSING_REASON,
    SIZE_PERCENTILE_LIMIT,
    ScalePoint,
    load_scale_history,
)

#: 规模序列最多取多少期（季频 24 期 = 6 年）
MAX_SERIES_POINTS = 24
#: 规模快速膨胀判据（同比增速，%）
RAPID_GROWTH_YOY_PCT = 50.0

BASIS_NOTE = (
    '规模与份额取季报期末值（亿元/亿份，上游原值）；环比=相邻两期净资产增速，'
    '同比=与约一年前最近一期比；容量信号按固定阈值机械判定，不可用记 null 不记 0'
)


def _iso(value: Any) -> Optional[str]:
    if value is None:
        return None
    return value.isoformat() if hasattr(value, 'isoformat') else str(value)[:10]


def _pct_change(current: Optional[float], base: Optional[float]) -> Optional[float]:
    if current is None or base is None or base <= 0:
        return None
    return round((current - base) / base * 100.0, 2)


def _series(points: Sequence[ScalePoint]) -> List[Dict[str, Any]]:
    """降序输入 → 升序输出，并逐点算环比增速（需要更老的一期做分母）。"""
    asc = list(reversed(points))
    out: List[Dict[str, Any]] = []
    for idx, p in enumerate(asc):
        prev_assets = asc[idx - 1].net_assets if idx > 0 else None
        out.append(
            {
                'report_date': _iso(p.report_date),
                'net_assets_yi': None if p.net_assets is None else round(p.net_assets, 4),
                'total_shares_yi': None if p.total_shares is None else round(p.total_shares, 4),
                'qoq_growth_pct': _pct_change(p.net_assets, prev_assets),
            }
        )
    return out


def _yoy_base(points: Sequence[ScalePoint]) -> Optional[ScalePoint]:
    """约一年前最近的一期（容差 ±60 天，避免非季末的杂散日期把同比带偏）。"""
    latest = points[0].report_date
    target = latest - timedelta(days=365)
    candidates = [p for p in points[1:] if abs((p.report_date - target).days) <= 60]
    return min(candidates, key=lambda p: abs((p.report_date - target).days)) if candidates else None


def _pct_signal(key: str, label: str, observed: Optional[float], threshold: float, reason: str) -> Dict[str, Any]:
    if observed is None:
        return {
            'key': key,
            'label': label,
            'observed': None,
            'threshold': threshold,
            'triggered': None,
            'reason': reason,
        }
    return {
        'key': key,
        'label': label,
        'observed': observed,
        'threshold': threshold,
        'triggered': observed >= threshold,
        'reason': None,
    }


def _capacity_signals(
    scale_block: Optional[Mapping[str, Any]],
    yoy: Optional[float],
    yoy_base: Optional[ScalePoint],
) -> List[Dict[str, Any]]:
    """三条容量信号；来源块缺失/不可用时 `triggered=None` + reason。"""
    pct = (scale_block or {}).get('scale_percentile') or {}
    if pct.get('available'):
        observed = pct.get('percentile')
        pct_signal = {
            'key': 'scale_percentile_over_limit',
            'label': '同市值档规模分位超限',
            'observed': observed,
            'threshold': SIZE_PERCENTILE_LIMIT,
            'triggered': observed is not None and observed >= SIZE_PERCENTILE_LIMIT,
            'pool_size': pct.get('pool_size'),
            'reason': None,
        }
    else:
        pct_signal = {
            'key': 'scale_percentile_over_limit',
            'label': '同市值档规模分位超限',
            'observed': None,
            'threshold': SIZE_PERCENTILE_LIMIT,
            'triggered': None,
            'pool_size': pct.get('pool_size'),
            'reason': pct.get('reason') or '规模分位未计算（缺规模块）',
        }

    yoy_reason = '无可比同比基数（约一年前无规模数据）' if yoy_base is None else '同比增速可算'
    growth_signal = _pct_signal(
        'rapid_growth_yoy',
        '规模同比快速膨胀',
        yoy,
        RAPID_GROWTH_YOY_PCT,
        yoy_reason if yoy is None else '',
    )

    redeem = (scale_block or {}).get('redeem') or {}
    redeem_signal = _pct_signal(
        'net_redeem_feedback',
        '净赎回占期初份额超限',
        redeem.get('ratio') if redeem.get('available') else None,
        REDEEM_RATIO_LIMIT,
        redeem.get('reason') or '净赎回数据不足',
    )
    return [pct_signal, growth_signal, redeem_signal]


def _capacity_note(signals: Sequence[Mapping[str, Any]]) -> str:
    """把信号翻成一句可核对的备注（只陈述信号状态，不做因果断言）。"""
    parts: List[str] = []
    for s in signals:
        if s.get('triggered') is True:
            parts.append(f'触发「{s["label"]}」（观测 {s["observed"]}，阈值 {s["threshold"]}）')
        elif s.get('triggered') is None:
            parts.append(f'「{s["label"]}」不可用：{s.get("reason") or "数据不足"}')
    if not parts:
        return '未触发任何容量约束信号（分位、同比、净赎回均在阈值内）'
    return '；'.join(parts)


def _rolling_alpha_summary(scale_trend: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    """从 `scale_trend` 摘出滚动 α 首尾值（不重算第二份 α）。"""
    points = (scale_trend or {}).get('points') or []
    vals = [p for p in points if p.get('rolling_alpha_annual') is not None]
    if not vals:
        return {
            'available': False,
            'earliest': None,
            'latest': None,
            'earliest_period': None,
            'latest_period': None,
            'reason': (scale_trend or {}).get('reason') or '滚动 α 未计算',
        }
    return {
        'available': True,
        'earliest': vals[0]['rolling_alpha_annual'],
        'latest': vals[-1]['rolling_alpha_annual'],
        'earliest_period': vals[0]['report_date'],
        'latest_period': vals[-1]['report_date'],
        'reason': None,
    }


def build_scale_capacity(
    db: Session,
    fund_code: Optional[str],
    scale_block: Optional[Mapping[str, Any]] = None,
    scale_trend: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """组装 `scale_capacity` 块（维度②）。无规模历史时 `coverage=unavailable`。"""
    base: Dict[str, Any] = {
        'fund_code': fund_code,
        'coverage': 'unavailable',
        'available': False,
        'basis_note': BASIS_NOTE,
        'latest_period': None,
        'latest_net_assets_yi': None,
        'series': [],
        'growth': {'qoq_pct': None, 'yoy_pct': None, 'yoy_base_period': None},
        'capacity_signals': [],
        'capacity_note': None,
        'rolling_alpha': None,
        'reason': None,
    }
    if not fund_code:
        return {**base, 'reason': '无可分析的在管基金'}
    points = load_scale_history(db, fund_code, limit=MAX_SERIES_POINTS)
    if not points:
        return {**base, 'reason': SCALE_HISTORY_MISSING_REASON}

    latest = points[0]
    base_point = _yoy_base(points)
    yoy = (
        _pct_change(latest.net_assets, base_point.net_assets)
        if base_point is not None and latest.report_date != base_point.report_date
        else None
    )
    series = _series(points)
    growth = {
        'qoq_pct': series[-1]['qoq_growth_pct'],
        'yoy_pct': yoy,
        'yoy_base_period': _iso(base_point.report_date) if base_point is not None else None,
    }
    signals = _capacity_signals(scale_block, yoy, base_point)
    partial = any(s.get('triggered') is None for s in signals)
    return {
        **base,
        'coverage': 'partial' if partial else 'available',
        'available': True,
        'latest_period': _iso(latest.report_date),
        'latest_net_assets_yi': None if latest.net_assets is None else round(latest.net_assets, 4),
        'series': series,
        'growth': growth,
        'capacity_signals': signals,
        'capacity_note': _capacity_note(signals),
        'rolling_alpha': _rolling_alpha_summary(scale_trend),
        'reason': None,
    }


__all__ = [
    'BASIS_NOTE',
    'MAX_SERIES_POINTS',
    'RAPID_GROWTH_YOY_PCT',
    'build_scale_capacity',
]
