# -*- coding: utf-8 -*-
"""私人决策卡授权审核留痕（#4157，append-only，设计稿 §7）。

每次申请 / 通过 / 拒绝 / 撤销都追加一行，回答「谁在什么时候按什么依据
决定了什么」；不随当前状态覆盖。审核状态真相源在
:class:`ManagerDecisionCardAccess`。

数据域：``user``（含 user_id），登记见 ``app.core.db_factory.DATA_DOMAIN_REGISTRY``。
"""

from sqlalchemy import Column, DateTime, Integer, String

from app.core.database import Base, PrimaryKeyMixin, TimestampMixin

ACTION_REQUEST = 'request'
ACTION_APPROVE = 'approve'
ACTION_REJECT = 'reject'
ACTION_REVOKE = 'revoke'
AUDIT_ACTIONS = (ACTION_REQUEST, ACTION_APPROVE, ACTION_REJECT, ACTION_REVOKE)


class ManagerDecisionCardAudit(Base, PrimaryKeyMixin, TimestampMixin):
    """一行 = 一次授权状态变更的审计记录。"""

    __tablename__ = 'manager_decision_card_audit'

    user_id = Column(Integer, nullable=False, index=True, comment='被审核用户 ID（不跨库外键）')
    action = Column(String(20), nullable=False, comment='request/approve/reject/revoke')
    basis = Column(String(40), nullable=True, comment='授予依据')
    actor = Column(String(80), nullable=True, comment='操作人（用户自己或审核人 ID）')
    note = Column(String(500), nullable=True, comment='说明 / 审核意见')
    expires_at = Column(DateTime, nullable=True, comment='通过时写入的到期时间')
