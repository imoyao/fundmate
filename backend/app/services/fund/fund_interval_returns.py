# -*- coding: utf-8 -*-
"""开放式基金的区间收益切面（窗口锚定净值末点，越界不退化首点）。

## 口径

- 起点取 ``>= start_date`` 的首个净值点，终点取序列末点；起点早于全部数据点时取首点
  （窗口比已披露历史更长，用可得的最长区间）。
- **起点晚于末点时返回 ``None``，不退化到首点**：退化会把整段可用序列的涨幅当成该
  窗口的收益——数据陈旧时（末点远早于今天）近1周/1月/1季/…/近2年全部复读同一个
  数字（2027-01 修复前的线上形态）。与 `fund_risk_metrics._rolling_window_navs`
  的「窗口起点落在序列之外就整指标不出值」同口径：宁可给「—」也不编一个窗口。
- 窗口**锚定序列末点（最新净值日）**而非 wall-clock today：净值最新日与今天差几天
  （周末/节假日）或数据整体陈旧时，按 today 切窗会让起点落到末点之后；锚在末点则
  「近1周…近5年」各自是相对同一 as_of 的回看窗口，与 `shape_gain` /
  `_rolling_window_navs` 的 as_of 语义一致。
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Sequence, Tuple


def interval_return(
    points: Sequence[Tuple[date, float]],
    start_date: date,
    min_points: int = 2,
) -> Optional[float]:
    """区间收益率（%）；起点晚于末点 / 净值缺失 / ≤0 返回 ``None``。"""
    if len(points) < min_points:
        return None
    start_idx = next((i for i, (d, _) in enumerate(points) if d >= start_date), None)
    if start_idx is None:
        return None
    nav_start = points[start_idx][1]
    nav_end = points[-1][1]
    if nav_start is None or nav_end is None or nav_start <= 0:
        return None
    return round((nav_end / nav_start - 1) * 100, 2)


def build_interval_rows(
    points: Sequence[Tuple[date, float]],
    periods: Sequence[Tuple[str, str, Optional[int]]],
    min_points: int = 2,
) -> List[Dict[str, Any]]:
    """按 ``periods`` 生成区间收益切面；窗口锚定 ``points[-1][0]``。"""
    if not points:
        return []
    anchor = points[-1][0]
    rows: List[Dict[str, Any]] = []
    for key, label, days in periods:
        if key == 'ytd':
            start = date(anchor.year, 1, 1)
        elif key == 'since':
            start = points[0][0]
        else:
            start = anchor - timedelta(days=days)
        rows.append({'key': key, 'label': label, 'value': interval_return(points, start, min_points)})
    return rows
