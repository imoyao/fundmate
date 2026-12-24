# -*- coding: utf-8 -*-
"""产品对比公共件（#1969）：入参归一 / 人数闸门 / 逐项「优 / 接近」/ 走势 / 块级降级。

三品类（基金 / 指数 / 基金经理）共用同一条「行 × 列」骨架，公共判据只写一份：

- **人数闸门**（`LIMITS`）后端是最终闸门，超了 400 带原因、不静默截断；
- **verdict** 服务端算（`verdicts_for`）：读数方向、相对差 < 5% 标「接近」、
  全部值都接近时全标 close——**不做总分、不做胜出项数、不排序**（D112）；
- **方向表**只读 `fund_risk_ranking.SORTABLE_METRICS`，不在本包重抄一份；
- **块级降级**（`safe_block`）：单块失败只给这一块 `reason`，不拖垮整页。
"""

from __future__ import annotations

import datetime as dt
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from loguru import logger
from sqlalchemy.orm import Session

#: 各品类对比人数区间（与前端 `COMPARE_LIMITS` 同一数字）
LIMITS: Dict[str, Tuple[int, int]] = {'fund': (2, 5), 'index': (2, 5), 'manager': (2, 4)}

#: 相对差判定线：低于它标「接近」，不硬选边（与前端 `CLOSE_RATIO` 同值）
CLOSE_RATIO = 0.05

#: 走势区间档位（前端 SegmentedControl 的取值集合）
RANGE_KEYS = ('1M', '3M', '6M', '1Y', '3Y', '5Y', 'ALL')

#: 走势档位 → `fetch_product_trend` 的档位键（ALL 走 5Y 回看 + 显式起始日）
_RANGE_TO_TREND = {'1M': '1M', '3M': '3M', '6M': '6M', '1Y': '1Y', '3Y': '3Y', '5Y': '5Y', 'ALL': '5Y'}

DISCLAIMER = '客观参考，非投资建议'

#: 风险指标行（顺序即前端表行顺序）：(指标键, 标签, 单位)
RISK_ROWS: Tuple[Tuple[str, str, Optional[str]], ...] = (
    ('sharpe', '夏普比率', None),
    ('sortino', '索提诺比率', None),
    ('calmar', '卡玛比率', None),
    ('upi', 'UPI', None),
    ('return_drawdown_ratio', '波回比', None),
    ('win_rate', '胜率', '%'),
    ('annual_volatility', '年化波动率', '%'),
    ('max_drawdown', '最大回撤', '%'),
    ('current_drawdown', '本轮回撤', '%'),
    ('ulcer_index', '溃疡指数', '%'),
)


def parse_symbols(raw: Sequence[str]) -> List[str]:
    """逗号分隔 / 多值参数 → 去重保序的裸代码列表（容忍空项与首尾空白）。"""
    codes: List[str] = []
    for chunk in raw:
        for item in str(chunk or '').split(','):
            code = item.strip()
            if code and code not in codes:
                codes.append(code)
    return codes


def check_gate(kind: str, symbols: Sequence[str]) -> None:
    """人数闸门：不在区间就抛 ``ValueError``（视图转 400，带原因不静默截断）。"""
    low, high = LIMITS[kind]
    if len(symbols) < low:
        raise ValueError(f'至少需要 {low} 个标的才能对比，收到 {len(symbols)} 个')
    if len(symbols) > high:
        raise ValueError(f'最多对比 {high} 个标的，收到 {len(symbols)} 个')


def normalize_range(value: Optional[str]) -> str:
    """区间档位归一；非法值回落 1Y（走势档位不构成 400）。"""
    key = (value or '').strip().upper()
    return key if key in RANGE_KEYS else '1Y'


def _numeric(values: Sequence[Any]) -> List[Tuple[int, float]]:
    return [(i, float(v)) for i, v in enumerate(values) if isinstance(v, (int, float)) and not isinstance(v, bool)]


def verdicts_for(values: Sequence[Any], direction: Optional[str]) -> List[Optional[str]]:
    """一行内按方向标 ``best`` / ``close`` / ``None``（不做总分、不做胜出计数）。

    - 相对差 < ``CLOSE_RATIO`` 视为「接近」，不硬选边（与 1:1 抽屉同一口径）；
    - 全部有效值都落在 5% 以内 → 全标 ``close``（没有赢家，就不硬造一个）；
    - 方向未知或有效值不足 2 个 → 整行不标记。
    """
    out: List[Optional[str]] = [None] * len(values)
    numeric = _numeric(values)
    if direction not in ('higher', 'lower') or len(numeric) < 2:
        return out
    best = max(v for _i, v in numeric) if direction == 'higher' else min(v for _i, v in numeric)
    scale = abs(best)
    rels = {i: (abs(v - best) / scale if scale > 0 else abs(v - best)) for i, v in numeric}
    if all(rel < CLOSE_RATIO for rel in rels.values()):
        for i in rels:
            out[i] = 'close'
        return out
    for i, rel in rels.items():
        if rel == 0:
            out[i] = 'best'
        elif rel < CLOSE_RATIO:
            out[i] = 'close'
    return out


