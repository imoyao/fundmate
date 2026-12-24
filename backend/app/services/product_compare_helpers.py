# -*- coding: utf-8 -*-
"""产品对比服务的纯函数公共件（#1969）。

从 ``product_compare.py`` 拆出，避免单一服务文件顶破 800 行体量闸门：
- 数值 / 方向 / 逐项 verdict 判定（读权威表 ``SORTABLE_METRICS``，不重抄方向表）；
- 行 / 块 / 走势的统一信封形状（前端一套渲染器）；
- 走势序列归一到起点 100。

全部为无副作用纯函数，口径说明与取舍见 ``product_compare`` 模块 docstring。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

#: 走势可选区间档（与 ``product_trend.RANGE_DAYS`` 同键；前端 SegmentedControl 的选项）
TREND_WINDOWS = ('1M', '3M', '6M', '1Y', '3Y', '5Y')

#: 逐项「优 / 接近」的接近阈值：相对最优值的差 ≤ 5% 视为接近（与重叠度抽屉同一规则）
CLOSE_RATIO = 0.05


def num(value: Any) -> Optional[float]:
    """Decimal / None → JSON 友好的 float / None；不把缺失伪装成 0。"""
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def direction_flag(name: str) -> str:
    """指标方向（读权威表）→ ``higher`` / ``lower``。"""
    from app.services.fund_risk_ranking import SORTABLE_METRICS

    return 'higher' if SORTABLE_METRICS.get(name, True) else 'lower'


def verdicts(values: Sequence[Optional[float]], direction: Optional[str]) -> List[Optional[str]]:
    """逐项判定：``best``（该行最优） / ``close``（离最优 ≤ 5%） / ``None``（不判）。

    有效值不足 2 个或方向缺失时一律不判 —— 拿 1 个数说「它最优」没有意义。
    """
    out: List[Optional[str]] = [None] * len(values)
    valid = [v for v in values if v is not None]
    if len(valid) < 2 or direction not in ('higher', 'lower'):
        return out
    best = max(valid) if direction == 'higher' else min(valid)
    scale = max(abs(v) for v in valid)
    tolerance = abs(scale) * CLOSE_RATIO
    # 并列最优（如两只「同值」）不选边：都标 close，不硬说其中一个是唯一最优
    tied_best = sum(1 for v in valid if v == best) > 1
    for i, value in enumerate(values):
        if value is None:
            continue
        if value == best:
            out[i] = 'close' if tied_best else 'best'
        elif abs(value - best) <= tolerance:
            out[i] = 'close'
    return out


def table_row(
    key: str,
    label: str,
    unit: str,
    values: Sequence[Optional[float]],
    direction: Optional[str],
    *,
    judge: bool = True,
) -> Dict[str, Any]:
    return {
        'key': key,
        'label': label,
        'unit': unit,
        'direction': direction,
        'values': list(values),
        # 跨基金类型时绝对值不可直比：非分位行不发优/接近（不是「都一样好」）
        'verdict': verdicts(values, direction) if judge else [None] * len(values),
    }


def facts_row(key: str, label: str, values: Sequence[Any]) -> Dict[str, Any]:
    """文本类事实（成立日 / 公司 / 评级 …）：同属 table 行，但 ``verdict`` 恒为 null。

    刻意与数值行走同一种 layout —— 前端只有一份渲染器（``table`` / ``matrix`` 两种），
    为事实再开一个 layout 等于让前端长出第二套分支。
    """
    texts = ['—' if v is None or v == '' else str(v) for v in values]
    return {
        'key': key,
        'label': label,
        'unit': '',
        'direction': None,
        'values': texts,
        'verdict': [None] * len(texts),
    }


def block(
    key: str, title: str, layout: str, *, caveats: Optional[Sequence[str]] = None, **payload: Any
) -> Dict[str, Any]:
    """块信封：``caveats`` 为必填字段（可为空数组），与前端 CompareBlock 类型对齐。"""
    out: Dict[str, Any] = {'key': key, 'title': title, 'layout': layout, 'caveats': list(caveats or ())}
    out.update(payload)
    return out


def trend_block(range_key: Optional[str], series: List[Dict[str, Any]], reason: str) -> Dict[str, Any]:
    """走势块统一形状（与前端 CompareTrend 逐字段对齐）。

    ``available:false`` 时带一句 ``reason``，前端只展示原因、不画空曲线；
    ``windows`` 保留给旧文档/接口消费方，前端只用 ``range`` 与 ``series``。
    """
    return {
        'range': range_key,
        'windows': list(TREND_WINDOWS),
        'available': bool(series),
        'reason': None if series else reason,
        'series': series,
    }


def normalized_points(trend: Optional[Dict[str, Any]]) -> List[List[Any]]:
    """把走势序列归一到起点 = 100（同区间起点同刻度，才比得出相对强弱）。"""
    if not trend:
        return []
    dates = trend.get('dates') or []
    values = trend.get('values') or []
    if len(dates) < 2 or len(dates) != len(values):
        return []
    base = None
    for value in values:
        if value is not None and float(value) > 0:
            base = float(value)
            break
    if base is None:
        return []
    return [[d, round(float(v) / base * 100, 2)] for d, v in zip(dates, values) if v is not None]


__all__ = [
    'CLOSE_RATIO',
    'TREND_WINDOWS',
    'block',
    'direction_flag',
    'facts_row',
    'normalized_points',
    'num',
    'table_row',
    'trend_block',
    'verdicts',
]
