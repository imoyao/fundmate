# -*- coding: utf-8 -*-
"""MCP 服务基本信息（应用市场卡片的数据源）。

服务级元数据：不含 ``user_id``、不含任何凭据或上游地址，任何登录用户看到的
都是同一份清单。与 ``mcp_provider_tools``（tools/list 采样事实）分工：
本表回答「这家服务是什么、支持哪种认证」，采样表回答「上游此刻有哪些工具」。

数据域：``user``（与 OAuth 编排同域），登记见 ``app.core.db_factory.DATA_DOMAIN_REGISTRY``。
"""

from sqlalchemy import Boolean, Column, Integer, String, Text, UniqueConstraint

from app.core.database import Base, PrimaryKeyMixin, TimestampMixin


class McpProvider(Base, PrimaryKeyMixin, TimestampMixin):
    """一行 = 一个代码登记过的 MCP 服务。"""

    __tablename__ = 'mcp_providers'
    __table_args__ = (UniqueConstraint('provider', name='uq_mcp_provider_provider'),)

    #: 注册表键（tzzb / qieman），与 user_mcp_credentials.provider 逐字一致
    provider = Column(String(50), nullable=False, index=True, comment='MCP provider 名')
    name = Column(String(100), nullable=False, comment='展示名')
    description = Column(Text, nullable=False, default='', comment='一句话定位')
    icon_key = Column(String(50), nullable=False, default='', comment='前端图标标识')
    #: JSON 数组字符串：["oauth2", "static_token"]，支持一种或两种
    auth_types = Column(Text, nullable=False, default='[]', comment='支持的认证方式 JSON 数组')
    preferred_auth_type = Column(String(20), nullable=False, default='oauth2', comment='卡片主按钮默认认证方式')
    supports_sync = Column(Boolean, nullable=False, default=False, comment='是否接入数据同步流')
    sort_order = Column(Integer, nullable=False, default=0, comment='展示排序')
    enabled = Column(Boolean, nullable=False, default=True, comment='是否上架')