def make_row(
    key: str,
    label: str,
    values: Sequence[Any],
    *,
    unit: Optional[str] = None,
    direction: Optional[str] = None,
    tip: Optional[str] = None,
) -> Dict[str, Any]:
    """统一行形状：``verdict`` 与 ``values`` 等长，服务端算好交给前端。"""
    return {
        'key': key,
        'label': label,
        'unit': unit,
        'direction': direction,
        'tip': tip,
        'values': list(values),
        'verdict': verdicts_for(values, direction),
    }


def matrix_payload(labels: Sequence[str], pairs: Dict[Tuple[int, int], Optional[float]]) -> Dict[str, Any]:
    """对称矩阵：对角线留空（自己不和自己比）。"""
    cells: List[List[Optional[float]]] = [
        [None if i == j else pairs.get((i, j)) for j in range(len(labels))] for i in range(len(labels))
    ]
    return {'labels': list(labels), 'cells': cells}


def safe_block(key: str, title: str, layout: str, build: Callable[[], Dict[str, Any]]) -> Dict[str, Any]:
    """单块独立降级：失败只让这一块给原因，不拖垮整页。"""
    try:
        payload = build()
    except Exception as exc:  # noqa: BLE001 — 块级降级是契约，不是吞错
        logger.warning(f'对比块组装失败 block={key}: {exc}')
        return {'key': key, 'title': title, 'layout': layout, 'rows': [], 'reason': '该块数据暂不可用'}
    return {'key': key, 'title': title, 'layout': layout, **payload}


def directions_of(metrics: Sequence[str]) -> Dict[str, Optional[str]]:
    """指标方向读权威表 ``fund_risk_ranking.SORTABLE_METRICS``（不重抄一份）。"""
    from app.services.fund_risk_ranking import SORTABLE_METRICS

    return {m: ('higher' if SORTABLE_METRICS.get(m, True) else 'lower') for m in metrics}


def risk_block(
    managers_or_codes: Sequence[str],
    rows_metrics: Sequence[Tuple[str, str, Optional[str]]],
    value_of: Callable[[str, str], Any],
    basis: str,
    title_absolute: str,
) -> Dict[str, Any]:
    """风险指标块：``basis='absolute'`` 用绝对值，``percentile`` 用同类分位（越大越好）。"""
    directions = directions_of([m for m, _l, _u in rows_metrics])
    rows = []
    for metric, label, unit in rows_metrics:
        values = [value_of(code, metric) for code in managers_or_codes]
        direction = 'higher' if basis == 'percentile' else directions.get(metric)
        rows.append(
            make_row(
                metric,
                label,
                values,
                unit='%' if (unit == '%' or basis == 'percentile') else None,
                direction=direction,
            )
        )
    title = f'{title_absolute}（同类分位）' if basis == 'percentile' else title_absolute
    reason = None if any(any(r['values']) for r in rows) else '暂无风险快照'
    return {'title': title, 'rows': rows, 'reason': reason}


#: 单条走势序列下发的点数上限（全历史档可能上千点，匀采样保住形状、别把响应撑爆）
TREND_POINT_CAP = 240


def downsample(points: Sequence[Sequence[Any]], cap: int = TREND_POINT_CAP) -> List[List[Any]]:
    """匀采样到 ``cap`` 点以内（保首尾，中间等距取）。点数不足原样返回。"""
    total = len(points)
    if total <= cap or cap < 2:
        return [list(p) for p in points]
    step = (total - 1) / (cap - 1)
    picked = [points[round(i * step)] for i in range(cap)]
    return [list(p) for p in picked]


def build_trend(
    db: Session,
    items: Sequence[Tuple[str, str, str]],
    range_key: str,
) -> Optional[Dict[str, Any]]:
    """归一化走势序列：``items`` = [(列 key, 取数 symbol, asset_type)]。

    全列都无序列返回 ``None``（前端整块不出，不画假曲线）。
    """
    from app.services.product_trend import fetch_product_trend

    series: List[Dict[str, Any]] = []
    for key, symbol, asset_type in items:
        try:
            payload = fetch_product_trend(
                db,
                symbol,
                asset_type=asset_type,
                range_key=_RANGE_TO_TREND[range_key],
                start_date=dt.date(1990, 1, 1) if range_key == 'ALL' else None,
            )
        except ValueError:
            payload = None
        if not payload:
            continue
        points = [[d, v] for d, v in zip(payload.get('dates') or [], payload.get('values') or []) if v is not None]
        if len(points) >= 2:
            series.append({'key': key, 'points': downsample(points)})
    if not series:
        return None
    return {'windows': list(RANGE_KEYS), 'series': series}


__all__ = [
    'CLOSE_RATIO',
    'DISCLAIMER',
    'LIMITS',
    'RANGE_KEYS',
    'RISK_ROWS',
    'TREND_POINT_CAP',
    'build_trend',
    'check_gate',
    'directions_of',
    'downsample',
    'make_row',
    'matrix_payload',
    'normalize_range',
    'parse_symbols',
    'risk_block',
    'safe_block',
    'verdicts_for',
]
