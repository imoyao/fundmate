# -*- coding: utf-8 -*-
"""用户自选的 IMA 目标知识库（#4144，设计稿 §9.12）。

IMA 只发账号级 Client ID + API Key，没有按库收窄的授权范围；因此后端白名单
必须钉死一个目标库。每个用户的知识库名称 / ID 都不同，且用户需要能随时改选，
所以白名单来源不是全局写死的 ENV，而是**用户显式选定、按 user_id 持久化的这一行**
（ENV 仅作可选的上限约束）。

数据域：``user``（含 user_id），登记见 ``app.core.db_factory.DATA_DOMAIN_REGISTRY``。
"""

from sqlalchemy import Column, ForeignKey, Integer, String, UniqueConstraint

from app.core.database import Base, PrimaryKeyMixin, TimestampMixin


class UserImaTargetKb(Base, PrimaryKeyMixin, TimestampMixin):
    """一个用户当前选定的 IMA 目标知识库。"""

    __tablename__ = 'user_ima_target_kb'
    __table_args__ = (UniqueConstraint('user_id', name='uq_user_ima_target_kb_user'),)

    #: 归属用户（多用户隔离键；与 family 无关，同 UserMcpCredential）
    user_id = Column(
        Integer,
        ForeignKey('users.id', ondelete='CASCADE'),
        nullable=False,
        index=True,
        comment='归属用户（多用户隔离键）',
    )
    #: IMA 知识库 ID（来自用户账号下的知识库列举，非用户自由输入）
    knowledge_base_id = Column(String(128), nullable=False, comment='目标知识库 ID')
    #: 选库时 IMA 返回的库名快照，仅用于展示
    knowledge_base_name = Column(String(200), nullable=False, default='', comment='目标知识库名称')
