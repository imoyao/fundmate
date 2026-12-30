# -*- coding: utf-8 -*-
"""站内通知 API。

端点（一律尾斜杠，见 `docs/spec/conventions.md` §2.2）：

- ``GET   /api/notifications/``              通知列表（含未读数、自选提醒未读组数与首页横栏候选）
- ``GET   /api/notifications/unread-count/``  仅未读条数 + 自选提醒未读组数（前端红点 / 页签徽章用，更轻）
- ``PATCH  /api/notifications/<id>/read/``     标记单条已读
- ``POST   /api/notifications/read-all/``      全部标记已读
- ``DELETE /api/notifications/<id>/``          删除消息（含折叠组；待办不可删）
- ``POST   /api/notifications/<id>/stop-rule/`` 关闭这条消息来源的提醒规则（显式动作）
- ``POST   /api/notifications/clear-archive/`` 清空归档（已读/过期提醒，待办不动）

视图只做参数校验与编排，读写口径全在 `services/notification/notification_service.py` /
`notification_actions.py`，只读统计复用 `services/notification/notification_presenter.py`、
`notification_feed.py` 与 `notification_source_counts.py`，自选提醒上下文由
`services/notification/notification_context.py` 派生。

**本域不生产消息**：消息由各业务域（策略提醒 / 自选异动）调用
`notification_service.emit_many` 写入，本域只负责存取。这样通知表不会
反过来依赖业务，业务新增一种提醒也不必改这里。
"""

from apiflask import APIBlueprint
from flask import abort, jsonify, request

from app.core.auth import get_family_id
from app.core.database import get_db
from app.domains.notification.schemas import NotificationListOut
from app.services.notification import (
    notification_actions,
    notification_context,
    notification_feed,
    notification_presenter,
    notification_service,
    notification_source_counts,
)

notification_bp = APIBlueprint('notification', __name__, url_prefix='/api/notifications')


def _as_bool(value: str | None) -> bool:
    """查询参数转布尔：'1'/'true'/'yes' 为真，其余为假。"""
    return str(value or '').strip().lower() in {'1', 'true', 'yes', 'on'}


@notification_bp.get('/')
def list_notifications():
    """通知列表。

    query:
        unread_only: 只看未读（默认否）。
        limit:       单页条数（1~500，默认 50）。

    响应同时给出 `unread_count` 与 `banner`，省去前端为红点和首页横栏再发两次请求。

    `items` 与 `counts` 来自 `notification_feed.feed_page` 的同一次扫描 + 折叠
    （`notification_presenter.collapse`），窗口一致，红点/分段数字/列表条数同源。
    """
    unread_only = _as_bool(request.args.get('unread_only'))
    limit = request.args.get('limit', type=int) or notification_service.DEFAULT_LIMIT
    with get_db() as db:
        family_id = get_family_id()
        items, counts = notification_feed.feed_page(db, family_id, unread_only=unread_only, limit=limit)
        items = notification_context.enrich_items(db, family_id, items)
        payload = NotificationListOut(
            items=items,
            total=notification_service.total_count(db, family_id),
            unread_count=notification_presenter.unread_count(db, family_id),
            watchlist_alert_unread_count=notification_source_counts.watchlist_alert_unread_count(db, family_id),
            counts=counts,
            banner=notification_presenter.banner_notification(db, family_id),
        )
        return jsonify({'data': payload.model_dump(), 'message': 'ok'})


@notification_bp.get('/unread-count/')
def get_unread_count():
    """未读**组数**（已扣过期、已按业务键合并）+ 自选提醒未读组数（只读，页签徽章用）。"""
    with get_db() as db:
        family_id = get_family_id()
        return jsonify(
            {
                'data': {
                    'unread_count': notification_presenter.unread_count(db, family_id),
                    'watchlist_alert_unread_count': notification_source_counts.watchlist_alert_unread_count(
                        db, family_id
                    ),
                },
                'message': 'ok',
            }
        )


@notification_bp.patch('/<int:notification_id>/read/')
def mark_notification_read(notification_id: int):
    """标记单条已读。

    幂等：重复点已读仍返回 200。找不到（或不属于本家庭）返回 404——
    越权与不存在对调用方无差别，一律 404 避免泄漏「这条消息存在但不属于你」。
    """
    with get_db() as db:
        if not notification_service.mark_read(db, get_family_id(), notification_id):
            abort(404, description='通知不存在')
        return jsonify({'data': {'id': notification_id, 'is_read': True}, 'message': 'ok'})


@notification_bp.post('/read-all/')
def mark_all_read():
    """全部标记已读，返回本次被标记条数（可能为 0，非错误）。"""
    with get_db() as db:
        count = notification_service.mark_all_read(db, get_family_id())
        return jsonify({'data': {'marked': count}, 'message': 'ok'})


@notification_bp.delete('/<int:notification_id>/')
def delete_notification(notification_id: int):
    """删除消息所代表的折叠组（同业务键 + 同已读态的原始行一并删除）。

    删消息不默认删规则；待办不可删除（422）。
    """
    with get_db() as db:
        try:
            deleted = notification_actions.delete_notification_group(db, get_family_id(), notification_id)
        except ValueError as exc:
            abort(422, description=str(exc))
        if deleted is None:
            abort(404, description='通知不存在')
        return jsonify({'data': {'id': notification_id, 'deleted': deleted}, 'message': 'ok'})


@notification_bp.post('/<int:notification_id>/stop-rule/')
def stop_notification_rule(notification_id: int):
    """关闭产出这条自选提醒消息的规则（显式动作，不随删消息默认发生）。"""
    with get_db() as db:
        try:
            result = notification_actions.stop_watchlist_rule(db, get_family_id(), notification_id)
        except ValueError as exc:
            abort(422, description=str(exc))
        if result is None:
            abort(404, description='通知不存在')
        return jsonify({'data': result, 'message': 'ok'})


@notification_bp.post('/clear-archive/')
def clear_archive():
    """清空归档：删除已读或过期的提醒；待办与未读提醒不动。"""
    with get_db() as db:
        cleared = notification_actions.clear_archive(db, get_family_id())
        return jsonify({'data': {'cleared': cleared}, 'message': 'ok'})
