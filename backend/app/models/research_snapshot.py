# -*- coding: utf-8 -*-
"""特别关注研究档案的 append-only 认知快照（#4084，设计稿 §9.10.2 / §9.11.3）。

**快照是判断证据，不带任何存储状态字段**：本表只记录「当时怎么想」
（``occurred_at`` / ``direction`` / ``title`` / ``body`` / ``linked_material_ids``），
**没有** ``original_status`` / ``is_available`` / ``storage_backend`` 等列。
原件可达性由 ``research_material`` 的 ``storage_backend + 当前授权态`` 实时派生，
撤销 BYO 授权或删库只影响原件位，不级联删除快照，也不回填快照行。

``title`` / ``body`` 只能由用户显式「记一条判断」写入；AI 摘要只写
``research_material.ai_summary``，二者在字段与写入权限上严格隔离（反收藏夹硬约束）。

归 user 域（含 user_id），须同步登记 ``DATA_DOMAIN_REGISTRY``。
"""

from sqlalchemy import CheckConstraint, Column, DateTime, ForeignKey, Integer, String, Text

from app.core.database import Base, PrimaryKeyMixin, TimestampMixin


class ResearchSnapshot(Base, PrimaryKeyMixin, TimestampMixin):
    """一条不可覆盖的判断快照。"""

    __tablename__ = 'research_snapshot'
    __table_args__ = (
        CheckConstraint("kind IN ('judgment', 'compare')", name='ck_research_snapshot_kind'),
        CheckConstraint("direction IN ('bull', 'watch', 'avoid', 'open')", name='ck_research_snapshot_direction'),
    )

    user_id = Column(
        Integer,
        ForeignKey('users.id', ondelete='CASCADE'),
        nullable=False,
        index=True,
        comment='归属用户（个人私有判断，不随家庭共享）',
    )
    subject_key = Column(String(120), nullable=False, index=True, comment='标的键（经理码 / 基金码等）')
    occurred_at = Column(DateTime, nullable=False, index=True, comment='判断发生日期（时间线主轴）')
    kind = Column(String(24), nullable=False, default='judgment', comment='judgment / compare')
    direction = Column(String(12), nullable=False, default='open', comment='bull / watch / avoid / open')
    title = Column(String(300), nullable=False, default='', comment='一句话结论（仅用户写）')
    body = Column(Text, nullable=False, default='', comment='当时的依据（仅用户写）')
    linked_material_ids = Column(Text, nullable=False, default='[]', comment='引用素材 id 列表（JSON 数组）')
    is_current = Column(Integer, nullable=False, default=0, comment='是否单独置顶为现行一句话结论')
