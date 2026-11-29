# -*- coding: utf-8 -*-
"""MCP 动作定义（详情抽屉的能力清单）。

一行 = 一个产品侧稳定动作。``tool_name`` 是可空的上游工具名，用来和
``mcp_provider_tools`` 的采样结果对齐；**动作清单不等于采样目录** ——
前者由产品维护中文名与分组，后者是 tools/list 的上游事实，上游改名时只动
``tool_name``，动作的 ``action_key`` 与展示文案不跟着漂。

数据域：``user``（与 OAuth 编排同域），登记见 ``app.core.db_factory.DATA_DOMAIN_REGISTRY``。
"""

from sqlalchemy import Boolean, Column, Integer, String, Text, UniqueConstraint

from app.core.database import Base, PrimaryKeyMixin, TimestampMixin


class McpProviderAction(Base, PrimaryKeyMixin, TimestampMixin):
    """一行 = 某个 provider 的一个可展示动作。"""

    __tablename__ = 'mcp_provider_actions'
    __table_args__ = (
        UniqueConstraint('provider', 'action_key', name='uq_mcp_action_provider_key'),
    )

    provider = Column(String(50), nullable=False, index=True, comment='MCP provider 名')
    #: 产品侧稳定标识，不随上游工具名变化
    action_key = Column(String(100), nullable=False, comment='动作稳定标识')
    name = Column(String(100), nullable=False, comment='中文动作名')
    summary = Column(Text, nullable=False, default='', comment='一句话说明')
    #: 外层卡片的能力胶囊由此聚合
    capability_group = Column(String(50), nullable=False, comment='能力分组')
    #: 内部能力映射（如「交易对账」），可空
    capability_tag = Column(String(50), nullable=True, comment='内部能力标签')
    #: 上游真实工具名；空 = 尚未采样对齐或该动作不直接对应工具
    tool_name = Column(String(100), nullable=True, comment='上游工具名')
    #: JSON 数组；空 / NULL = 继承服务的 auth_types
    auth_types = Column(Text, nullable=True, comment='该动作允许的认证方式 JSON 数组')
    sort_order = Column(Integer, nullable=False, default=0, comment='动作展示排序')
    enabled = Column(Boolean, nullable=False, default=True, comment='是否上架')
