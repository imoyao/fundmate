# -*- coding: utf-8 -*-
"""ETF/指数数据 REST 连接器（华泰柏瑞 / 易方达 / 南方 / 华宝）。

为什么单独一层
--------------
四家基金公司开放的都是 REST + 静态 API Key，既不是 MCP JSON-RPC（进不了
``services/mcp`` 的 tools/list 采样链路），也不是扫码连接器（``services/connectors``
的 ``ConnectorAdapter`` 三个抽象方法是设备密钥扫码流程）。故新建这层薄适配器：

- 鉴权形态各异（Bearer / Bearer+header / session cookie / hjAppSecret），封装在各自
  provider 的 ``auth_headers`` / ``login``；
- 凭据路由复用 ``services.mcp.credentials.resolve_token``——有用户身份用用户自己的
  Key，后台 job 无身份用系统 Key，路由单点收敛，不在这里 if/else；
- 能力声明 ``CAPABILITIES`` 是 Agent 工具白名单的唯一真源，只读。

数据归属：公开市场数据（``DataScope.PUBLIC_MARKET``）。用户上下文调用烧用户自己的
额度，后台批量 job 烧系统（平台）额度。
"""

from app.services.etf_connectors.base import (
    EtfConnectorAuthError,
    EtfConnectorError,
    EtfConnectorRateLimitError,
    EtfDataConnector,
)
from app.services.etf_connectors.catalog import etf_catalog_entries
from app.services.etf_connectors.service import (
    CAPABILITIES,
    EtfCapability,
    invoke_etf,
    is_etf_provider,
    provider_names,
    verify_etf,
)

__all__ = [
    'EtfConnectorError',
    'EtfConnectorAuthError',
    'EtfConnectorRateLimitError',
    'EtfDataConnector',
    'EtfCapability',
    'CAPABILITIES',
    'invoke_etf',
    'is_etf_provider',
    'provider_names',
    'verify_etf',
    'etf_catalog_entries',
]
