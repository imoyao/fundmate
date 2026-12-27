# -*- coding: utf-8 -*-
"""私人决策卡数据库层授权状态（#4157，设计稿 §7）。

设计稿 §7 明确要求：「权限门槛必须落在数据库层，前端隐藏不算权限控制」，且
**与付费等级解耦**——付费用户也不一定有资格，须按风险承受能力 / 决策能力 /
专业用户白名单 / 高权重用户审核授予。本表是唯一授权真相源：无行、pending、
rejected、revoked、过期一律 fail-closed；`users.role` 是家庭角色、付费等级是
权益档，两者都不参与本判定。

审核过程留痕见 :class:`ManagerDecisionCardAudit`（append-only）。

数据域：``user``（含 user_id），登记见 ``app.core.db_factory.DATA_DOMAIN_REGISTRY``。
"""

from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, UniqueConstraint

from app.core.database import Base, PrimaryKeyMixin, TimestampMixin

STATUS_PENDING = 'pending'
STATUS_APPROVED = 'approved'
STATUS_REJECTED = 'rejected'
STATUS_REVOKED = 'revoked'
ACCESS_STATUSES = (STATUS_PENDING, STATUS_APPROVED, STATUS_REJECTED, STATUS_REVOKED)

BASIS_MANUAL = 'manual_review'
BASIS_RISK = 'risk_assessment'
BASIS_PROFESSIONAL = 'professional_whitelist'
BASIS_HIGH_WEIGHT = 'high_weight_review'
ACCESS_BASES = (BASIS_MANUAL, BASIS_RISK, BASIS_PROFESSIONAL, BASIS_HIGH_WEIGHT)


class ManagerDecisionCardAccess(Base, PrimaryKeyMixin, TimestampMixin):
    """一个用户当前的私人决策卡授权状态（每用户一行）。"""

    __tablename__ = 'manager_decision_card_access'
    __table_args__ = (UniqueConstraint('user_id', name='uq_manager_decision_card_access_user'),)

    user_id = Column(
        Integer,
        ForeignKey('users.id', ondelete='CASCADE'),
        nullable=False,
        index=True,
        comment='归属用户（多用户隔离键）',
    )
    status = Column(String(20), nullable=False, default=STATUS_PENDING, comment='pending/approved/rejected/revoked')
    basis = Column(String(40), nullable=False, default=BASIS_MANUAL, comment='授予依据（对应设计稿 §7）')
    request_note = Column(String(500), nullable=True, comment='用户申请说明')
    reviewer = Column(String(80), nullable=True, comment='审核人标识（env 白名单 user_id）')
    review_note = Column(String(500), nullable=True, comment='审核意见')
    decided_at = Column(DateTime, nullable=True, comment='最近一次审核决定时间')
    expires_at = Column(DateTime, nullable=True, comment='授权到期时间；NULL=长期有效')
