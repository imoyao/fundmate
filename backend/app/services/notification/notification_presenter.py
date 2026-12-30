# -*- coding: utf-8 -*-
"""站内消息呈现层：四要素派生、折叠、过期（设计文档 `docs/design/notifications-ia.md`）。

WHY 单独一层
------------
`notification_service` 是**写入口与存取口径**，它的体量已被 `guard_service_size`
冻结（只减不增）。而「一条消息该长什么样」随消息类型增加会持续变化，塞回同一个文件
只会把它推回上帝模块的老路。故派生逻辑全部落在这里，service 只保留存取。

三条口径
--------
1. **四要素派生**：`action_label` / `action_path` / `kind` / `collapse_count` 全部由
   `app/core/message_specs.py` 的注册表现算，**不落库**——改落点只改注册表，
   历史行自动跟随，不需要回填数据。
2. **折叠**：同 `collapse_key` 只返回最新一条并附 `collapse_count`。待办（`kind='todo'`）
   不折叠：每一件都要单独处理，合并会藏掉其中一件。
3. **过期**：超过 `ttl_days` 的不计入未读、不进浮层与首页。语义即「过期自动归档」，
   不写库、不需要定时任务——所以本次改动零迁移。
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any, Optional, Sequence

from sqlalchemy.orm import Session

from app.core import message_specs
from app.core.message_specs import KIND_TODO, get_spec
from app.domains.notification.models import Notification

logger = logging.getLogger(__name__)

#: 扫描未读时的硬上限：家庭级数据量在几十条，这里是防脏数据把请求拖垮的兜底。
_SCAN_LIMIT = 500

_LEVEL_ORDER = {'P0': 0, 'P1': 1, 'P2': 2}


def is_expired(row: Notification, now: Optional[datetime] = None) -> bool:
    """按注册表的 `ttl_days` 判过期。未登记 / 未配置 ttl / 无创建时间 → 不过期。

    宁可留下一条过时消息，也不能把一条真消息按「没有时间戳」判死。
    """
    spec = get_spec(row.source_type)
    if spec is None or spec.ttl_days is None or row.created_at is None:
        return False
    return (now or datetime.now()) - row.created_at > timedelta(days=spec.ttl_days)


def serialize(row: Notification) -> dict[str, Any]:
    """单条序列化（含四要素）。历史脏数据未登记时给空动作，前端据此只标已读不跳。"""
    spec = get_spec(row.source_type)
    return {
        'id': row.id,
        'level': row.level,
        'category': row.category,
        'title': row.title,
        'body': row.body,
        'source_type': row.source_type,
        'source_key': row.source_key,
        'is_read': bool(row.is_read),
        'created_at': row.created_at.isoformat() if row.created_at else None,
        'read_at': row.read_at.isoformat() if row.read_at else None,
        'kind': spec.kind if spec else 'fyi',
        'action_label': spec.action_label if spec else '',
        'action_path': spec.path(row.source_key) if spec else None,
        'collapse_count': 1,
        'expired': is_expired(row),
    }


def _is_todo(row: Notification) -> bool:
    spec = get_spec(row.source_type)
    return bool(spec and spec.kind == KIND_TODO)


def collapse(rows: Sequence[Notification]) -> list[dict[str, Any]]:
    """按折叠键分组，每组留最新一条；待办不参与折叠。

    `rows` 需已按「新的在前」排好序：分组时先到的那条即最新。

    折叠键里带 `is_read`：否则「同标的 12-10 未读、12-11 已读」两条会被并成一条已读，
    未读凭空消失——红点比列表多，用户第一反应是消息丢了。
    """
    groups: dict[str, dict[str, Any]] = {}
    for row in rows:
        if _is_todo(row):
            key = f'todo:{row.id}'
        else:
            business = message_specs.collapse_key(row.source_type, row.source_key)
            key = f'{business}|{int(bool(row.is_read))}'
        hit = groups.get(key)
        if hit is None:
            groups[key] = serialize(row)
            continue
        hit['collapse_count'] += 1
    return list(groups.values())


def _live_unread(db: Session, family_id: int) -> list[Notification]:
    """未读且未过期的行（新的在前）。过期行不参与未读口径。"""
    rows = (
        db.query(Notification)
        .filter(Notification.family_id == family_id, Notification.is_read.is_(False))
        .order_by(Notification.created_at.desc(), Notification.id.desc())
        .limit(_SCAN_LIMIT)
        .all()
    )
    return [row for row in rows if not is_expired(row)]


def unread_count(db: Session, family_id: int) -> int:
    """未读**组数**：扣掉过期、按折叠键合并。红点、分段数字、列表条数共用这一个口径。

    这是本设计里唯一允许的未读算法。任何一个地方自己数 `is_read=False`，
    红点就会和列表对不上，用户从此不信任何数字。
    """
    return len(collapse(_live_unread(db, family_id)))


def unread_items(db: Session, family_id: int, limit: int) -> list[dict[str, Any]]:
    """折叠后的未读条目（首页横栏 / 浮层用）。"""
    return collapse(_live_unread(db, family_id))[: max(1, int(limit))]


def segment_counts(db: Session, family_id: int) -> dict[str, int]:
    """三段计数（待办 / 提醒 / 归档），与列表、红点同源。

    前端分段标签上的数字必须来自这里，不能在本地 `filter`——本地算的是「当前这一页」，
    和红点对不上时用户会以为消息丢了（这正是旧的 5 Tab 方案的问题之一）。
    """
    rows = (
        db.query(Notification)
        .filter(Notification.family_id == family_id)
        .order_by(Notification.created_at.desc(), Notification.id.desc())
        .limit(_SCAN_LIMIT)
        .all()
    )
    todo = fyi = archive = 0
    for item in collapse(rows):
        if item['kind'] == KIND_TODO:
            todo += 1
        elif item['is_read'] or item['expired']:
            archive += 1
        else:
            fyi += 1
    return {'todo': todo, 'fyi': fyi, 'archive': archive}


def banner_notification(db: Session, family_id: int) -> Optional[dict[str, Any]]:
    """首页横栏候选：折叠后未读里级别最高的一条（同级取最新）。

    只取 1 条是刻意的——横栏堆多条就成噪音，弱提醒一律回落到铃铛。
    """
    items = unread_items(db, family_id, _SCAN_LIMIT)
    if not items:
        return None
    return min(items, key=lambda item: (_LEVEL_ORDER.get(item['level'], 9), -item['id']))


def validate_candidates(candidates: Sequence[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    """把候选拆成「可发送」与「契约违例」。

    **不抛异常**是有意为之：本函数在导入编排、每日调度、请求路径上都会被调用，
    抛错会让一次措辞失误连累已经完成的业务动作。违例一律丢弃 + `error` 日志，
    由 `scripts/guard_notification_specs.py` 在 CI 阶段拦在合入前。

    违例判据（三条）：
    - `source_type` 未在注册表登记；
    - 注册表里的 `category` 与候选自带的不一致（登记与生产方口径已分叉）；
    - 落地页构造返回空（没有可去的地方 ⇒ 不该产生未读）。
    """
    ok: list[dict[str, Any]] = []
    rejected: list[str] = []
    for item in candidates:
        source_type = str(item.get('source_type') or '')
        spec = get_spec(source_type)
        if spec is None:
            rejected.append(f'未登记的 source_type: {source_type!r}')
            continue
        if str(item.get('category') or '') != spec.category.value:
            rejected.append(f'{source_type}: category={item.get("category")!r} 与注册表 {spec.category.value!r} 不一致')
            continue
        if not spec.path(item.get('source_key')):
            rejected.append(f'{source_type}: source_key={item.get("source_key")!r} 构造不出落地页，拒绝产生未读')
            continue
        ok.append(item)
    if rejected:
        logger.error('站内消息契约违例，已丢弃 %d 条: %s', len(rejected), '; '.join(rejected))
    return ok, rejected
