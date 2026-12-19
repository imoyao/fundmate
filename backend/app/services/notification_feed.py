# -*- coding: utf-8 -*-
"""消息列表快照：列表、分段计数共用同一个扫描 + 折叠窗口。

WHY 单列一个小模块
------------------
`notification_presenter.py` 的体量已被 `scripts/guard_service_size.py` 冻结，而
「计数扫最新 500 行、列表却把最新 200 **原始行**先截断再折叠」会让两边看到不同的
集合：200 条原始消息可能只折出 2 组（同一标的反复触发 / 过期），更早的归档分组
全被挡在窗口外，于是标签写「归档 75」而列表只显示 2 条。

本模块让计数与列表来自**同一个**折叠结果，并保证上限一致：
扫描 `SCAN_LIMIT` 行 → 折叠 → 计数；列表最多返回同样多的分组（≤ 扫描行数）。
"""

from __future__ import annotations

from typing import Any, Optional

from sqlalchemy.orm import Session

from app.core.message_specs import KIND_TODO
from app.domains.notification.models import Notification
from app.services import notification_presenter as presenter

#: 扫描上限：与未读口径同一窗口（家庭级数据量在几十条量级，这里是防脏数据拖垮请求的兜底）。
SCAN_LIMIT = 500
DEFAULT_LIMIT = 50
MAX_LIMIT = SCAN_LIMIT


def _clamp_limit(limit: Optional[int]) -> int:
    return max(1, min(int(limit or DEFAULT_LIMIT), MAX_LIMIT))


def _scan(db: Session, family_id: int, *, unread_only: bool = False) -> list[Notification]:
    query = db.query(Notification).filter(Notification.family_id == family_id)
    if unread_only:
        query = query.filter(Notification.is_read.is_(False))
    return (
        query.order_by(Notification.created_at.desc(), Notification.id.desc())
        .limit(SCAN_LIMIT)
        .all()
    )


def segment_counts(items: list[dict[str, Any]]) -> dict[str, int]:
    """已折叠条目 → 待办 / 提醒 / 归档三段计数（唯一口径）。"""
    counts = {'todo': 0, 'fyi': 0, 'archive': 0}
    for item in items:
        if item['kind'] == KIND_TODO:
            counts['todo'] += 1
        elif item['is_read'] or item['expired']:
            counts['archive'] += 1
        else:
            counts['fyi'] += 1
    return counts


def feed_page(
    db: Session,
    family_id: int,
    *,
    unread_only: bool = False,
    limit: Optional[int] = None,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """返回 `(items, counts)`：计数永远来自全量折叠结果，条目再按参数裁切。

    `unread_only` 仍走「只扫未读行」的窗口（轮询语义不变），但 `counts` 始终是
    全量快照的三段数字，不会因只看未读而缺掉归档段。
    """
    all_items = presenter.collapse(_scan(db, family_id))
    counts = segment_counts(all_items)
    if unread_only:
        rows = presenter.collapse(_scan(db, family_id, unread_only=True))
        return rows[: _clamp_limit(limit)], counts
    return all_items[: _clamp_limit(limit)], counts
