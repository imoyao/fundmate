# -*- coding: utf-8 -*-
"""站内通知服务：唯一写入口 + 读取口径（user 域 notifications 表）。

设计要点
--------
1. **幂等写入**：`emit_many` 先批量查已有 dedup_key，只插入缺失项。
   之所以「先查后插」而不是靠唯一约束抛异常兜底——本服务常在请求路径上被
   调用（见下第 2 点），`IntegrityError` 后的 `rollback()` 会把同一事务里
   其它未提交的改动一起回滚掉，代价远大于一次 `IN` 查询。

2. **懒生成（lazy refresh）**：站内消息只有在用户在线时才可能被消费，
   因此不需要后台定时任务——在读取前顺带跑一次生成即可，天然等价且省掉
   调度器。真正的定时任务要等站外推送（#508）才需要，那时消息必须在用户
   离线时也能产出。

3. **分级与节流**：level=P0/P1/P2 决定展示位置（首页横栏 / 消息盒）。
   dedup_key 含日期，故「同标的同规则一天至多一条」由唯一约束保证，
   落实需求文档 §9.3 的节流铁律（宁可漏报，不可滥报）。

4. **合规**：title/body 由调用方产出，本层不做措辞加工，但约定全链路
   只陈述「某条规则被触发了」这一客观事实，禁止「建议买入 / 建议卖出」。
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Optional, Sequence

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core import message_specs
from app.domains.notification.models import Notification
from app.services.notification.notification_presenter import validate_candidates

# 单页返回上限：防止前端传超大 limit 拖垮请求（AGENTS.md「请求路径禁止全表扫描」）。
MAX_LIMIT = 200
DEFAULT_LIMIT = 50


def build_dedup_key(source_type: str, source_key: str, day: Optional[date] = None) -> str:
    """构造去重键：`来源类型:业务键:日期`。

    日期是节流粒度：同一天同一来源同一业务键只产生一条。调用方不要自行拼字符串，
    避免各处粒度不一致（有的按天、有的按小时）导致去重失效。
    """
    return f'{source_type}:{source_key}:{(day or date.today()).isoformat()}'


def emit_many(db: Session, family_id: int, candidates: Sequence[dict[str, Any]]) -> int:
    """批量幂等写入通知，返回**新建**条数。
    每项需含 level / category / title / dedup_key / source_type，可选 body / source_key；
    写库前过 `validate_candidates`：没有落地页的消息不产生未读（设计文档 §3.2）。
    """
    sendable, _rejected = validate_candidates(candidates)
    if not sendable:
        return 0
    keys = [c['dedup_key'] for c in sendable]
    existing = {
        key
        for (key,) in db.query(Notification.dedup_key).filter(
            Notification.family_id == family_id,
            Notification.dedup_key.in_(keys),
        )
    }
    # 批内去重：同一批 candidates 里可能有两条一模一样的 dedup_key（例如同一 symbol
    # 命中两个身份不同的标的），只按 DB 已有键过滤会把它们一起插入 → flush 撞
    # `uq_notification_family_dedup`。幂等语义是「同键只留一条」，批内同样适用，
    # 保留先出现的那条（调用方通常把带展示名的目标排在前面）。
    fresh: list[dict[str, Any]] = []
    seen = set(existing)
    for candidate in sendable:
        key = candidate['dedup_key']
        if key in seen:
            continue
        seen.add(key)
        fresh.append(candidate)
    if not fresh:
        return 0
    db.add_all([Notification(family_id=family_id, **item) for item in fresh])
    db.flush()
    return len(fresh)


def list_notifications(
    db: Session,
    family_id: int,
    *,
    unread_only: bool = False,
    limit: int = DEFAULT_LIMIT,
) -> list[Notification]:
    """通知列表（未读优先、新的在前）。"""
    safe_limit = max(1, min(int(limit or DEFAULT_LIMIT), MAX_LIMIT))
    query = db.query(Notification).filter(Notification.family_id == family_id)
    if unread_only:
        query = query.filter(Notification.is_read.is_(False))
    return query.order_by(Notification.created_at.desc(), Notification.id.desc()).limit(safe_limit).all()


def total_count(db: Session, family_id: int) -> int:
    """本家庭通知总条数（列表分页用）。"""
    return db.query(func.count(Notification.id)).filter(Notification.family_id == family_id).scalar() or 0


def mark_read(db: Session, family_id: int, notification_id: int) -> bool:
    """标记单条已读；返回是否命中（False = 不存在或不属于本家庭）。

    family_id 必须参与过滤：否则任何登录用户都能改别人的已读状态。
    """
    row = db.query(Notification).filter(Notification.id == notification_id, Notification.family_id == family_id).first()
    if row is None:
        return False
    if not row.is_read:
        row.is_read = True
        row.read_at = datetime.now()
    db.flush()
    return True


def mark_all_read(db: Session, family_id: int) -> int:
    """把**提醒类**全部标记已读，返回本次被标记条数。

    待办（`kind='todo'`）不在其中：它的终态是「处理完」，标已读只会让缺口从界面上消失
    而事情仍在（设计文档 §4）。排除清单来自注册表，新增待办类型自动被排除。
    """
    query = db.query(Notification).filter(Notification.family_id == family_id, Notification.is_read.is_(False))
    todos = message_specs.todo_source_types()
    if todos:
        query = query.filter(Notification.source_type.notin_(todos))
    count = query.update({'is_read': True, 'read_at': datetime.now()}, synchronize_session=False)
    return int(count or 0)
