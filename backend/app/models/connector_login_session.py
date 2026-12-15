# -*- coding: utf-8 -*-
"""扫码登录的临时会话表（连接器 cli_login 认证方式）。

一条记录 = 某个用户发起的一次上游扫码登录（如天天基金 ttskill）。它只保存
**尚未完成**的登录上下文（设备私钥 / device_code 等），全部加密；完成后
token 落到统一凭据表 ``user_mcp_credentials``（auth_type='cli_login'），
本行标记 consumed 不再含可用秘密。

为什么不放内存：扫码窗口可能跨 10 分钟，多实例部署时发起与轮询可能落到
不同进程；放库且按 ``(user_id, provider, session_id)`` 归属校验，既支持
多实例，也防止「拿到别人的 session_id 就能替对方收 token」。

数据域：``user``（含 user_id），登记见 ``app.core.db_factory.DATA_DOMAIN_REGISTRY``。
"""

from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint

from app.core.database import Base, PrimaryKeyMixin, TimestampMixin


class ConnectorLoginSession(Base, PrimaryKeyMixin, TimestampMixin):
    """一次待完成的扫码登录会话。"""

    __tablename__ = 'connector_login_sessions'
    __table_args__ = (UniqueConstraint('provider', 'session_id', name='uq_connector_login_session'),)

    user_id = Column(
        Integer,
        ForeignKey('users.id', ondelete='CASCADE'),
        nullable=False,
        index=True,
        comment='发起登录的用户（多用户隔离键）',
    )
    provider = Column(String(50), nullable=False, index=True, comment='连接器标识（ttfund）')
    session_id = Column(String(100), nullable=False, comment='上游登录会话 ID')
    status = Column(
        String(20),
        nullable=False,
        default='pending',
        comment='pending / consumed / expired / rejected / revoked / error',
    )
    #: Fernet 加密的会话秘密 JSON（device_code / 设备私钥等），明文只在内存
    cipher_text = Column(Text, nullable=False, comment='Fernet 加密的登录会话 JSON')
    #: 加密密钥版本，支持轮换
    key_version = Column(Integer, nullable=False, default=1, comment='加密密钥版本')
    #: 登录会话过期时间（东八区 naive）
    expires_at = Column(DateTime, nullable=True, comment='登录会话过期时间')
