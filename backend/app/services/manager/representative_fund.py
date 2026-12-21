# -*- coding: utf-8 -*-
"""「经理 → 代表性基金」的唯一选择逻辑（#3718 / #1864，一次实现三处复用）。

## 为什么单独成模块

探市「黑马候选」、经理详情页、经理代表作重仓三处都要展示代表作。
各写一份「挑哪只」必然漂移——实测过两套并存：一处按年化最高、一处按任期最长，
同一经理能算出两只不同的代表作。故选择规则只在 :func:`select_representative`
里定义，消费方只传候选行、不重写排序。

## 口径（owner 2026-12-21 拍板，改之前先读这段）

- **人工手标优先**：``is_classic=True``（``fund_managers.is_classic``）且没卸任的，
  直接当选——它是人给的答案，排序规则不该盖过它。真实库里该标记几乎全 0（实测），
  所以它只是「以后能人工纠偏」的通道，不做主判据；
- 其余候选必须是**在任**段（``is_current=True``，即源端 ``END_DATE IS NULL``）：
  已经卸任的基金再风光也不是「现在的代表作」；
- 任期需满 :data:`MIN_REPRESENTATIVE_DAYS` 天：不足一年的年化被短期波动放大，
  「代表作」会变成最近一阵最猛的那只；
- **权益类优先**（`is_equity` 为 False 的排到后面一档）：经理同时管股票型与债券型时，
  代表作给权益那只。全是债基（债基经理）才退到非权益档——仍然只给一格，不另列；
- 主排序 = **任期年化回报**降序（累计回报受任职时长影响、不可比）；
  同值按任期更长者优先、再按基金码升序兜底（同一批输入永远同一只，可复现）；
- **共管偏好有阈值**：年化差 ≤ :data:`CO_MANAGED_GAP`（3 个百分点）时独立管理的优先；
  超过阈值仍按年化。不做加权打分——「差不多」必须是一个可执行的数字，
  否则迟早被下一个人改乱；
- 年化算不出来（`annualized_return` 为 ``None``）的候选**不淘汰**，排在有年化的之后：
  数据缺口是常态，淘汰掉会把「有任期但净值未覆盖」的经理整格抹空；
- 没有满足条件的在任段就返回 ``None``，不硬凑一只：诚实降级。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

#: 代表作所需最短任期（天）。一年以上的年化才有参考价值。
MIN_REPRESENTATIVE_DAYS = 365

#: 共管偏好阈值（小数）。年化差 ≤ 3 个百分点时独立管理的优先，超过则仍按年化。
CO_MANAGED_GAP = 0.03

#: 口径原文（随值下发；前端只放进问号悬停提示，不铺在页面上）
BASIS = '在任满 1 年 · 权益类优先 · 按任期年化挑选；年化差 ≤3 个百分点时独立管理优先'


def _number(value: Any) -> Optional[float]:
    """bool / 非数 / NaN 一律 None（0 是合法年化，不当缺失）。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    v = float(value)
    return v if v == v and v not in (float('inf'), float('-inf')) else None


def _rank_key(row: Dict[str, Any]) -> tuple:
    """确定性排序：有年化的在前、年化高者优先、同值任期长者优先、再按基金码升序。"""
    ann = _number(row.get('annualized_return'))
    return (
        0 if ann is not None else 1,
        -(ann if ann is not None else 0.0),
        -(row.get('days_in_office') or 0),
        str(row.get('fund_code') or ''),
    )


def _classic_pick(rows: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """人工手标（``is_classic=True`` 且没判成卸任）优先——人给的答案不参与排序。"""
    for row in rows:
        if isinstance(row, dict) and row.get('is_classic') is True and row.get('is_current') is not False:
            return row
    return None


def _eligible_pool(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """合格在任段，并做**权益类优先**分档（非权益只作兜底档——债基经理也得有一格）。"""
    eligible = [
        row
        for row in rows
        if isinstance(row, dict)
        and row.get('is_current') is True
        and (row.get('days_in_office') or 0) >= MIN_REPRESENTATIVE_DAYS
    ]
    equity = [row for row in eligible if row.get('is_equity') is not False]
    return equity or eligible


def _co_managed_pool(tier: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """共管偏好：年化差 ≤ ``CO_MANAGED_GAP`` 的那批里，有独立管理的就优先它。"""
    numeric = [row for row in tier if _number(row.get('annualized_return')) is not None]
    if not numeric:
        return tier
    best_ann = max(_number(row['annualized_return']) or 0.0 for row in numeric)
    near = [row for row in numeric if best_ann - (_number(row['annualized_return']) or 0.0) <= CO_MANAGED_GAP]
    solo = [row for row in near if not row.get('is_co_managed')]
    return solo or near


def select_representative(rows: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """从规范化任期行里挑代表作——**唯一判据**。

    Args:
        rows: 每行需含 ``is_current`` / ``days_in_office`` / ``fund_code`` /
            ``fund_name`` / ``annualized_return``；可选 ``is_equity``（True/False/None，
            None = 类型未知，按权益档参与）、``is_co_managed``（当前时点共管）与
            ``is_classic``（人工手标）。

    Returns:
        选中那行（浅拷贝）并补齐 ``basis`` / ``picked_by``；无合格在任段返回 ``None``。
    """
    classic = _classic_pick(rows)
    if classic is not None:
        picked, picked_by = dict(classic), 'classic'
    else:
        tier = _eligible_pool(rows)
        if not tier:
            return None
        picked, picked_by = dict(min(_co_managed_pool(tier), key=_rank_key)), 'annualized'
    picked['basis'] = BASIS
    picked['picked_by'] = picked_by
    return picked


def pick_representative_fund(rows: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """黑马候选用：在 :func:`select_representative` 之上加「年化必须为正」门槛。

    黑马榜的代表作要拿得出手——负收益的在管基金不能当门面（榜的门槛口径，
    与经理详情页不同：详情页如实展示，不因负收益就整格空白）。
    """
    positive = [row for row in rows if (_number(row.get('annualized_return')) or 0.0) > 0]
    best = select_representative(positive)
    if best is None:
        return None
    return {
        'fund_code': str(best.get('fund_code') or ''),
        'fund_name': str(best.get('fund_name') or ''),
        'annualized_return': float(_number(best['annualized_return']) or 0.0),
        'days_in_office': int(best.get('days_in_office') or 0),
    }


__all__ = [
    'BASIS',
    'CO_MANAGED_GAP',
    'MIN_REPRESENTATIVE_DAYS',
    'pick_representative_fund',
    'select_representative',
]
