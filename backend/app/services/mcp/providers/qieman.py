# -*- coding: utf-8 -*-
"""且慢（盈米）MCP provider：服务地址、协议常量、工具名映射。

常量从 ``app/services/adapters/qieman_fetcher.py`` 搬到这里（2026-10-21，MCP S1）：
协议与工具名属于「这家服务长什么样」，不是业务取数逻辑。搬运后
``qieman_fetcher`` 仍然再导出同样几个名字，故既有导入点（含测试）不必改 ——
``adapters → mcp`` 是合法方向，``mcp → adapters`` 由守卫 R7 拦截。

数据面归属：且慢的组合持仓 / 概览都是**平台公开**数据（用户只需一个平台 key，
不涉及账户私有数据），故 :meth:`QiemanProvider.scope_of` 显式声明为
``PLATFORM_PUBLIC``；基类默认是 ``USER_PRIVATE``（归属未知时保守，§5.1）。
"""

import os
from typing import Dict

from app.services.mcp.base import McpProvider
from app.services.mcp.credentials import DataScope
from app.services.mcp.registry import register_provider

#: 默认服务地址；``QIEMAN_MCP_URL`` 可覆盖（设计文档 §8 的「本地 mock / 一键切换」预留点，
#: 用环境变量而非库表，避免为了测试把地址写成可被用户改的配置）
QIEMAN_MCP_URL = 'https://stargate.yingmi.com/mcp/v2'
#: 握手协议版本（Streamable HTTP）
QIEMAN_PROTOCOL_VERSION = '2024-11-05'
#: 握手时上报的客户端信息（不含凭据）
QIEMAN_CLIENT_INFO = {'name': 'fundmate', 'version': '1.0.0'}
#: 工具名（静态映射，生产链路不做自然语言检索，见设计文档 §6.3）
QIEMAN_TOOL = 'GetLatestQuotations'  # 市场温度计
QIEMAN_STRATEGY_DETAIL_TOOL = 'GetStrategyDetails'  # 投顾组合概览/风险收益指标
QIEMAN_STRATEGY_COMPOSITION_TOOL = 'BatchGetStrategiesComposition'  # 投顾组合持仓
#: 投顾组合**历史净值序列**（详情页走势图）。一次调用返回成立至今全量日频净值
#: （实测 ZH012926 = 2250 行，2017-07-24 至今），无需分页、也无需按档位传区间——
#: 与「概览只给当日净值」是两件事，别复用 ``GetStrategyDetails``。
#: 2026-12-10 上游把旧名 ``GetPortfolioNavHistory`` 下架，改用 V2；V2 的 ``navDate``
#: 返回毫秒时间戳（由适配器归一成 ``YYYY-MM-DD``），入参仍只需 ``poCode``。
QIEMAN_PORTFOLIO_NAV_TOOL = 'GetPortfolioNavHistoryV2'

#: 能力名 → 工具名（能力名是业务侧的稳定词，工具名可能随上游变化）
_CAPABILITY_TOOLS: Dict[str, str] = {
    'latest_quotations': QIEMAN_TOOL,
    'strategy_details': QIEMAN_STRATEGY_DETAIL_TOOL,
    'strategy_composition': QIEMAN_STRATEGY_COMPOSITION_TOOL,
    'portfolio_nav': QIEMAN_PORTFOLIO_NAV_TOOL,
}


@register_provider
class QiemanProvider(McpProvider):
    """且慢 MCP：市场温度 + 投顾组合持仓 / 概览。"""

    name = 'qieman'
    protocol_version = QIEMAN_PROTOCOL_VERSION
    client_info = QIEMAN_CLIENT_INFO

    def base_url(self) -> str:
        return os.getenv('QIEMAN_MCP_URL') or QIEMAN_MCP_URL

    def auth_headers(self, token: str) -> Dict[str, str]:
        base = self.base_url()
        headers = {
            # 且慢网关按 Origin/Referer 判来源（缺了会被 WAF 拦成非 JSON，见 transport 注释）
            'Origin': base,
            'Referer': base + '/',
        }
        if token:
            headers['x-api-key'] = token
        return headers

    def tool_for(self, capability: str) -> str:
        try:
            return _CAPABILITY_TOOLS[capability]
        except KeyError:
            raise KeyError(f'且慢没有能力 {capability}（已知：{", ".join(sorted(_CAPABILITY_TOOLS))}）') from None

    def scope_of(self, capability: str) -> DataScope:
        """且慢三类能力都是平台公开数据（系统 Token 共享）。

        未登记的能力落到基类默认 ``USER_PRIVATE``：新加能力时若忘了声明，
        后果是「调用抛 McpUserTokenMissing」——**响亮地失败**，而不是悄悄烧系统额度。
        """
        return DataScope.PLATFORM_PUBLIC if capability in _CAPABILITY_TOOLS else DataScope.USER_PRIVATE
