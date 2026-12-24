# -*- coding: utf-8 -*-
"""提醒规则 API（独立蓝图，避免把 `watchlist/views.py` 撑厚）。

端点（一律尾斜杠，见 `docs/spec/conventions.md` §2.2）：

业务键资源（#3854 起的主入口，规则不再要求存在自选行）：

- ``GET    /api/alerts/``                  本家庭规则列表（只读，可选 `?alert_type=` / `?symbol=`）
- ``POST   /api/alerts/``                  按业务键新建 / 覆盖规则
- ``PATCH  /api/alerts/<id>/``             改阈值 / 启停
- ``DELETE /api/alerts/<id>/``             删除规则
- ``GET    /api/alerts/overview/``         提醒中心全貌（只读，不扫描）：自选 ∪ 持仓 + 规则 + 报价
- ``POST   /api/alerts/preset-apply/``      批量套用预设模板（只补空缺不覆盖；一次事务）
- ``POST   /api/alerts/batch/``             批量操作：单条启停 / 卡片级全部停用·启用·删除 / 抽屉保存（一次事务）

事件提醒（#3982：基金经理变更。**无阈值无窗口**，故与上面分表分端点，理由见
`services/alerts/events.py` 的模块 docstring）：

- ``GET    /api/alerts/events/``            家庭事件默认开关（只读；`types` 是支持的事件类型全集）
- ``PUT    /api/alerts/events/``            更新家庭事件默认开关（按 event_type upsert）
- ``GET    /api/alerts/events/target/``     单标的的事件订阅口径（速览抽屉用；`is_active` 是**生效值**）
- ``POST   /api/alerts/events/target/``     写单标的的事件订阅（存在则改启停）

旧的 item 级入口（**兼容一版**；内部折算成业务键后走同一套服务）：

- ``GET   /api/watchlist/alerts/``                    全部规则 + 家庭默认（读时顺带扫描投递）
- ``GET   /api/watchlist/alerts/overview/``           提醒中心全貌（只读，不扫描）
- ``GET   /api/watchlist/alerts/history/``            最近触发记录（只读，取 notifications 表）
- ``GET   /api/watchlist/alerts/settings/``           家庭默认口径
- ``PUT   /api/watchlist/alerts/settings/``           更新家庭默认口径（阈值/开关/窗口）
- ``GET   /api/watchlist/items/<id>/alerts/``         单标的规则 + 生效口径 + 最新价（抽屉用）
- ``POST  /api/watchlist/items/<id>/alerts/``         新建/覆盖单标的规则
- ``PATCH /api/watchlist/alerts/<id>/``               改阈值 / 启停
- ``DELETE /api/watchlist/alerts/<id>/``              删除规则

视图只做入参校验与编排：规则口径、行情取数、通知投递全在
`services/alerts/{rules,quotes,settings,targets,scan,service}.py`。

**为什么 GET 列表里顺带扫描**：站内通知是懒生成设计（见
`notification_service` 模块 docstring），用户打开自选页即最新，等价于定时任务
而省掉调度器；与 `strategy_engine.allocation_reminders.refresh_reminders` 同一取舍。
新的 `GET /api/alerts/` **只读**（提醒中心与日跑 job 都不该在加载时写库）。
"""

from apiflask import APIBlueprint
from flask import abort, jsonify, request

from app.core.auth import get_family_id
from app.core.database import get_db
from app.core.exceptions import SBException
from app.core.notification_categories import NotificationSourceType
from app.core.validation import parse_body
from app.domains.notification.models import Notification
from app.domains.watchlist.alert_schemas import (
    AlertBatchRequest,
    AlertEventSettingsUpdate,
    AlertEventTargetUpdate,
    AlertSettingsUpdate,
    FamilyAlertCreate,
    PresetApplyRequest,
    WatchlistAlertCreate,
    WatchlistAlertUpdate,
)
from app.services.alerts import events as event_cfg
from app.services.alerts import overview as alert_overview
from app.services.alerts import quota as alert_quota
from app.services.alerts import rules
from app.services.alerts import service as alert_service

