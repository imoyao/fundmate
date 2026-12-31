# -*- coding: utf-8 -*-
"""见基行事 MCP provider（经理画像 / 分年度业绩 / 换手，平台公开行情）。

## 为什么是系统级而非用户 OAuth

本服务提供的 ``sfg_manager`` 等是**公开行情**（经理画像、分年度收益、换手率），
与 :class:`~app.services.mcp.providers.qieman.QiemanProvider` 的投顾组合同档：
Token 由平台统一持有（``FUNDFOF_MCP_TOKEN``，``sfg_`` 前缀），不占用用户个人额度，
也不进 ``USER_PRIVATE`` 面（2026-12-10 定调：用户 OAuth 私有凭据只用于同步链路落库）。
故 :meth:`SeefundgoProvider.scope_of` 显式覆盖为 ``PLATFORM_PUBLIC``——
基类默认是 ``USER_PRIVATE``，不覆盖会走用户 Token 分支而误报「用户未配 Token」。

## 契约（2026-12-17 MCP 实机实测，勿再猜）

- 端点 ``https://www.fundfof.com/mcp``（streamableHttp，SSE 响应）。
- **握手无 token 也 200，但 tools/call 必须带 ``Bearer sfg_xxx``**——
  无 token 明确回「调用被拒绝：未提供 sfg Token」。故 ``auth_headers`` 在空 token 时
  返回空字典（基类红线），由上层凭据路由确保系统 token 已配置。
- ``sfg_manager`` 入参 ``name``（经理姓名）+ ``inst_name``（**公司简称**，
  全称会 500/422）+ 可选 ``sections`` / ``question``；一次调用返回画像标量 +
  分年度 ``annual_yield`` + 换手序列（sections=performance 时）。
- 出处强制：返回体带 ``_attribution.display_required=true``，展示端必须原样保留
  「数据来源：见基行事MCP（fundfof.com）」（由前端页脚承担，见 design 文档 §5.8）。
"""

from __future__ import annotations

import os
from typing import Dict

from app.services.mcp.base import McpProvider
from app.services.mcp.credentials import DataScope
from app.services.mcp.registry import register_provider

#: 默认端点；``SEE_FUNDO_MCP_URL`` 可覆盖（本地 mock / 网关迁移）。
DEFAULT_BASE_URL = 'https://www.fundfof.com/mcp'


@register_provider
class SeefundgoProvider(McpProvider):
    """见基行事 MCP：经理画像 / 分年度业绩 / 换手（公开行情，系统 Token）。"""

    name = 'seefundgo'
    # streamableHttp 服务用较新的协议版本握手（实测 2024-11-05 可完成 initialize）。
    protocol_version = '2024-11-05'

    def base_url(self) -> str:
        return os.getenv('SEE_FUNDO_MCP_URL') or DEFAULT_BASE_URL

    def auth_headers(self, token: str) -> Dict[str, str]:
        # 空 token 不伪造占位值（基类红线）：宁可让服务端明确拒绝。
        if not token:
            return {}
        return {'Authorization': f'Bearer {token}'}

    def tool_for(self, capability: str) -> str:
        # 静态映射，未知能力抛 KeyError 不猜（§6.3）。
        tools = {
            'manager_profile': 'sfg_manager',
            # 公开 REST 目录里的任意端点均经此通用工具转发，不另起一条直连链路
            'manager_consistency': 'sfg_call_api',
        }
        try:
            return tools[capability]
        except KeyError:
            raise KeyError(f'见基行事 MCP 无能力 {capability!r} 的工具映射') from None

    def scope_of(self, capability: str) -> DataScope:
        # 公开行情，系统级共享 token，不占用户个人额度。
        return DataScope.PLATFORM_PUBLIC


__all__ = ['DEFAULT_BASE_URL', 'SeefundgoProvider']
