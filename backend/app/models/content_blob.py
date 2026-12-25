# -*- coding: utf-8 -*-
"""全局内容池与私有读 ACL（#4082，设计稿 §9.11.1 / §9.11.6）。

「私有库 / 公有库」只是**可见性视图**，不是两套物理存储：

- ``content_blob``：单一全局内容表，一行 = 一个流式 SHA-256 对应的物理对象；
  ``visibility='public'`` 表示对所有人可见，``'private'`` 表示仅经 ``blob_acl``
  授权的用户可见；公有命中时私有投喂直接复用同一对象，不存第二份。
- ``blob_acl``：私有内容的读授权引用 ``(user_id, blob_sha256)``，按用户隔离；
  跨用户私有命中可共享物理对象并新增一条 ACL，但**不暴露归属与明文命中回执**。

数据域：``user``（含 user_id / 用户私有授权），登记见
``app.core.db_factory.DATA_DOMAIN_REGISTRY``。
"""

from sqlalchemy import Column, ForeignKey, Integer, String, UniqueConstraint

from app.core.database import Base, PrimaryKeyMixin, TimestampMixin


class ContentBlob(Base, TimestampMixin):
    """单一全局 blob 池中的一行内容寻址元数据。"""

    __tablename__ = 'content_blob'

    sha256 = Column(String(64), primary_key=True, comment='流式 SHA-256 内容寻址键')
    size = Column(Integer, nullable=False, comment='字节数')
    mime = Column(String(120), nullable=False, default='application/octet-stream', comment='内容类型')
    visibility = Column(
        String(10),
        nullable=False,
        default='private',
        comment='public / private 可见性视图（非物理分库）',
    )


class BlobAcl(Base, PrimaryKeyMixin, TimestampMixin):
    """私有 blob 的用户级读授权引用。"""

    __tablename__ = 'blob_acl'
    __table_args__ = (UniqueConstraint('user_id', 'blob_sha256', name='uq_blob_acl_user_sha256'),)

    user_id = Column(
        Integer,
        ForeignKey('users.id', ondelete='CASCADE'),
        nullable=False,
        index=True,
        comment='获授权用户（按 user_id 隔离）',
    )
    blob_sha256 = Column(
        String(64),
        ForeignKey('content_blob.sha256', ondelete='CASCADE'),
        nullable=False,
        index=True,
        comment='content_blob.sha256 引用',
    )
