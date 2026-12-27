# -*- coding: utf-8 -*-
"""MCP 连接管理 API（S5c）：列出 / 连接 / 断开。

鉴权：除 OAuth 回调外都需登录，且所有读写都用 ``g.current_user.id`` 隔离，
**不接受请求里传 user_id**——那是跨用户串号的入口。

OAuth 回调是浏览器独立请求，没有 JWT：授权安全性由一次性 state + 浏览器
绑定 cookie 共同保证（见 ``services/mcp/oauth.py``），所以回调路径在
``core.auth.PUBLIC_EXACT`` 里单独放行，其他路径仍走全局门禁。
"""

import os
import re
import secrets
from urllib.parse import urlencode

from apiflask import APIBlueprint
from flask import abort, current_app, g, jsonify, redirect, request
from pydantic import BaseModel, Field, ValidationError

from app.core.validation import parse_body
from app.domains.mcp.connector_views import connector_verify
from app.domains.mcp.schemas import OAuthBeginIn, StaticTokenIn, SyncIn
from app.services.connectors import ConnectorAuthError, ConnectorError, is_connector
from app.services.etf_connectors import EtfConnectorAuthError, EtfConnectorError, is_etf_provider, verify_etf
from app.services.mcp.account_link import list_links, unbind
from app.services.mcp.connection_check import check_connection
from app.services.mcp.errors import McpAuthError, McpError, McpUserTokenMissing
from app.services.mcp.oauth import (
    begin,
    callback,
    callback_param_error,
    provider_config,
    resolve_callback_provider,
    revoke,
    supported_providers,
)
from app.services.mcp.registry import get_provider, provider_names
from app.services.mcp.sync_flow import fetch_accounts
from app.services.mcp.sync_task import dispatch, get_task
from app.services.mcp.tools_catalog import list_tools, sync_tools
from app.services.mcp.upstream_statement import ledger_sync_overview as load_ledger_sync_overview
from app.services.mcp.user_credentials import delete_credential, list_connections, save_static_token
from app.services.research import ima_bridge, ima_client

mcp_bp = APIBlueprint('mcp', __name__, url_prefix='/api/mcp')

# OAuth 浏览器绑定因子：state 只证明「哪次授权」，cookie 证明「哪个浏览器完成」。
BROWSER_COOKIE = 'mcp_oauth_browser'
_BROWSER_TOKEN_RE = re.compile(r'^[A-Za-z0-9_-]{32,64}$')
_BROWSER_COOKIE_PATH = '/api/mcp/oauth'
_BROWSER_COOKIE_MAX_AGE = 30 * 24 * 3600


class CallbackQuery(BaseModel):
    """OAuth 回调参数；provider 由 state 绑定，不从查询参数信任。"""

    state: str = Field(min_length=1, max_length=100)
    code: str = Field(min_length=1, max_length=500)


def _user_id() -> int:
    user = getattr(g, 'current_user', None)
    if user is None:
        abort(401, description='未登录')
    return user.id


def _known_provider(provider: str) -> None:
    """只接受代码登记的服务；未登记的 provider 不能写进凭据表。"""
    if (
        provider not in provider_names()
        and provider not in supported_providers()
        and not is_connector(provider)
        and not is_etf_provider(provider)
        and provider != ima_client.IMA_PROVIDER
    ):
        abort(422, description='不支持的服务')


def _success_redirect(params: dict):
    """授权完成后的前端回跳；只允许站内相对路径，杜绝开放重定向。

    默认路径必须带 ``/#/`` 前缀：本项目路由是 hash 模式（``VITE_ROUTER_HISTORY=hash``），
    普通路径 ``/settings/mcp-connections?...`` 会让 SPA 加载后 hash 为空 → 守卫重定向到
    登录页，用户授权成功却看不到结果。query 放在 hash 段之后，前端 ``useRoute().query``
    才读得到（history 模式部署可用 env 覆盖本默认值）。
    """
    default = '/#/settings/mcp-connections'
    target = (os.getenv('MCP_OAUTH_SUCCESS_REDIRECT') or default).strip()
    if not target.startswith('/') or target.startswith('//'):
        target = default
    return redirect(f'{target}?{urlencode(params)}')


@mcp_bp.get('/connections/')
def list_mcp_connections():
    """当前用户已连接的 MCP 服务（不含任何 token / 密文）。"""
    return jsonify({'data': list_connections(_user_id()), 'message': 'ok'})