watchlist_alert_bp = APIBlueprint('watchlist_alerts', __name__, url_prefix='/api/watchlist')
#: 业务键资源（#3854）：规则归属不再依赖自选条目，故不再挂在 `/api/watchlist` 下。
family_alert_bp = APIBlueprint('family_alerts', __name__, url_prefix='/api/alerts')


def _defaults_payload() -> dict:
    """把代码默认值下发给前端做占位（用户没设过时输入框显示的就是它）。"""
    return {
        alert_type: {
            'threshold_value': cfg['threshold_value'],
            'window_days': cfg['window_days'],
            'level': cfg['level'],
        }
        for alert_type, cfg in rules.DEFAULT_SETTINGS.items()
    }


def _list_payload() -> dict:
    """业务键列表的公共响应体（规则 + 配额 + 家庭默认）。"""
    with get_db() as db:
        family_id = get_family_id()
        items = alert_service.list_alerts(
            db,
            family_id,
            alert_type=request.args.get('alert_type'),
            symbol=request.args.get('symbol'),
        )
        quota = alert_quota.quota_payload(db, family_id)
        settings = alert_service.get_settings(db, family_id)
    return {
        'items': items,
        'quota': quota,
        'settings': list(settings.values()),
        'defaults': _defaults_payload(),
    }


# ── 业务键资源 ──


@family_alert_bp.get('/')
def list_family_alerts():
    """本家庭的提醒规则（只读，**不扫描**）：扫描由日跑 job 与旧列表端点承担。"""
    return jsonify({'data': _list_payload(), 'message': 'ok'})


@family_alert_bp.post('/')
def create_family_alert():
    """按业务键新建 / 覆盖规则（同家庭同标的同类型只留一行）。"""
    body = parse_body(FamilyAlertCreate)
    with get_db() as db:
        try:
            data = alert_service.upsert_alert(
                db,
                get_family_id(),
                symbol=body.symbol,
                alert_type=body.alert_type,
                threshold_value=body.threshold_value,
                market=body.market,
                venue=body.venue,
                asset_type=body.asset_type,
                is_active=body.is_active,
                step_pct=body.step_pct,
            )
        except ValueError as exc:
            abort(422, str(exc))
        db.flush()
    return jsonify({'data': data, 'message': 'ok'})


@family_alert_bp.patch('/<int:alert_id>/')
def patch_family_alert(alert_id: int):
    """改阈值 / 启停。找不到或不属于本家庭一律 404。"""
    body = parse_body(WatchlistAlertUpdate)
    with get_db() as db:
        try:
            data = alert_service.update_alert(
                db,
                get_family_id(),
                alert_id,
                threshold_value=body.threshold_value,
                is_active=body.is_active,
                step_pct=body.step_pct,
            )
        except ValueError as exc:
            abort(422, str(exc))
        if data is None:
            abort(404, '提醒规则不存在')
        db.flush()
    return jsonify({'data': data, 'message': 'ok'})


@family_alert_bp.delete('/<int:alert_id>/')
def remove_family_alert(alert_id: int):
    with get_db() as db:
        if not alert_service.delete_alert(db, get_family_id(), alert_id):
            abort(404, '提醒规则不存在')
        db.flush()
    return jsonify({'data': {'id': alert_id, 'deleted': True}, 'message': 'ok'})


@family_alert_bp.post('/preset-apply/')
def apply_preset():
    """套用预设模板（批量，只补空缺不覆盖；一次请求 + 一个事务）。

    前端此前是 `for 标的 × for 规则 await upsertAlert`（选 50 只 = 150 次串行往返，
    弹窗只能一直转圈）。配额一次性校验：超限**整批回滚**（半批写入补不回来）。
    """
    body = parse_body(PresetApplyRequest)
    with get_db() as db:
        try:
            data = alert_service.apply_preset_batch(
                db,
                get_family_id(),
                targets=[target.model_dump() for target in body.targets],
                preset_rules=[rule.model_dump() for rule in body.rules],
            )
        except SBException:
            db.rollback()
            raise
        db.flush()
    return jsonify({'data': data, 'message': 'ok'})


