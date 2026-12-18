# -*- coding: utf-8 -*-
"""OAuth 用户凭据的校验路由（#3304）。

同一 provider 的两种凭据指向**不同网关**：API Key（``static_token``）走 provider
registry 的平台端点（``x-api-key``，平台公开数据）；浏览器授权（``oauth2``）拿到的
是**用户私有** token，只能打 partner 网关（``Authorization: Bearer``）。provider 的
``base_url`` / ``auth_headers`` 服务于数据面（按 capability 取数），感知不到认证
方式，所以按 provider 在这里单点登记「OAuth 凭据该打哪个端点、带头什么」。

未登记的 OAuth provider 返回 ``None``，回落 provider 默认端点——tzzb 的 OAuth
端点与数据面是同一台主机（同一注册表），行为等价。
"""

from typing import Any, Callable, Dict, Optional, Tuple

#: (端点, 请求头工厂)。headers 只含鉴权与来源伪装，通用头（Accept/UA）由
#: 调用方（connection_check）统一补，避免两处漂移。
Route = Tuple[str, Dict[str, str]]


def _qieman_route(token: str) -> Route:
    """且慢 partner 网关：Bearer + Origin/Referer（且慢网关按来源判 WAF，见
    ``providers/qieman.py`` 的同名处理；partner 端点同族，保持同形状）。"""
    base = 'https://stargate-partner.yingmi.com/mcp/v2/oauth/qieman'
    return (
        base,
        {
            'Authorization': f'Bearer {token}',
            'Origin': base,
            'Referer': base + '/',
        },
    )


_ROUTES: Dict[str, Callable[[str], Route]] = {
    'qieman': _qieman_route,
}


def resolve_connection_route(provider: str, auth_type: Optional[str], token: str) -> Optional[Route]:
    """OAuth 凭据 → (端点, 请求头)；static_token / 未登记返回 ``None`` 走默认。"""
    if auth_type != 'oauth2':
        return None
    factory = _ROUTES.get(provider)
    if factory is None:
        return None
    return factory(token)


def resolve_user_route(provider: str, user_id: Any, token: str) -> Optional[Route]:
    """**一处维护**：按某用户的凭据认证方式解析该 provider 的连接方式。

    连接校验（connection_check）、数据同步（sync_flow）、Agent 工具桥（tools_mcp）
    三条链路都经此函数选网关，保证「MCP/Skill 用什么连接方式，Agent 就用什么」——
    不再由各链路各自读 ``credential_auth_type`` 再选路（曾因 Agent 侧写死默认端点，
    把 OAuth token 当 API Key 打到平台网关而 401「无效的 API Key」，见 2026-12-18 排查）。

    ``user_id`` 为 ``None``（后台调度 / 平台 Token 路径）时 ``credential_auth_type``
    返回 ``None`` ⇒ 回落 provider 默认端点，与改动前逐字一致。
    """
    # 局部导入：user_credentials 依赖本模块所在包，避免 import 期环。
    from app.services.mcp.user_credentials import credential_auth_type

    return resolve_connection_route(provider, credential_auth_type(user_id, provider), token)