@mcp_bp.post('/connections/static/')
def connect_static_token():
    """保存用户自带 API Key（静态凭据型 MCP）。"""
    data = parse_body(StaticTokenIn)
    _known_provider(data.provider)
    if data.provider == ima_client.IMA_PROVIDER:
        try:
            token = ima_bridge.static_token_payload(data.client_id, data.api_key)
        except ima_client.ImaError as exc:
            abort(422, description=exc.message)
    else:
        token = data.api_key
    try:
        save_static_token(_user_id(), data.provider, token)
    except ValueError as exc:
        abort(422, description=str(exc))
    return jsonify({'data': {'provider': data.provider, 'auth_type': 'static_token'}, 'message': 'ok'})


@mcp_bp.delete('/connections/<provider>/')
def disconnect(provider: str):
    """断开连接：删除本用户凭据，并通知上游撤销（失败不阻断）。"""
    _known_provider(provider)
    user_id = _user_id()
    if provider in supported_providers():
        revoke(provider, user_id)
    else:
        delete_credential(user_id, provider)
    return jsonify({'data': {'provider': provider, 'connected': False}, 'message': 'ok'})


@mcp_bp.post('/connections/<provider>/verify/')
def verify_connection(provider: str):
    """校验当前用户与该服务的连接：向上游握手并拉工具清单。

    连接的价值是能调通上游，不是表里有一行凭据 —— 校验把「授权过期」「Key 失效」
    变成用户点一下就看到的明确文案，并把上游工具清单直接展示给用户。
    """
    _known_provider(provider)
    # IMA 不是 MCP 协议服务：走白名单库受控列举校验，不触发 tools/list 握手
    if provider == ima_client.IMA_PROVIDER:
        try:
            result = ima_bridge.verify_connection(_user_id())
        except ima_client.ImaError as exc:
            abort(exc.status_code, description=exc.message)
        return jsonify({'data': result, 'message': 'ok'})
    connector_result = connector_verify(provider, _user_id())
    if connector_result is not None:
        return jsonify({'data': connector_result, 'message': 'ok'})
    if is_etf_provider(provider):
        try:
            result = verify_etf(provider, _user_id())
        except McpUserTokenMissing as exc:
            abort(422, description=exc.user_message)
        except EtfConnectorAuthError as exc:
            abort(400, description=str(exc))
        except EtfConnectorError as exc:
            abort(502, description=str(exc))
        return jsonify({'data': result, 'message': 'ok'})
    try:
        result = check_connection(provider, _user_id())
    except McpUserTokenMissing as exc:
        abort(422, description=exc.user_message)
    except McpAuthError as exc:
        # 凭据过期 / 上游拒绝：4xx 保留后端文案（拦截器只覆盖 5xx 的 message），
        # 「授权已过期，请重新连接」是可操作指引，不能被通用文案吃掉。
        abort(400, description=exc.user_message)
    except McpError as exc:
        # 其余上游失败不是客户端的错：502 保留「这不是你填错了」的语义
        abort(502, description=exc.user_message)
    # 校验成功顺手全量对齐工具目录（S5g）：目录落库失败不该让校验白跑，
    # 但也不能吞掉无声丢数据 —— 记日志、verify 结果照常返回。
    # 一张卡可能覆盖多个 provider（万得：聚合网关 + 三个直连域），每个 vserver 的
    # 采样行必须归到各自的 provider 名下（Agent 工具桥按 provider 匹配采样行）。
    domains = result.pop('domains', None) or {provider: result['tools']}
    for name, tools in domains.items():
        try:
            sync_tools(name, tools)
        except Exception:  # noqa: BLE001  # 目录是旁路缓存，任何库异常都不阻断校验响应
            current_app.logger.exception(f'工具目录落库失败 provider={name}')
    # input_schema 只服务落库（agent 工具桥），不回给前端：71 个 schema 约 100KB 纯冗余
    result['tools'] = [{'name': t['name'], 'description': t['description']} for t in result['tools']]
    return jsonify({'data': result, 'message': 'ok'})


