# -*- coding: utf-8 -*-
"""消息归档保留期：提醒类超过 `RETENTION_DAYS` 天自动物理删除。

WHY 有此模块
------------
过期（ttl）只让消息「不计未读、只进归档」，不删库。归档查账入口保留最近
90 天足够覆盖「近几个月」的回看需求，再早的原始行没有保留价值，长期累积
只会让 `notifications` 膨胀。待办不自动删除：它的终态是处理完，不是过期。

调用点：复用既有 `watchlist_alert` 日跑 job 的逐家庭循环（每天覆盖全部家庭），
不新增调度项；按家庭选超期行后只删已读 / 过期提醒，待办与未读未过期提醒保留。
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy.orm import Session

from app.core import message_specs
from app.domains.notification.models import Notification
from app.services.notification import notification_presenter

#: 已读 / 过期提醒的归档保留天数（消息中心 / 提醒规则页共用口径）。
RETENTION_DAYS = 90


def purge_old(db: Session, family_id: int, *, now: Optional[datetime] = None) -> int:
    """删除本家庭超过保留期的归档提醒（todo 与未读未过期提醒一律保留），返回删除行数。"""
    stamp = now or datetime.now()
    cutoff = stamp - timedelta(days=RETENTION_DAYS)
    todos = message_specs.todo_source_types()
    query = db.query(Notification).filter(
        Notification.family_id == family_id,
        Notification.created_at < cutoff,
    )
    if todos:
        query = query.filter(Notification.source_type.notin_(todos))
    doomed = [row for row in query.all() if row.is_read or notification_presenter.is_expired(row, stamp)]
    for row in doomed:
        db.delete(row)
    db.flush()
    return len(doomed)
