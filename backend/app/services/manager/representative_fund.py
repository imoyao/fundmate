# -*- coding: utf-8 -*-
"""「经理 → 代表性基金」的唯一选择逻辑（#3718，一次实现两处复用）。

## 为什么单独成模块

探市「黑马候选」要展示每位经理的代表作，经理详情页往后也要用同一份口径。
两处各写一份「挑哪只」必然漂移（一处按任期最长、一处按收益最高，界面上就是
两个互相矛盾的「代表作」）。故选择规则只在本模块的 :func:`pick_representative_fund`
里定义，消费方只传任期行、不重写排序。

## 口径

- 候选必须是**在任**段（``is_current=True``，即源端 ``END_DATE IS NULL``）：
  已经卸任的基金再风光也不是「现在的代表作」；
- 任期需满 ``MIN_REPRESENTATIVE_DAYS`` 天：不足一年的年化被短期波动放大，
  「代表作」会变成最近一阵最猛的那只（与真实长期业绩口径不符）；
- 按**任期年化回报**降序取第一，同值按任期更长者优先、再按基金码升序兜底，
  保证同一批输入永远得到同一只基金（可复现）。
  这里用的是任期年化回报，不是累计回报——累计值受任职时长影响，不可比。
- 年化回报必须 **> 0**：黑马榜的代表作要拿得出手，负收益的在管基金不能当门面；
- 没有满足条件的在任段就返回 ``None``，不硬凑一只：诚实降级。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

#: 代表作所需最短任期（天）。一年以上的年化才有参考价值。
MIN_REPRESENTATIVE_DAYS = 365


def pick_representative_fund(rows: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """从规范化任期行里挑代表作，返回原行的浅拷贝 + ``representative_*`` 字段。

    Args:
        rows: :func:`app.services.fundfof_manager_tenure.parse_tenure_payload` 的输出。
            每行需含 ``is_current`` / ``days_in_office`` / ``annualized_return``。

    Returns:
        ``{'fund_code', 'fund_name', 'annualized_return', 'days_in_office'}``；
        没有任何合格在任段时返回 ``None``。
    """
    eligible = [
        row
        for row in rows
        if isinstance(row, dict)
        and row.get('is_current') is True
        and (row.get('days_in_office') or 0) >= MIN_REPRESENTATIVE_DAYS
        and isinstance(row.get('annualized_return'), (int, float))
        and not isinstance(row.get('annualized_return'), bool)
        and float(row['annualized_return']) > 0
    ]
    if not eligible:
        return None
    # min + 取负：年化高者优先、同值任期长者优先、再同值基金码升序（确定性兜底）。
    best = min(
        eligible,
        key=lambda r: (
            -float(r['annualized_return']),
            -(r.get('days_in_office') or 0),
            str(r.get('fund_code') or ''),
        ),
    )
    return {
        'fund_code': str(best.get('fund_code') or ''),
        'fund_name': str(best.get('fund_name') or ''),
        'annualized_return': float(best['annualized_return']),
        'days_in_office': int(best.get('days_in_office') or 0),
    }


__all__ = ['MIN_REPRESENTATIVE_DAYS', 'pick_representative_fund']
