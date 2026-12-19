# -*- coding: utf-8 -*-
"""账本精灵消息赞踩反馈（#3758 P1）：写入 / 幂等 upsert / 撤销.

职责边界：只回答「这条消息用户觉得有用没用」。不收文字原因、不做量表、不打通
FeedLog（用户已拍板「后面有需要再说」）——所以本模块没有 schedule / 回收 / 天级
聚合，只有一条写路径。

幂等口径（issue 验收第 5 条「重复提交不产生第二行」）：
- **唯一键是库级保证** `(user_id, message_id)`，写路径不自己「先查再插」——那在并发
  下会留两行（与 production 双库 + 可能的并发点击同形）；
- 写入用 savepoint 隔离：撞键时只回滚这一条、再改既有那行（`IntegrityError` 兜底），
  `db.rollback()` 会把整个请求事务抹掉（AGENTS.md 记过这个坑）。
- **换赞踩是改同一行**而不是新增（前端互斥切换，用户的反悔不该变成两条记录）。

归属校验复用 ``session_store.get_owned``：越权 / 不存在的 session_id 一律 404
（不泄露存在性，与 chat / 会话详情同口径）。message_id 本身不校验存在性——
后端不落消息 id（#3757 起由前端分配），会话原文会被压缩裁剪，旧消息的反馈仍要留着。
"""

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as OrmSession

from app.domains.agent.models import AgentFeedback
from app.services.ai_recognizer.session_store import get_owned

__all__ = ['RATINGS', 'record', 'withdraw']

#: 二元评价词表（与 models.AgentFeedback 的 CheckConstraint 同一份枚举）
RATINGS = ('like', 'dislike')


def record(
    db: OrmSession,
    *,
    user_id: int,
    session_id: str,
    message_id: str,
    rating: str,
) -> AgentFeedback:
    """写入（或改写）一条消息反馈，返回落库后的那一行；不存在则新建。

    调用方（视图）已用 schema 挡住非法 rating，本层再兜一次：服务层不该假设
    「只有 HTTP 会调我」——绕过 schema 调用会撞 CheckConstraint 报数据库级异常
    （错误信封只剩固定 500 文案，排查看不出是入参问题）。
    """
    if rating not in RATINGS:
        raise ValueError(f'rating 只能是 {"/".join(RATINGS)} 之一')
    get_owned(db, session_id=session_id, user_id=user_id)

    row = (
        db.query(AgentFeedback).filter(AgentFeedback.user_id == user_id, AgentFeedback.message_id == message_id).first()
    )
    if row is not None:
        row.rating = rating
        row.session_id = session_id
        db.flush()
        return row

    row = AgentFeedback(
        user_id=user_id,
        session_id=session_id,
        message_id=message_id,
        rating=rating,
    )
    try:
        with db.begin_nested():  # savepoint：撞唯一键只回滚这一条
            db.add(row)
    except IntegrityError:
        # 并发提交：另一个请求先落了同一 (user_id, message_id)，交回既有那行并改值
        again = (
            db.query(AgentFeedback)
            .filter(AgentFeedback.user_id == user_id, AgentFeedback.message_id == message_id)
            .first()
        )
        if again is None:  # pragma: no cover - 唯一键冲突却查不到，属数据异常
            raise
        again.rating = rating
        again.session_id = session_id
        db.flush()
        return again
    db.flush()
    return row


def withdraw(db: OrmSession, *, user_id: int, message_id: str) -> bool:
    """撤销本人对某条消息的赞踩，返回「本次是否真的删掉了一行」。

    幂等：没有那行也返回 False 而不是 404 —— 撤销是「把它变成没表态」，
    用户连点两次 / 页面重试时第二次本来就无事可做，报错只会让人以为失败了。
    归属校验**靠 ``user_id`` 过滤本身**（唯一键就是 ``(user_id, message_id)``，
    他人的行匹配不上，不可能被删）——故不需要再带 session_id 做一次归属校验：
    撤销的语义是「我没表态过」，不是「删掉那一行」。
    """
    row = (
        db.query(AgentFeedback)
        .filter(AgentFeedback.user_id == user_id, AgentFeedback.message_id == message_id)
        .first()
    )
    if row is None:
        return False
    db.delete(row)
    db.flush()
    return True
