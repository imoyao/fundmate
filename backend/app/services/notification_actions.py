# -*- coding: utf-8 -*-
"""消息的写动作：删除折叠组、停止关联提醒规则、清空归档。

三条口径：
1. **删消息不默认删规则**：`delete_notification_group` 只删通知行；
   关闭规则是独立端点 `stop_watchlist_rule`，必须由用户在确认条里显式勾选；
2. **删的是用户看到的那一条（折叠组）**：同一 `collapse_key + is_read` 的原始行
   一并删掉，否则刷新后同标的旧记录会顶上来，用户以为「删了又出来」；
3. **待办不可删**：待办的终态是「处理完」不是「删掉」，API 同样拒绝（422）。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.core import message_specs
from app.core.message_specs import KIND_TODO
from app.domains.notification.models import Notification
from app.domains.watchlist.models import WatchlistAlert
from app.services import notification_context, notification_presenter
from app.services.alerts import rules as alert_rules
from app.services.alerts import service as alert_service


def _owned_notification(db: Session, family_id: int, notification_id: int) -> Optional[Notification]:
    return (
        db.query(Notification).filter(Notification.id == notification_id, Notification.family_id == family_id).first()
    )


def delete_notification_group(db: Session, family_id: int, notification_id: int) -> Optional[int]:
    """删除消息所代表的折叠组；不存在返回 None，待办抛 ValueError。"""
    row = _owned_notification(db, family_id, notification_id)
    if row is None:
        return None
    spec = message_specs.get_spec(row.source_type)
    if spec is not None and spec.kind == KIND_TODO:
        raise ValueError('待办消息不可删除')
    business = message_specs.collapse_key(row.source_type, row.source_key)
    candidates = (
        db.query(Notification)
        .filter(
            Notification.family_id == family_id,
            Notification.source_type == row.source_type,
            Notification.is_read == row.is_read,
        )
        .all()
    )
    doomed = [r for r in candidates if message_specs.collapse_key(r.source_type, r.source_key) == business]
    for item in doomed:
        db.delete(item)
    db.flush()
    return len(doomed)


def stop_watchlist_rule(db: Session, family_id: int, notification_id: int) -> Optional[dict[str, Any]]:
    """关闭产出这条消息的提醒规则（显式动作）。

    - 单标的到价 / 持有收益率：删除该规则行（它们没有家庭默认兜底）；
    - 单标的涨跌回撤：把规则置为停用（删行会退回家庭默认，等于继续提醒）；
    - 家庭默认触发的涨跌回撤：给该标的写一条停用覆盖行，不动家庭默认。
      该覆盖行是「停止提醒」的系统动作，不经过新增配额校验（否则满额家庭
      反而关不掉提醒）。
    """
    row = _owned_notification(db, family_id, notification_id)
    if row is None:
        return None
    ctx = notification_context.context_for_notification(db, family_id, row) or {}
    rule = ctx.get('rule') or {}
    if not rule.get('can_stop'):
        raise ValueError('该提醒规则已关闭或不存在')
    alert_type = rule.get('alert_type')
    item_id = ctx.get('watchlist_item_id')
    if not alert_type or item_id is None:
        raise ValueError('该提醒规则已关闭或不存在')
    scope = rule.get('scope')
    if scope == 'family':
        cfg = alert_service.get_settings(db, family_id).get(alert_type) or {}
        existing = (
            db.query(WatchlistAlert)
            .filter(WatchlistAlert.item_id == item_id, WatchlistAlert.alert_type == alert_type)
            .first()
        )
        if existing is None:
            existing = WatchlistAlert(
                item_id=item_id,
                alert_type=alert_type,
                threshold_value=float(cfg.get('threshold_value') or 0),
                is_active=False,
                step_pct=None,
            )
            db.add(existing)
        else:
            existing.is_active = False
        db.flush()
        return {'stopped': True, 'scope': 'family', 'alert_type': alert_type, 'rule_id': existing.id}
    rule_id = rule.get('rule_id')
    if rule_id is None:
        raise ValueError('该提醒规则已关闭或不存在')
    if alert_type in alert_rules.MAGNITUDE_TYPES:
        updated = alert_service.update_alert(db, family_id, rule_id, is_active=False)
        if updated is None:
            raise ValueError('该提醒规则已关闭或不存在')
        return {
            'stopped': True,
            'scope': 'item',
            'alert_type': alert_type,
            'rule_id': rule_id,
            'deleted': False,
        }
    if not alert_service.delete_alert(db, family_id, rule_id):
        raise ValueError('该提醒规则已关闭或不存在')
    return {'stopped': True, 'scope': 'item', 'alert_type': alert_type, 'rule_id': rule_id, 'deleted': True}


def clear_archive(db: Session, family_id: int, *, now: Optional[datetime] = None) -> int:
    """清空归档：删除已读或过期的提醒；待办与未读提醒不动。"""
    todos = message_specs.todo_source_types()
    query = db.query(Notification).filter(Notification.family_id == family_id)
    if todos:
        query = query.filter(Notification.source_type.notin_(todos))
    rows = query.all()
    stamp = now or datetime.now()
    doomed = [row for row in rows if row.is_read or notification_presenter.is_expired(row, stamp)]
    for row in doomed:
        db.delete(row)
    db.flush()
    return len(doomed)
