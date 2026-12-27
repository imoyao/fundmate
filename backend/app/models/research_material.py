# -*- coding: utf-8 -*-
"""特别关注研究档案的外部素材主记录（#4083，设计稿 §9.10.2 / §9.11.3）。

**记录是主体，原件只是附件**：本表是权威元数据（标题、抽取正文、AI 摘要、我的备注、
判断快照的引用键），二进制原件的存放位置由 ``storage_backend`` + ``object_key``
指向；可达性**实时派生**自 ``storage_backend + 当前授权态``，不设 ``is_available``
列、不随撤销授权级联删除。用户撤销 BYO 授权或删库后，记录 / AI 摘要 / 备注 /
判断快照全部保留，仅原件显示「原件不可见，重新授权后可恢复」，重新授权按原
``object_key`` 自动恢复，零迁移、零同步。

AI 写入边界（§9.10.2）：``ai_summary`` 只由 AI 摘要服务写，``note`` 只由用户写，
两者不得拼接成一条「我的判断」；判断快照另存 append-only 表。

归 user 域（含 user_id），须同步登记 ``DATA_DOMAIN_REGISTRY``。
"""

from sqlalchemy import CheckConstraint, Column, DateTime, ForeignKey, Integer, String, Text

from app.core.database import Base, PrimaryKeyMixin, TimestampMixin


class ResearchMaterial(Base, PrimaryKeyMixin, TimestampMixin):
    """一条外部素材的权威记录与原件引用。"""

    __tablename__ = 'research_material'
    __table_args__ = (
        CheckConstraint("visibility IN ('public', 'private')", name='ck_research_material_visibility'),
        CheckConstraint("storage_backend IN ('default', 'byo')", name='ck_research_material_backend'),
    )

    user_id = Column(
        Integer,
        ForeignKey('users.id', ondelete='CASCADE'),
        nullable=False,
        index=True,
        comment='归属用户（个人私有研究，不随家庭共享）',
    )
    subject_key = Column(String(120), nullable=False, index=True, comment='标的键（经理码 / 基金码等）')
    source_type = Column(String(24), nullable=False, default='text', comment='pdf/docx/md/html/text/image/url')
    url = Column(String(500), nullable=True, comment='原文链接')
    site = Column(String(120), nullable=True, comment='来源站点')
    title = Column(String(300), nullable=False, default='', comment='素材标题')
    published_at = Column(DateTime, nullable=True, comment='原文发布时间')
    content = Column(Text, nullable=False, default='', comment='抽取正文（可折叠查看）')
    ai_summary = Column(Text, nullable=False, default='', comment='AI 生成摘要 · 待核对（仅 AI 服务写）')
    note = Column(Text, nullable=False, default='', comment='我的备注（仅用户写，与 AI 摘要分层）')
    fetch_status = Column(String(24), nullable=False, default='ok', comment='抓取/解析状态')
    visibility = Column(String(10), nullable=False, default='private', comment='public / private 可见性视图')
    storage_backend = Column(String(10), nullable=False, default='default', comment='default 我方池 / byo 用户 bucket')
    blob_sha256 = Column(String(64), nullable=True, index=True, comment='流式 SHA-256 内容寻址键')
    object_key = Column(String(200), nullable=True, comment='原件对象键（重新授权后按此键恢复）')
    mime = Column(String(120), nullable=True, comment='原件内容类型')
    size = Column(Integer, nullable=True, comment='原件字节数')