@family_alert_bp.post('/batch/')
def apply_family_alert_batch():
    """批量操作（一次请求 + 一个事务）：单条启停 / 卡片级全部停用·启用·删除 / 抽屉保存。

    与逐条端点同一套服务语义（逐条复用 upsert / update / delete），差别两点：
    - 陈旧 UI 的 id（行不存在或不属本家庭）计入 `skipped`，不 404、不整批失败；
    - 任一条校验失败（422）或配额超限（429 / 3006）⇒ `db.rollback()` **整批回滚**，
      不留半批写入（半批一旦提交，重试会把已写行变成覆盖，补不回来）。
    路由 `/batch/` 与 `/<int:alert_id>/` 不冲突：后者是 int 转换器，只匹配数字。
    """
    body = parse_body(AlertBatchRequest)
    with get_db() as db:
        try:
            data = alert_service.apply_ops_batch(
                db,
                get_family_id(),
                [op.model_dump() for op in body.operations],
            )
        except SBException:
            db.rollback()
            raise
        except ValueError as exc:
            db.rollback()
            abort(422, str(exc))
        db.flush()
    return jsonify({'data': data, 'message': 'ok'})


@family_alert_bp.get('/overview/')
def family_alerts_overview():
    """提醒中心全貌：自选 ∪ 持仓 + 各自规则 / 生效口径 / 最新报价。

    **只读、不扫描**：扫描已交给 `watchlist_alert` 日跑 job，页面加载不写库。
    """
    with get_db() as db:
        data = alert_overview.list_overview(db, get_family_id())
    return jsonify({'data': data, 'message': 'ok'})


@family_alert_bp.get('/target/')
def family_alert_target():
    """**单个标的**的提醒详情（产品详情页用，源 #3934）。

    与 `/overview/` 的差别：按业务键取**一个**标的，且**不要求它在自选或持仓里**
    ——详情页上的标的可能两者都不是，用户仍可给它设规则（#3854 起的业务键归属）。
    不返回 `quota / settings / defaults`：页面只要这一个标的，额度与家庭默认在提醒中心看。

    单独开一条路由而不是给 `/overview/` 加 `?symbol=`：同一路径两种响应形状
    会让「契约」与「自动端点清单」都失去意义（一条路由只该有一个形状）。
    """
    symbol = (request.args.get('symbol') or '').strip()
    if not symbol:
        abort(400, '缺少标的代码')
    with get_db() as db:
        data = alert_overview.single_target_overview(
            db,
            get_family_id(),
            symbol=symbol,
            market=request.args.get('market'),
            venue=request.args.get('venue'),
            asset_type=request.args.get('asset_type'),
        )
    return jsonify({'data': data, 'message': 'ok'})


# ── 旧端点（兼容一版） ──


@watchlist_alert_bp.get('/alerts/overview/')
def alerts_overview():
    """提醒中心全貌（源 CNB #1684）：全部自选 + 各自规则 / 生效口径 / 最新报价。

    **只读、不扫描**：扫描已交给 `watchlist_alert` 日跑 job，页面加载不写库。
    """
    with get_db() as db:
        data = alert_overview.list_overview(db, get_family_id())
    return jsonify({'data': data, 'message': 'ok'})


