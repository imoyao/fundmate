# -*- coding: utf-8 -*-
"""**事件提醒**（无阈值、无窗口）的配置口径与服务（#3982 第一步）。

## 为什么另起一套口径，而不是复用 `watchlist_alerts`

行情类提醒的形状是「阈值 + 窗口 + 方向」，所以规则表是
`(业务键, alert_type, threshold_value, window_days)`。事件类提醒（基金经理变更）
**没有阈值也没有窗口**——它的触发条件是「数据事实变了」，不是「数字越过某条线」。
硬塞进同一张表只有两种下场：

- `threshold_value` / `window_days` 填假值（0 / NULL 混语义）⇒ 后续做「提醒效果复盘」
  按类型聚合阈值时，事件行会污染统计，而且没人说得清 0 是什么意思；
- 把两列改成可空 ⇒ 存量表的 NOT NULL 在 SQLite 上要整表重建，风险与本卡无关。

故本模块管理**两张小表**，与 `settings.py` / `service.py` 同构：

- `watchlist_event_settings`：家庭默认开关（逐 `event_type` 一行，缺行由代码默认补齐）；
- `watchlist_event_subscriptions`：逐标的覆盖（存在且停用 = 该标的关掉这类事件）。

## 为什么允许 `asset_type='manager'`

行情类规则的 `service.upsert_alert` 拒绝 manager / portfolio / index（没有报价，
「配了永不响」）。事件提醒恰恰相反：**「自选里跟的是经理本人」是本卡的目标场景**，
它的触发源是 `manager_tenures` 的任期行变化，不需要报价。

## 边界（都在实现里硬性成立）

- 不做公告 NLP、不做情绪分析：只读**结构化任期行**；
- **宁可漏报**：本地没有任期行的经理（抓取覆盖不全）不产生事件，不用
  `fund_manager_em` 的粗粒度人员名单反推离任；
- 同一基金同一天的多位经理变更**合并成一条**通知，去重锚点是**事件日期**
  （不是「今天」），跨天重跑不会重复提醒。
"""

from __future__ import annotations

from datetime import date
from typing import Any, Optional, Sequence

from sqlalchemy.orm import Session

from app.domains.watchlist.models import WatchlistEventSettings, WatchlistEventSubscription
from app.services.alerts import rules
from app.services.alerts.business_key import canonical_identity
from app.services.asset.asset_identity import clean

#: 基金经理变更（离任 / 新任 / 增聘）。后续新增事件类型只加常量 + 默认开关，不改表结构。
EVENT_MANAGER_CHANGE = 'MANAGER_CHANGE'

EVENT_TYPES = (EVENT_MANAGER_CHANGE,)

EVENT_LABELS = {EVENT_MANAGER_CHANGE: '基金经理变更'}

#: 通知级别（与 `rules.HOLDING_RETURN_LEVEL` 同档：知道就行，不需要立刻处理）。
EVENT_LEVEL = 'P2'

#: 家庭默认：**关闭**。事件提醒是「用户主动订阅」的东西，默认开会在用户没预期时
#: 突然往提醒中心塞消息（且经理变更是低频事件，默认关不会导致「功能白做」）。
DEFAULT_EVENT_SETTINGS: dict[str, dict[str, Any]] = {
    EVENT_MANAGER_CHANGE: {'is_enabled': False, 'level': EVENT_LEVEL},
}

NOTIFICATION_CATEGORY = rules.NOTIFICATION_CATEGORY


def normalize_event_type(value: Optional[str]) -> str:
    """归一事件类型；不认识的值抛错（不静默退化成一个默认类型）。"""
    text = (value or '').strip().upper()
    if text not in EVENT_TYPES:
        raise ValueError(f'不支持的事件类型：{value!r}（可选：{", ".join(EVENT_TYPES)}）')
    return text


def get_event_settings(db: Session, family_id: int) -> dict[str, dict[str, Any]]:
    """家庭事件提醒默认口径：库里有行就覆盖，缺行用代码默认值补齐。"""
    rows = db.query(WatchlistEventSettings).filter(WatchlistEventSettings.family_id == family_id).all()
    stored = {r.event_type: r for r in rows}
    result: dict[str, dict[str, Any]] = {}
    for event_type, defaults in DEFAULT_EVENT_SETTINGS.items():
        row = stored.get(event_type)
        result[event_type] = {
            'event_type': event_type,
            'label': EVENT_LABELS.get(event_type, event_type),
            'is_enabled': bool(row.is_enabled) if row else defaults['is_enabled'],
            'level': defaults['level'],
            'is_customized': row is not None,
        }
    return result


