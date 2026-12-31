# -*- coding: utf-8 -*-
"""自选自定义分组的写侧业务规则：新建落末尾 / 同名校验 / 手动排序。

视图层只做参数解析、归属校验与响应信封（`decisions.md` 2026-09-19 视图层职责边界，#1606）。
"""

from __future__ import annotations

from typing import Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.domains.watchlist.models import WatchlistGroup


def next_group_sort_order(db: Session, family_id: int) -> int:
    """新分组落到末尾：当前自定义分组 sort_order 最大值 + 1。

    历史分组 sort_order 恒为 0；用户手动排序后写的是 0..n-1，
    新建分组若仍为 0 会插到最前面，故必须取 max+1。
    """
    max_order = (
        db.query(func.max(WatchlistGroup.sort_order))
        .filter(WatchlistGroup.family_id == family_id, WatchlistGroup.is_system.is_(False))
        .scalar()
    )
    return (max_order or 0) + 1


def ensure_group_name_available(db: Session, family_id: int, name: str, exclude_id: Optional[int] = None) -> None:
    """同名分组校验（家庭维度，可排除自身）；冲突抛 ValueError，由视图转 409 信封。"""
    query = db.query(WatchlistGroup).filter(WatchlistGroup.name == name, WatchlistGroup.family_id == family_id)
    if exclude_id is not None:
        query = query.filter(WatchlistGroup.id != exclude_id)
    if query.first():
        raise ValueError(f'分组「{name}」已存在')


def reorder_custom_groups(db: Session, family_id: int, ordered_ids: list[int]) -> None:
    """按完整有序 id 列表写 sort_order（0-based）。

    仅接受本家庭自定义分组：系统分组 / 他人分组 / 不存在的 id 静默忽略
    （与 ledgers reorder 同口径），未在下发列表里的分组保持原值。
    重复 id 以最后一次出现的位置为准。
    """
    groups = (
        db.query(WatchlistGroup)
        .filter(
            WatchlistGroup.family_id == family_id,
            WatchlistGroup.is_system.is_(False),
            WatchlistGroup.id.in_(ordered_ids),
        )
        .all()
    )
    owned = {g.id: g for g in groups}
    for idx, gid in enumerate(ordered_ids):
        matched = owned.get(gid)
        if matched is not None:
            matched.sort_order = idx
    db.flush()
