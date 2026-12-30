# -*- coding: utf-8 -*-
"""按来源统计未读触发数（只读，与站内消息未读口径同源）。

WHY 单列一个小模块
------------------
`notification_presenter.py` 的体量已被 `scripts/guard_service_size.py` 冻结（只减不增），
而提醒规则页签需要一个「自选提醒未读触发组数」的只读数字。直接复用 presenter 的
`unread_items`（已做过期过滤 + 同折叠键合并），这里只按 `source_type` 过滤后计数——
不另写一套 SQL 计数，避免红点、页签徽章与列表三处口径漂移。

口径约束
--------
- 只读：不扫描、不写库；
- 家庭隔离：`family_id` 由调用方从登录态取；
- 只数未读组（与 `notification_presenter.unread_count` 同一集合的子集）。
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.core.notification_categories import NotificationSourceType
from app.services.notification import notification_presenter

#: 与 presenter 内部扫描上限对齐：家庭级未读在几十条量级，这里是防御性兜底。
_SCAN_LIMIT = 500

_WATCHLIST_ALERT_SOURCE = NotificationSourceType.WATCHLIST_ALERT.value


def watchlist_alert_unread_count(db: Session, family_id: int) -> int:
    """未读的自选提醒组数（折叠 + 过期口径与消息未读完全一致）。"""
    items = notification_presenter.unread_items(db, family_id, _SCAN_LIMIT)
    return sum(1 for item in items if item.get('source_type') == _WATCHLIST_ALERT_SOURCE)