@watchlist_alert_bp.get('/alerts/history/')
def alerts_history():
    """最近触发记录（只读）：取本家庭 `watchlist_alert` 来源的站内通知，倒序返回。"""
    raw_limit = request.args.get('limit', default=20, type=int) or 20
    limit = max(1, min(int(raw_limit), 100))
    with get_db() as db:
        rows = (
            db.query(Notification)
            .filter(
                Notification.family_id == get_family_id(),
                Notification.source_type == NotificationSourceType.WATCHLIST_ALERT.value,
            )
            .order_by(Notification.created_at.desc(), Notification.id.desc())
            .limit(limit)
            .all()
        )
    items = [
        {
            'id': row.id,
            'title': row.title,
            'body': row.body,
            'level': row.level,
            'source_key': row.source_key,
            'created_at': row.created_at.isoformat() if row.created_at else None,
            'is_read': bool(row.is_read),
        }
        for row in rows
    ]
    return jsonify({'data': {'items': items, 'limit': limit}, 'message': 'ok'})


@watchlist_alert_bp.get('/alerts/settings/')
def get_alert_settings():
    """家庭默认口径（缺行由代码默认值补齐，`is_customized` 区分是否用户设过）。"""
    with get_db() as db:
        settings = alert_service.get_settings(db, get_family_id())
    return jsonify({'data': {'items': list(settings.values()), 'defaults': _defaults_payload()}, 'message': 'ok'})


@watchlist_alert_bp.put('/alerts/settings/')
def put_alert_settings():
    """更新家庭默认口径：只影响「没单独设过规则的标的」。"""
    body = parse_body(AlertSettingsUpdate)
    payload = [item.model_dump() for item in body.items]
    with get_db() as db:
        try:
            settings = alert_service.update_settings(db, get_family_id(), payload)
        except ValueError as exc:
            abort(422, str(exc))
        db.flush()
    return jsonify({'data': {'items': list(settings.values()), 'defaults': _defaults_payload()}, 'message': 'ok'})


@watchlist_alert_bp.get('/alerts/')
def list_alerts():
    """全部提醒规则（可选 `?item_id=` 过滤），并顺带跑一次幂等扫描。"""
    item_id = request.args.get('item_id', type=int)
    with get_db() as db:
        family_id = get_family_id()
        stats = alert_service.refresh_alerts(db, family_id)
        items = alert_service.list_alerts(db, family_id, item_id=item_id)
        settings = alert_service.get_settings(db, family_id)
    return jsonify(
        {
            'data': {
                'items': items,
                'settings': list(settings.values()),
                'defaults': _defaults_payload(),
                'refresh': stats,
            },
            'message': 'ok',
        }
    )


@watchlist_alert_bp.get('/items/<int:item_id>/alerts/')
def get_item_alerts(item_id: int):
    """单标的详情：规则、生效口径（含来源）、最新报价。"""
    with get_db() as db:
        data = alert_service.get_item_alerts(db, get_family_id(), item_id)
        if data is None:
            abort(404, '自选记录不存在')
    data['defaults'] = _defaults_payload()
    return jsonify({'data': data, 'message': 'ok'})


@watchlist_alert_bp.post('/items/<int:item_id>/alerts/')
def create_item_alert(item_id: int):
    """新建或覆盖某标的某类型的规则（同类型只留一行）。"""
    body = parse_body(WatchlistAlertCreate)
    with get_db() as db:
        try:
            data = alert_service.upsert_item_alert(
                db,
                get_family_id(),
                item_id,
                alert_type=body.alert_type,
                threshold_value=body.threshold_value,
                is_active=body.is_active,
                step_pct=body.step_pct,
            )
        except LookupError:
            abort(404, '自选记录不存在')
        except ValueError as exc:
            abort(422, str(exc))
        db.flush()
    return jsonify({'data': data, 'message': 'ok'})