def update_event_settings(db: Session, family_id: int, updates: Sequence[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """更新家庭事件默认开关（按类型 upsert）。只接受 `event_type` + `is_enabled`。"""
    existing = {
        r.event_type: r
        for r in db.query(WatchlistEventSettings).filter(WatchlistEventSettings.family_id == family_id).all()
    }
    for item in updates:
        event_type = normalize_event_type(item.get('event_type'))
        enabled = bool(item.get('is_enabled', False))
        row = existing.get(event_type)
        if row is None:
            row = WatchlistEventSettings(family_id=family_id, event_type=event_type, is_enabled=enabled)
            db.add(row)
            existing[event_type] = row
        else:
            row.is_enabled = enabled
    db.flush()
    return get_event_settings(db, family_id)


def subscription_identity(row: WatchlistEventSubscription) -> tuple:
    """订阅行 → `(symbol, market, venue, asset_type, event_type)`。"""
    return canonical_identity(row.symbol, row.market, row.venue, row.asset_type) + (clean(row.event_type),)


def load_subscriptions(db: Session, family_id: int) -> dict[tuple, WatchlistEventSubscription]:
    """本家庭全部事件订阅，按 `(身份四段, event_type)` 索引。"""
    rows = (
        db.query(WatchlistEventSubscription)
        .filter(WatchlistEventSubscription.family_id == family_id)
        .order_by(WatchlistEventSubscription.id.asc())
        .all()
    )
    return {subscription_identity(row): row for row in rows}


def effective_enabled(
    settings: dict[str, dict[str, Any]],
    subscription: Optional[WatchlistEventSubscription],
    event_type: str,
) -> bool:
    """生效口径：逐标的订阅优先（存在即代表用户表过态），否则回落到家庭默认。

    与 `scan._effective_magnitude` 同一取舍：`存在但停用 = 关掉`，
    `不存在 = 跟随家庭默认`。
    """
    if subscription is not None:
        return bool(subscription.is_active)
    return bool(settings.get(event_type, {}).get('is_enabled'))


def upsert_subscription(
    db: Session,
    family_id: int,
    identity: tuple,
    event_type: str,
    *,
    is_active: bool,
) -> WatchlistEventSubscription:
    """按业务键写一行订阅（存在则改 `is_active`）。"""
    symbol, market, venue, asset_type = identity
    if not clean(symbol):
        raise ValueError('事件订阅必须给出标的代码')
    key = canonical_identity(symbol, market, venue, asset_type) + (clean(event_type),)
    row = (
        db.query(WatchlistEventSubscription)
        .filter(
            WatchlistEventSubscription.family_id == family_id,
            WatchlistEventSubscription.symbol == key[0],
            WatchlistEventSubscription.market == key[1],
            WatchlistEventSubscription.venue == key[2],
            WatchlistEventSubscription.asset_type == key[3],
            WatchlistEventSubscription.event_type == key[4],
        )
        .first()
    )
    if row is None:
        row = WatchlistEventSubscription(
            family_id=family_id,
            symbol=key[0],
            market=key[1],
            venue=key[2],
            asset_type=key[3],
            event_type=key[4],
            is_active=is_active,
        )
        db.add(row)
    else:
        row.is_active = is_active
    db.flush()
    return row


def target_payload(
    settings: dict[str, dict[str, Any]],
    subscriptions: dict[tuple, WatchlistEventSubscription],
    identity: tuple,
    event_type: str = EVENT_MANAGER_CHANGE,
) -> dict[str, Any]:
    """单个标的的事件提醒口径（速览抽屉用）：`is_active` 是**生效值**，`is_override` 说明来源。"""
    sub = subscriptions.get(canonical_identity(*identity) + (clean(event_type),))
    return {
        'event_type': event_type,
        'label': EVENT_LABELS.get(event_type, event_type),
        'is_active': effective_enabled(settings, sub, event_type),
        'is_override': sub is not None,
        'family_default': bool(settings.get(event_type, {}).get('is_enabled')),
    }


def _join_names(names: Sequence[str]) -> str:
    unique = [n for i, n in enumerate(names) if n and n not in names[:i]]
    return '、'.join(unique)


def manager_change_message(
    fund_name: str,
    changes: Sequence[dict[str, str]],
    as_of: date,
) -> tuple[str, str]:
    """组装一条基金经理变更通知（同一基金同一天的多位经理合并）。

    `changes` 每项 `{"kind": "离任"|"新任", "manager": 姓名}`。文案刻意**不写建议**
    （不说「建议赎回」），只陈述事实 + 指向详情页：投资决策不该由提醒替用户做。
    """
    left = [c['manager'] for c in changes if c['kind'] == '离任']
    joined = [c['manager'] for c in changes if c['kind'] == '新任']
    parts: list[str] = []
    if left:
        parts.append(f'{_join_names(left)} 离任')
    if joined:
        parts.append(f'{_join_names(joined)} 新任')
    detail = '；'.join(parts) if parts else '经理任期发生变化'
    title = f'{fund_name} 基金经理变更'
    body = f'{detail}（{as_of.strftime("%Y-%m-%d")}）。点开可查看该基金的基金经理明细。'
    return title, body