@mcp_bp.get('/connections/<provider>/tools/')
def list_provider_tools(provider: str):
    """返回该服务已采样的工具目录（附 Fund Mate 能力标注，S5g）。

    目录是 provider 级共享缓存：未采样过返回空列表（前端显示「尚未采样」），
    不触发上游调用 —— 采样的唯一入口是 verify。
    """
    _known_provider(provider)
    # 连接器（ttfund）/ ETF 数据连接器没有 McpProvider 子类：目录为空，不调 get_provider
    provider_obj = get_provider(provider) if provider in provider_names() else None
    capabilities = getattr(provider_obj, 'tool_capabilities', {}) if provider_obj else {}
    tools = [
        {**tool, 'capabilities': [capabilities[tool['name']]] if tool['name'] in capabilities else []}
        for tool in list_tools(provider)
    ]
    return jsonify({'data': {'provider': provider, 'tools': tools}, 'message': 'ok'})


def _sync_error_status(exc: McpError) -> int:
    """同步链路的 McpError → HTTP 状态码（与 verify 同一语义：4xx 是用户可自救的）。"""
    if isinstance(exc, McpUserTokenMissing):
        return 422
    if isinstance(exc, McpAuthError):
        return 400
    return 502


@mcp_bp.post('/connections/<provider>/accounts/')
def list_sync_accounts(provider: str):
    """同步向导第一步：拉上游账户清单（promptAccountSelection，按五组归一化）。"""
    _known_provider(provider)
    try:
        result = fetch_accounts(provider, _user_id())
    except ValueError as exc:
        # 选择类错误（不支持账户选择）是客户端可自救的
        abort(422, description=str(exc))
    except ConnectorAuthError as exc:
        abort(400, description=exc.user_message)
    except ConnectorError as exc:
        abort(502, description=exc.user_message)
    except McpError as exc:
        abort(_sync_error_status(exc), description=exc.user_message)
    return jsonify({'data': result, 'message': 'ok'})


@mcp_bp.post('/connections/<provider>/sync/')
def sync_provider_data(provider: str):
    """发起一次对账（异步）：立即返回 202 + 任务快照，取数在后台线程跑。

    为什么异步（2026-11-29 实测）：上游取数 10~35 秒，而前端全局 axios 超时只有
    10 秒 ⇒ 后端成功、前端报「同步失败」，用户重试又与首个请求并发撞唯一键（500）。
    校验（账户类型 / 账本归属）仍在**建任务之前**做，选错立即 422，不必等一轮轮询。

    调用方拿 ``data.task_id`` 轮询 ``GET .../sync/<task_id>/`` 取差异清单。
    **不写账本**（结果里 ``wrote=false``）：上游持仓快照只用来比对，写入必须走流水。
    """
    _known_provider(provider)
    data = parse_body(SyncIn)
    try:
        task = dispatch(
            provider,
            _user_id(),
            [item.model_dump() for item in data.accounts],
            data.ledger_id,
        )
    except ValueError as exc:
        abort(422, description=str(exc))
    return jsonify({'data': task, 'message': 'ok'}), 202


@mcp_bp.get('/connections/<provider>/sync/<int:task_id>/')
def sync_task_status(provider: str, task_id: int):
    """查询同步任务状态（前端轮询）：running / success / error。

    别人的任务一律 404（不返回 403——连「这个 id 存在」都不该泄露）。
    """
    _known_provider(provider)
    task = get_task(_user_id(), provider, task_id)
    if task is None:
        abort(404, description='同步任务不存在')
    return jsonify({'data': task, 'message': 'ok'})


@mcp_bp.get('/connections/<provider>/links/')
def list_provider_links(provider: str):
    """账本绑定列表：哪个上游账户对到哪个本地账本（#3315 阶段②，对账前置）。

    为什么需要独立入口：绑定表只在同步向导里被间接看到（选账户时带一行「已绑定
    XX」），用户想**核对/撤销**一次错误绑定，得先走「同步数据 → 选账户」才看得到，
    而对账本身不会提示「你绑错了」之外的任何信息。对账结果一旦可疑，用户第一件事
    就是来这里看绑定、解绑或换绑。
    """
    _known_provider(provider)
    return jsonify({'data': {'provider': provider, 'links': list_links(_user_id(), provider)}, 'message': 'ok'})


@mcp_bp.delete('/connections/<provider>/links/<group>/<upstream_account_id>/')
def unbind_provider_account(provider: str, group: str, upstream_account_id: str):
    """解除账户绑定（#3315 阶段②）：幂等，不存在也返回 200。"""
    _known_provider(provider)
    unbind(_user_id(), provider, group, upstream_account_id)
    return jsonify({'data': {'unbound': True}, 'message': 'ok'})


