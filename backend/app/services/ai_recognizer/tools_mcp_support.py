# -*- coding: utf-8 -*-
"""MCP 工具桥的**用户 Token 记账**配套（2026-12-18，源 issue #1679）。

三个小函数，读者都只有 ``tools_mcp`` 一处；单独成文件是因为 ``tools_mcp.py`` 是体量
守卫冻结的存量文件（只减不增）。

- :func:`credential_possible` —— 该 provider 是否**有可能**拿到凭据（平台已配 或
  用户可自己连）。工具面是进程级共享缓存（不按用户），故这里只能判「可不可能」：
  用户可连接的服务即使平台没配也要上工具面（用户连了就能用），取不到时由执行器
  给出可照做的引导。
- :func:`user_guidance` —— 用户没连 / 授权失效时给模型的引导（**成功信封**，与
  ``tools_connector`` 同款口径）：用户要的是「去哪连」，不是「分析失败」。
- :func:`internal_ctx_keys` —— 服务端上下文内部键（``user_id`` / ``visible_ledger_ids``），
  它们**不进上游入参**（模型也伪造不了，由 ``apply_server_context`` 权威注入）。
"""

import json
import threading
from typing import Any, Dict, Tuple

from app.services.mcp.connection_check import _post_factory
from app.services.mcp.credentials import is_configured
from app.services.mcp.oauth_connection_routes import resolve_user_route
from app.services.mcp.registry import get_provider
from app.services.mcp.token_policy import card_name, is_user_connectable
from app.services.mcp.transport import McpTransport


def credential_possible(provider: str) -> bool:
    """该 provider 是否有可能拿到凭据（平台已配 或 用户可自己连）。"""
    return is_configured(provider) or is_user_connectable(provider)


def user_guidance(provider: str) -> str:
    """用户没连 / 授权失效时的引导文案（成功信封，叙事轮转述给用户）。"""
    name = card_name(provider)
    return json.dumps(
        {
            'success': False,
            'guidance': f'这项能力需要先连接你自己的{name}账号（使用你自己的额度），请到「数据连接」页连接后再问一次。',
        },
        ensure_ascii=False,
    )


def internal_ctx_keys() -> frozenset:
    """服务端上下文内部键（局部取 ``tools`` 模块，避免 import 环）。"""
    from app.services.ai_recognizer.tools import _INTERNAL_CTX_KEYS

    return frozenset(_INTERNAL_CTX_KEYS)


def strip_internal_ctx(merged: Dict[str, Any]) -> Dict[str, Any]:
    """剔除服务端上下文内部键后的上游入参（内部键不是上游参数）。"""
    internal = internal_ctx_keys()
    return {k: v for k, v in merged.items() if k not in internal}


#: Agent 传输实例缓存：(provider, token, route_fingerprint) -> transport。
#: token 或网关路由（URL + 鉴权头）变化即重建；多 token 并存，避免多用户互相顶掉。
_AGENT_TRANSPORT_CACHE_MAX = 128
_agent_transports: Dict[Tuple[str, str, Tuple], McpTransport] = {}
_agent_transport_lock = threading.Lock()


def _route_key(route) -> Tuple:
    """路由指纹：URL + 请求头（含鉴权头），同 URL 不同认证头也必须区分。"""
    if not route:
        return ()
    url, headers = route
    return (url, tuple(sorted((headers or {}).items())))


def build_agent_transport(provider: str, token: str, user_id: Any = None) -> McpTransport:
    """构造 Agent 工具调用用的传输实例（与 web 校验 / 数据同步同一套选路）。

    连接方式统一从 resolve_user_route 取：OAuth 用户凭据打 partner 网关，
    API Key / 无用户身份走 provider 默认端点。此前 tools_mcp 写死默认端点，把 OAuth
    token 当 API Key 发出去 -> 上游 401「无效的 API Key」，而 web 测试连接正常。
    """
    route = resolve_user_route(provider, user_id, token)
    key = (provider, token, _route_key(route))
    with _agent_transport_lock:
        cached = _agent_transports.get(key)
        if cached is not None:
            return cached
        obj = get_provider(provider)
        transport = obj.build_transport(_post_factory(obj, token, route))
        if len(_agent_transports) >= _AGENT_TRANSPORT_CACHE_MAX:
            _agent_transports.pop(next(iter(_agent_transports)))
        _agent_transports[key] = transport
        return transport


__all__ = [
    'build_agent_transport',
    'credential_possible',
    'internal_ctx_keys',
    'strip_internal_ctx',
    'user_guidance',
]
