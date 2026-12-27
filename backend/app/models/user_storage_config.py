# -*- coding: utf-8 -*-
"""用户自带对象存储（BYO R2/S3）授权配置（#4083，设计稿 §9.11.2 / §9.11.6）。

「单目标写入」的物理保证：每个用户至多一条激活配置（``user_id`` 唯一），
``private && byo`` 的投喂只构造指向该 bucket 的 ``R2BlobStore``，绝不调用
我方 ``get_blob_store()``，也不写 ``content_blob`` / ``blob_acl``。

凭据口径复用 ``services/ai_recognizer/llm_credentials``（Fernet + 版本轮换）：
``access_key_cipher`` 只存密文，接口与日志只回末 4 位；撤销授权 = 删本行，
``research_material`` 的原件引用与记录不级联删除，转为「断链预期态」。

归 user 域（含 user_id），须同步登记 ``DATA_DOMAIN_REGISTRY``。
"""

from sqlalchemy import Column, ForeignKey, Integer, String, Text, UniqueConstraint

from app.core.database import Base, PrimaryKeyMixin, TimestampMixin


class UserStorageConfig(Base, PrimaryKeyMixin, TimestampMixin):
    """用户自己的 R2 / S3 兼容 bucket 与 scoped token（加密）。"""

    __tablename__ = 'user_storage_configs'
    __table_args__ = (UniqueConstraint('user_id', name='uq_user_storage_configs_user'),)

    user_id = Column(
        Integer,
        ForeignKey('users.id', ondelete='CASCADE'),
        nullable=False,
        unique=True,
        index=True,
        comment='归属用户（单目标写入：每人至多一条激活配置）',
    )
    provider = Column(String(16), nullable=False, default='r2', comment='r2 或 s3 兼容')
    endpoint_url = Column(String(300), nullable=False, comment='S3 兼容端点（https，已过公网校验）')
    bucket = Column(String(128), nullable=False, comment='目标 bucket 名称')
    region = Column(String(40), nullable=False, default='auto', comment='R2 固定 auto；S3 兼容可指定')
    access_key_cipher = Column(Text, nullable=False, comment='Fernet 密文（access_key_id + secret_access_key）')
    key_version = Column(Integer, nullable=False, default=1, comment='加密密钥版本（轮换用）')