@mcp_bp.get('/ledgers/<int:ledger_id>/sync/')
def ledger_sync(ledger_id: int):
    """账本详情页的「数据同步」概况（D140）：绑定、最近一次上游声明、能力矩阵。

    为什么挂在 MCP 而不是 ledgers 域：数据全部来自 ``mcp_account_links`` 与
    ``mcp_sync_audits``（上游声明是审计行的投影，不另建表）以及 provider 能力表，
    ledgers 视图不该为了一个只读概况去依赖 MCP 域；反向依赖（MCP 读 ledger
    名称/归属）已在服务层收口。

    未绑定 → 200 + ``bound=false``（正常空态，页面不渲染区块）；账本不属于当前家庭
    → 404。两者必须分开：把越权伪装成「没绑定」会让用户以为换个账本就能看。
    """
    data = load_ledger_sync_overview(_user_id(), ledger_id)
    if data is None:
        abort(404, description='账户不存在或不属于当前家庭')
    return jsonify({'data': data, 'message': 'ok'})


def _browser_token() -> str:
    """沿用当前浏览器的绑定因子；缺失 / 畸形才换新的（并发发起两个授权也能各自成功）。"""
    existing = request.cookies.get(BROWSER_COOKIE, '')
    return existing if _BROWSER_TOKEN_RE.fullmatch(existing) else secrets.token_urlsafe(32)


def _set_browser_cookie(response, token: str) -> None:
    """HttpOnly 防 XSS 读取；SameSite=Lax 让上游跨站回跳的 top-level GET 带上 cookie。"""
    override = os.getenv('MCP_OAUTH_COOKIE_SECURE')
    secure = (
        override.strip().lower() in ('1', 'true', 'yes', 'on')
        if override is not None
        else request.is_secure or request.headers.get('X-Forwarded-Proto', '').lower() == 'https'
    )
    response.set_cookie(
        BROWSER_COOKIE,
        token,
        max_age=_BROWSER_COOKIE_MAX_AGE,
        httponly=True,
        secure=secure,
        samesite='Lax',
        path=_BROWSER_COOKIE_PATH,
    )


@mcp_bp.post('/oauth/begin/')
def begin_oauth():
    """发起浏览器授权：返回授权 URL，前端直接跳转。

    ``Origin`` 是浏览器的真实访问地址（vite 代理会改写 Host，但不改 Origin）：
    回调地址必须与它同源，否则跨源回跳时绑定 Cookie 会被丢掉。
    """
    data = parse_body(OAuthBeginIn)
    if data.provider not in supported_providers():
        abort(422, description='该服务不支持浏览器授权')
    existing = request.cookies.get(BROWSER_COOKIE, '')
    token = _browser_token()
    origin = (request.headers.get('Origin') or '').strip()
    try:
        result = begin(data.provider, _user_id(), browser_token=token, origin=origin)
    except McpError as exc:
        # 回调白名单不匹配这类失败必须当场说清楚（此前会冒成 500 或静默跳转）
        abort(400, description=exc.user_message)
    response = jsonify({'data': result, 'message': 'ok'})
    if token != existing:
        _set_browser_cookie(response, token)
    return response


@mcp_bp.get('/oauth/callback/')
def oauth_callback():
    """OAuth 回调：免登录，凭一次性 state + 浏览器绑定 cookie 认领用户并落库。"""
    host = request.host_url.rstrip('/')
    try:
        query = CallbackQuery.model_validate(dict(request.args))
        # provider 只信 state 行（回调 URL 用户可控，按参数选 provider = 让人指定用哪家 client）
        provider = resolve_callback_provider(query.state, request.args, host)
        provider_config(provider)
        callback(
            provider,
            query.state,
            query.code,
            browser_token=request.cookies.get(BROWSER_COOKIE, ''),
            # 只进日志：排查时肉眼比对「发起地址 vs 回调地址」是否同源
            callback_host=host,
        )
    # ValidationError 必须排在 ValueError 之前：pydantic v2 的 ValidationError 是 ValueError 子类
    except ValidationError:
        abort(400, description=callback_param_error(request.args, host))
    except McpError as exc:
        abort(400, description=exc.user_message)
    except ValueError:
        abort(400, description='授权服务未登记')

    return _success_redirect({'mcp_connected': '1', 'provider': provider})