@watchlist_alert_bp.patch('/alerts/<int:alert_id>/')
def patch_alert(alert_id: int):
    """改阈值 / 启停。找不到或不属于本家庭一律 404。"""
    body = parse_body(WatchlistAlertUpdate)
    with get_db() as db:
        try:
            data = alert_service.update_alert(
                db,
                get_family_id(),
                alert_id,
                threshold_value=body.threshold_value,
                is_active=body.is_active,
                step_pct=body.step_pct,
            )
        except ValueError as exc:
            abort(422, str(exc))
        if data is None:
            abort(404, '提醒规则不存在')
        db.flush()
    return jsonify({'data': data, 'message': 'ok'})


@watchlist_alert_bp.delete('/alerts/<int:alert_id>/')
def remove_alert(alert_id: int):
    with get_db() as db:
        if not alert_service.delete_alert(db, get_family_id(), alert_id):
            abort(404, '提醒规则不存在')
        db.flush()
    return jsonify({'data': {'id': alert_id, 'deleted': True}, 'message': 'ok'})


# ── 事件提醒（#3982）──
#
# 三条端点都在业务键蓝图下（`/api/alerts/events/...`）：事件订阅与行情类规则同一套
# 业务键，只是不共享表（理由见 `services/alerts/events.py`）。`events` 段不是 int，
# 故与 `/<int:alert_id>/` 不冲突。


@family_alert_bp.get('/events/')
def get_alert_events():
    """家庭事件默认开关（只读）。`types` 是支持的事件类型全集，前端不必自己硬编码。"""
    with get_db() as db:
        settings = event_cfg.get_event_settings(db, get_family_id())
    return jsonify(
        {
            'data': {
                'items': list(settings.values()),
                'types': list(event_cfg.EVENT_TYPES),
            },
            'message': 'ok',
        }
    )


@family_alert_bp.put('/events/')
def update_alert_events():
    """更新家庭事件默认开关（按 event_type upsert）。"""
    body = parse_body(AlertEventSettingsUpdate)
    with get_db() as db:
        try:
            settings = event_cfg.update_event_settings(db, get_family_id(), [item.model_dump() for item in body.items])
        except ValueError as exc:
            abort(422, str(exc))
        db.flush()
    return jsonify({'data': {'items': list(settings.values())}, 'message': 'ok'})


@family_alert_bp.get('/events/target/')
def get_alert_event_target():
    """单标的的事件订阅口径（速览抽屉用）：`is_active` 是**生效值**，`is_override` 说明来源。"""
    symbol = (request.args.get('symbol') or '').strip()
    if not symbol:
        abort(422, '缺少 symbol')
    event_type = request.args.get('event_type') or event_cfg.EVENT_MANAGER_CHANGE
    with get_db() as db:
        family_id = get_family_id()
        settings = event_cfg.get_event_settings(db, family_id)
        subscriptions = event_cfg.load_subscriptions(db, family_id)
        try:
            data = event_cfg.target_payload(
                settings,
                subscriptions,
                (
                    symbol,
                    request.args.get('market') or '',
                    request.args.get('venue') or '',
                    request.args.get('asset_type') or '',
                ),
                event_cfg.normalize_event_type(event_type),
            )
        except ValueError as exc:
            abort(422, str(exc))
    return jsonify({'data': data, 'message': 'ok'})


@family_alert_bp.post('/events/target/')
def save_alert_event_target():
    """写单标的的事件订阅（存在则改启停）。"""
    body = parse_body(AlertEventTargetUpdate)
    with get_db() as db:
        family_id = get_family_id()
        try:
            event_cfg.upsert_subscription(
                db,
                family_id,
                (body.symbol, body.market, body.venue, body.asset_type or ''),
                event_cfg.normalize_event_type(body.event_type),
                is_active=body.is_active,
            )
            data = event_cfg.target_payload(
                event_cfg.get_event_settings(db, family_id),
                event_cfg.load_subscriptions(db, family_id),
                (body.symbol, body.market, body.venue, body.asset_type or ''),
                event_cfg.normalize_event_type(body.event_type),
            )
        except ValueError as exc:
            abort(422, str(exc))
        db.flush()
    return jsonify({'data': data, 'message': 'ok'})
