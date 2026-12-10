# -*- coding: utf-8 -*-
"""连接校验（S5f）：拿用户凭据向上游握手 + 拉工具清单，回答「连上之后能干什么」。

凭据存进表里只是状态，**能调通上游并报出它的工具清单**才是连接的价值：
- 授权过期 / Key 失效在用户点校验的那一刻暴露成明确文案，而不是等业务调用时炸；
- 工具清单直接展示给用户 —— 上游有什么能力（账户 / 持仓 / 流水…）一目了然，
  也是后续能力登记（``providers/*.py`` 的 ``_CAPABILITY_TOOLS``）的采样入口。

握手 / 会话复用 / 失效重握的唯一实现在 :class:`McpTransport`（本模块**不复刻**），
这里只通过它的两个内部钩子取会话与发请求 —— 同包内受控复用，绕开会把基线顶破的
公开 API 扩面；解析层（SSE / JSON-RPC error）用最简实现，校验场景容忍窄覆盖。
"""

import json
from typing import Any, Dict, List, Optional, Tuple

import requests

from app.core.constants import DEFAULT_REQUEST_TIMEOUT, USER_AGENT
from app.services.mcp.credentials import DataScope, resolve_token
from app.services.mcp.errors import McpBadResponse, classify_http, classify_payload
from app.services.mcp.oauth_connection_routes import resolve_connection_route
from app.services.mcp.registry import get_provider
from app.services.mcp.transport import McpTransport, _response_text, _sse_payloads
from app.services.mcp.user_credentials import credential_auth_type

#: 校验用的能力名：不在任何 provider 的映射里，``scope_of`` 落基类默认 ``USER_PRIVATE``
#: ⇒ ``resolve_token`` 走用户分支 —— 校验的语义就是「**用户自己的**凭据能不能调通」。
_CHECK_CAPABILITY = 'connection_check'


def _post_factory(provider: Any, token: str, route: Optional[Tuple[str, Dict[str, str]]] = None):
    """构造传输层的 ``post`` 回调（HTTP 细节；与 wind 系适配器同形状）。

    ``route`` 是 OAuth 凭据的专用端点与鉴权头（:mod:`oauth_connection_routes`）；
    ``None`` = provider 默认端点 + 默认鉴权头（API Key / 未登记 OAuth 路由）。
    """
    session = requests.Session()
    if route is None:
        url = provider.base_url()
        auth_headers = provider.auth_headers(token)
    else:
        url, auth_headers = route

    def post(payload: dict, sid: Optional[str]) -> requests.Response:
        headers: Dict[str, str] = {
            **auth_headers,
            'Accept': 'application/json, text/event-stream',
            'Content-Type': 'application/json',
            'User-Agent': USER_AGENT,
        }
        if sid:
            headers['Mcp-Session-Id'] = sid
        return session.post(url, json=payload, headers=headers, timeout=DEFAULT_REQUEST_TIMEOUT)

    return post


def _tools_from_response(resp: requests.Response, provider_name: str) -> List[Dict[str, Any]]:
    """``tools/list`` 响应 → 工具数组；HTTP / 协议错误按既有分类上抛。

    两个实测坑（2026-12-03，金牛网关），都让本函数**一律**报「不是可解析的 SSE 帧」：

    1. **不能用 ``resp.text``**：``text/event-stream`` 不带 ``charset`` ⇒ requests 按
       RFC 2616 猜成 ISO-8859-1 ⇒ 中文全乱码，且 UTF-8 续字节 ``0x85``（U+0085）被
       ``str.splitlines()`` 当成换行，把一行 JSON 在汉字中间折断。故一律走
       :func:`transport._response_text` 自己按 UTF-8 解码。
    2. **分帧不能用 ``split('\\n\\n')``**：上游用 ``\\r\\n\\r\\n`` 分帧，旧写法切不开，
       整个 body 被当成一帧；多事件（如 ping + result）时还会只取第一个 ``data:`` 行。
       分帧交给 :func:`transport._sse_payloads`（它同时兜住硬折行与「每个 data 行各是
       一条消息」两种现实写法）。

    校验场景容忍窄覆盖，但**不允许**在解析层静默返回空清单 —— 空清单会被上层读成
    「这个上游没有工具」，而真因是解析失败。
    """
    if resp.status_code != 200:
        raise classify_http(resp.status_code, _response_text(resp)[:200], provider=provider_name)
    content_type = (resp.headers.get('content-type') or '').lower()
    body = _response_text(resp)
    candidates = _sse_payloads(body) if 'text/event-stream' in content_type else [body]
    for payload in candidates:
        try:
            msg = json.loads(payload)
        except ValueError:
            continue
        if not isinstance(msg, dict):
            continue
        if 'error' in msg:
            raise classify_payload(msg['error'], provider=provider_name)
        tools = msg.get('result', {}).get('tools')
        if isinstance(tools, list):
            return tools
    raise McpBadResponse('上游工具清单响应不是可解析的 SSE 帧', provider=provider_name)


def check_connection(provider: str, user_id: Any) -> Dict[str, Any]:
    """校验用户的 provider 连接：握手 → ``tools/list`` → 归一化工具清单。

    Raises:
        McpUserTokenMissing: 用户尚未连接（视图层转 422）。
        McpAuthError: 凭据过期 / 上游拒绝（视图层转 502，文案可直接展示）。
        McpError: 其余上游与协议错误（均已脱敏，``user_message`` 可直接展示）。
    """
    provider_obj = get_provider(provider)
    token = resolve_token(provider, DataScope.USER_PRIVATE, user_id=user_id)
    # OAuth 凭据与 API Key 凭据指向不同网关（#3304）：按认证方式选路
    route = resolve_connection_route(provider, credential_auth_type(user_id, provider), token)
    transport: McpTransport = provider_obj.build_transport(_post_factory(provider_obj, token, route))
    # 同包受控复用（见模块 docstring）：握手与请求都走传输层的既有实现
    sid = transport._ensure_session(token)
    resp = transport._post({'jsonrpc': '2.0', 'id': 3, 'method': 'tools/list'}, sid)
    tools = _tools_from_response(resp, provider_obj.name)
    normalized = [
        {
            'name': str(tool.get('name') or ''),
            'description': str(tool.get('description') or ''),
            # inputSchema 原文随采样落库（#3326 教训：参数只信上游 schema）；
            # agent 工具桥按 schema 暴露工具，缺失（'{}'）即不暴露。
            'input_schema': json.dumps(tool.get('inputSchema') or {}, ensure_ascii=False),
        }
        for tool in tools
        if tool.get('name')
    ]
    return {
        'provider': provider,
        'tool_count': len(normalized),
        'tools': normalized,
    }
