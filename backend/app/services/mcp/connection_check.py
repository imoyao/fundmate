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
from app.services.mcp.errors import McpBadResponse, McpError, classify_http, classify_payload
from app.services.mcp.oauth_connection_routes import resolve_connection_route
from app.services.mcp.registry import get_provider
from app.services.mcp.token_policy import credential_domains, credential_key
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


def _normalize_tools(tools: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """``tools/list`` 原始条目 → sync_tools / 响应共用的归一化形状。

    inputSchema 原文随采样落库（#3326 教训：参数只信上游 schema）；
    agent 工具桥按 schema 暴露工具，缺失（'{}'）即不暴露。
    """
    return [
        {
            'name': str(tool.get('name') or ''),
            'description': str(tool.get('description') or ''),
            'input_schema': json.dumps(tool.get('inputSchema') or {}, ensure_ascii=False),
        }
        for tool in tools
        if tool.get('name')
    ]


def _check_one(provider: str, user_id: Any) -> Dict[str, Any]:
    """单 provider 的校验：握手 → ``tools/list`` → 归一化工具清单。"""
    provider_obj = get_provider(provider)
    token = resolve_token(provider, DataScope.USER_PRIVATE, user_id=user_id)
    # OAuth 凭据与 API Key 凭据指向不同网关（#3304）：按认证方式选路
    route = resolve_connection_route(provider, credential_auth_type(user_id, provider), token)
    transport: McpTransport = provider_obj.build_transport(_post_factory(provider_obj, token, route))
    # 同包受控复用（见模块 docstring）：握手与请求都走传输层的既有实现
    sid = transport._ensure_session(token)
    resp = transport._post({'jsonrpc': '2.0', 'id': 3, 'method': 'tools/list'}, sid)
    tools = _tools_from_response(resp, provider_obj.name)
    normalized = _normalize_tools(tools)
    return {
        'provider': provider,
        'tool_count': len(normalized),
        'tools': normalized,
    }


def check_connection(provider: str, user_id: Any) -> Dict[str, Any]:
    """校验用户的 provider 连接：握手 → ``tools/list`` → 归一化工具清单。

    **一张卡可能覆盖多个 provider**（``token_policy.CREDENTIAL_ALIAS``）：万得那张卡
    背后是聚合网关 + 股票 / 基金 / 指数三个直连域，每个 vserver 各有一套 ``tools/list``。
    只问聚合网关会拿到 2 个网关工具 ⇒ Agent 白名单里那 16 条采样行永远补不上
    （用户连了却用不了）。故：有分域时逐个校验，``tools`` 取并集、``domains`` 给
    各域各自那份（视图按域落 ``mcp_provider_tools``，采样行必须归到各自的 provider）。

    Raises:
        McpUserTokenMissing: 用户尚未连接（视图层转 422）。
        McpAuthError: 凭据过期 / 上游拒绝（视图层转 502，文案可直接展示）。
        McpError: 其余上游与协议错误（均已脱敏，``user_message`` 可直接展示）。
    """
    domains = credential_domains(credential_key(provider))
    if not domains:
        return _check_one(provider, user_id)
    per_domain: Dict[str, List[Dict[str, Any]]] = {provider: _check_one(provider, user_id)['tools']}
    merged: Dict[str, Dict[str, Any]] = {tool['name']: tool for tool in per_domain[provider]}
    for domain in domains:
        per_domain[domain] = _check_one(domain, user_id)['tools']
        for tool in per_domain[domain]:
            merged.setdefault(tool['name'], tool)
    tools = list(merged.values())
    return {'provider': provider, 'tool_count': len(tools), 'tools': tools, 'domains': per_domain}


# ── 采样目录定期刷新（B2，2026-12-10）────────────────────────────────────

#: 刷新范围与凭据 scope。判据：agent 白名单（``tools_mcp.MCP_TOOLS``）涉及、
#: 且系统级凭据可解析（无需用户在线）。scope 跟随各 provider ``scope_of`` 的登记口径。
#: 万得聚合网关（wind）**不在列**：tools/list 只有 2 个网关工具且无 schema，采样无收益。
CATALOG_REFRESH_PROVIDERS: Dict[str, DataScope] = {
    'qieman': DataScope.PLATFORM_PUBLIC,
    'wind_stock': DataScope.PUBLIC_MARKET,
    'wind_fund': DataScope.PUBLIC_MARKET,
    'wind_index': DataScope.PUBLIC_MARKET,
}


def refresh_catalog(provider_names: Optional[Tuple[str, ...]] = None) -> Dict[str, Dict[str, str]]:
    """刷新 MCP 工具采样目录（tools/list → ``mcp_provider_tools`` 全量对齐）。

    与 :func:`check_connection` 的差别：**系统级凭据、无用户上下文**——由每日调度
    （``SCHEDULER_MCP_CATALOG_*``）或 ``python -m app.tools.mcp_catalog_refresh``
    手动触发，替代「用户去连接页点一次校验」（B1 遗留：存量采样行 schema 为空，
    不重新校验就不装载）。

    逐 provider 独立 try：一个域挂了不影响其余；凭据缺失按 skip 处理（warn，
    不算故障——目录是可选组件）。返回 ``{provider: {'synced': n} | {'skipped': 原因} | {'error': 原因}}``。
    """
    from loguru import logger

    from app.services.mcp.tools_catalog import sync_tools  # 函数级导入：同包初始化序安全

    results: Dict[str, Dict[str, str]] = {}
    for name in provider_names or tuple(CATALOG_REFRESH_PROVIDERS):
        scope = CATALOG_REFRESH_PROVIDERS.get(name)
        if scope is None:
            results[name] = {'error': f'provider {name} 未登记刷新范围（见 CATALOG_REFRESH_PROVIDERS）'}
            continue
        try:
            token = resolve_token(name, scope)
        except McpError as exc:
            logger.warning('[mcp.catalog] {} 凭据不可用，跳过: {}', name, exc.user_message)
            results[name] = {'skipped': exc.user_message}
            continue
        try:
            provider_obj = get_provider(name)
            transport = provider_obj.build_transport(_post_factory(provider_obj, token, None))
            sid = transport._ensure_session(token)
            resp = transport._post({'jsonrpc': '2.0', 'id': 3, 'method': 'tools/list'}, sid)
            tools = _tools_from_response(resp, name)
            results[name] = {'synced': str(sync_tools(name, _normalize_tools(tools)))}
            logger.info('[mcp.catalog] {} 采样刷新完成：{} 个工具', name, results[name]['synced'])
        except McpError as exc:
            logger.warning('[mcp.catalog] {} 刷新失败: {}', name, exc.user_message)
            results[name] = {'error': exc.user_message}
        except Exception as exc:  # noqa: BLE001  单域失败不拖垮其余域
            logger.warning('[mcp.catalog] {} 刷新异常: {}', name, exc)
            results[name] = {'error': f'{type(exc).__name__}: {exc}'}
    return results
