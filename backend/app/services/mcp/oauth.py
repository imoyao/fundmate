# -*- coding: utf-8 -*-
"""MCP 浏览器授权编排（S5b）：DCR / PKCE / state / 回调 / 刷新 / 撤销。

设计文档 ``docs/dev/mcp-connection-management.md`` §3。本模块只负责**拿 token**，
拿到之后交给 ``user_credentials.save_oauth_token`` 加密落库；它不感知 API Key 型
连接，也不碰传输层。

三条安全约束：

1. **回调不携带 JWT**：``state`` 必须随机、绑定 user_id、5 分钟过期、一次性
   消费（落库，非内存）；但 state 只能证明「哪次授权」，不能证明「谁完成了
   这次授权」，所以还要绑定发起浏览器的随机因子（见 ``browser_binding_hash``）；
2. **PKCE verifier 加密存库**：只在 token 交换时解密，绝不进日志；
3. **不回显上游报文**：token 端点可能把 token 塞进错误体，这里只记 HTTP 状态，
   异常文案固定为中文人话（沿用 ``McpError`` 的脱敏纪律）。

provider 地址是**代码常量**，不接受调用方传 URL（SSRF 红线）。DCR 的 client_id
落库持久化（``mcp_oauth_clients``）：refresh_token 绑定注册时的 client_id，
重启后必须复用同一 id，否则存量用户的刷新全部失效。
"""

import hashlib
import os
import secrets
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, Iterator, Mapping, Optional, Tuple
from urllib.parse import urlsplit

import requests
from loguru import logger
from sqlalchemy import and_

from app.core.db_factory import user_session_factory
from app.core.time_utils import now_shanghai
from app.models.mcp_oauth_state import McpOAuthState
from app.services.mcp.errors import McpAuthError, McpUserTokenMissing, sanitize
from app.services.mcp.oauth_client_store import read_client_id, save_client_id
from app.services.mcp.user_credentials import (
    DEFAULT_STATE_TTL,
    decrypt_payload,
    delete_credential,
    encrypt_payload,
    load_credential,
    pkce_pair,
    save_oauth_token,
    validate_token_endpoint,
)

#: 浏览器跳转型 provider 的固定登记（无 url 入参，防 SSRF）。
#: 新增一家服务必须在这里补一段常量，不接受用户在界面上填地址。
#: 候选回调地址的默认值（仅在本机起服务、且没配 env 时兜底）
DEFAULT_REDIRECT_URI = 'http://127.0.0.1:5000/api/mcp/oauth/callback/'


def _origin_of(url: str) -> str:
    """取 URL 的 ``scheme://host[:port]``（scheme 与 host 小写，路径/查询丢弃）。

    用途只有一个：判断「回调地址」与「用户当前访问地址」是否**同源**。
    同源是 Cookie 能被带上的充要条件（Cookie 不隔离端口，但隔离 host）。
    """
    parts = urlsplit((url or '').strip())
    if not parts.scheme or not parts.hostname:
        return ''
    host = parts.hostname.lower()
    port = parts.port
    if port and not ((parts.scheme == 'http' and port == 80) or (parts.scheme == 'https' and port == 443)):
        return f'{parts.scheme.lower()}://{host}:{port}'
    return f'{parts.scheme.lower()}://{host}'


@dataclass(frozen=True)
class OAuthProviderConfig:
    name: str
    authorization_endpoint: str
    token_endpoint: str
    registration_endpoint: str
    revocation_endpoint: Optional[str]
    scope: str = 'tools.read'
    #: RFC 9728 发现的受保护资源标识符（RFC 8707 的 resource 参数值）。
    #: 为空表示上游不强制资源指示，请求里就不带该参数。
    resource: Optional[str] = None

    def redirect_uris(self) -> Tuple[str, ...]:
        """回调地址**候选列表**（按顺序，去重）。

        为什么是列表而不是单值（2026-12-10 真机事故）：回调地址写死一个
        host/port 时，用户从另一个 host 访问（``localhost:8848`` vs
        ``127.0.0.1:8000``）就会在回调时丢掉浏览器绑定 Cookie —— 绑定校验
        必然失败，而用户看到的是「授权已失效」，重连多少次都一样。
        带上当前访问地址的同源候选，就能让「回调落在用户访问的那个源」。
        """
        many = (os.getenv('MCP_OAUTH_REDIRECT_URIS') or '').strip()
        if many:
            items = [item.strip() for item in many.split(',') if item.strip()]
            if items:
                return tuple(dict.fromkeys(items))
        single = (os.getenv('MCP_OAUTH_REDIRECT_URI') or '').strip()
        return (single or DEFAULT_REDIRECT_URI,)

    def redirect_uri(self) -> str:
        """候选列表的第一条（兼容旧调用：DCR 之外的默认回调地址）。"""
        return self.redirect_uris()[0]


def pick_redirect_uri(config: OAuthProviderConfig, origin: str = '') -> str:
    """按当前访问地址挑一条**同源**候选；挑不到就响亮拒绝，不回落第一条。

    为什么不能回落：回落等于明知 Cookie 带不上还继续跳授权页，用户会走完
    整个授权流程再吃一个看不懂的 400——把失败推迟到最贵的时刻。
    """
    candidates = config.redirect_uris()
    if not origin:
        return candidates[0]
    want = _origin_of(origin)
    for candidate in candidates:
        if _origin_of(candidate) == want:
            return candidate
    raise McpAuthError(
        f'当前访问地址 {want or origin} 不在回调白名单内',
        provider='oauth',
        message=(
            f'当前访问地址（{origin}）不在 OAuth 回调白名单内，无法完成授权。'
            f'请用已登记的地址访问，或在 MCP_OAUTH_REDIRECT_URIS 里补上该地址后重启：'
            f'{"、".join(candidates)}'
        ),
    )


PROVIDERS: Dict[str, OAuthProviderConfig] = {
    'tzzb': OAuthProviderConfig(
        name='tzzb',
        authorization_endpoint='https://tzzb.10jqka.com.cn/oauth2/authorize',
        token_endpoint='https://tzzb.10jqka.com.cn/oauth2/token',
        registration_endpoint='https://tzzb.10jqka.com.cn/oauth2/register',
        revocation_endpoint='https://tzzb.10jqka.com.cn/oauth2/revoke',
    ),
    # 盈米 partner 网关（#3304）：四端点实测自 /.well-known/openid-configuration，
    # DCR 实测可注册（token_endpoint_auth_method=none），DPoP/PAR 均 False。
    # scope 取保护资源元数据声明的 oapqieman:level1（最小权限），offline_access
    # 换取 refresh_token——上游 refresh 是否可用待真实授权后验证（tzzb 是
    # invalid_grant，不能想当然）。
    # RFC 9728 资源发现：GET /.well-known/oauth-protected-resource/mcp/v2/oauth/qieman
    # → {"resource": "https://stargate-partner.yingmi.com/mcp/v2/oauth/qieman"}。
    # 该网关强制 RFC 8707：authorize 不带 resource 直接 invalid_target。
    'qieman': OAuthProviderConfig(
        name='qieman',
        authorization_endpoint='https://stargate-partner.yingmi.com/oauth/authorize',
        token_endpoint='https://stargate-partner.yingmi.com/oauth/token',
        registration_endpoint='https://stargate-partner.yingmi.com/oauth/register',
        revocation_endpoint='https://stargate-partner.yingmi.com/oauth/revoke',
        scope='oapqieman:level1 offline_access',
        resource='https://stargate-partner.yingmi.com/mcp/v2/oauth/qieman',
    ),
}


def supported_providers() -> Tuple[str, ...]:
    """可由浏览器授权连接的 provider（管理页只列这些）。"""
    return tuple(sorted(PROVIDERS))


def provider_config(provider: str) -> OAuthProviderConfig:
    """取 provider 配置；未登记直接抛错，不猜地址。"""
    try:
        return PROVIDERS[provider]
    except KeyError:
        raise ValueError(f'provider {provider!r} 不支持浏览器授权') from None


def _resource_param(config: OAuthProviderConfig) -> Dict[str, str]:
    """RFC 8707 资源指示：authorize 与 token 请求必须指向同一资源。

    值来自上面的 RFC 9728 发现结果，不接受调用方传参（防 SSRF / 越权指定
    audience）。DCR 不属于 RFC 8707 登记的参数位置，注册请求不带。
    """
    return {'resource': config.resource} if config.resource else {}


#: RFC 6749 的 ``error`` 码 → 用户能看懂的真因（2026-12-10：此前一律压成「授权已失效」）
_UPSTREAM_ERROR_TEXT: Dict[str, str] = {
    'invalid_grant': '授权码或刷新令牌已被使用 / 已过期',
    'invalid_client': '客户端注册信息失效（client_id 与注册时不一致）',
    'unauthorized_client': '该客户端无权使用此授权方式',
    'invalid_request': '授权请求参数不合法（常见原因：redirect_uri 与注册时不一致）',
    'invalid_target': '资源参数被上游拒绝',
    'unsupported_grant_type': '上游不支持该授权方式',
}


def _upstream_error(response: Any) -> Tuple[str, str]:
    """从上游错误体里**只**取 ``error`` / ``error_description``（RFC 6749 §5.2）。

    不整体回显响应体：token 端点可能把 token 塞进错误 JSON（``_http_post``
    的注释里那条红线）。这两个字段是上游给人看的，不含凭据。
    """
    try:
        payload = response.json()
    except ValueError:
        return '', ''
    if not isinstance(payload, dict):
        return '', ''
    code = payload.get('error') or payload.get('error_code') or ''
    desc = payload.get('error_description') or payload.get('message') or ''
    return str(code)[:60], sanitize(desc, 160)


def _auth_error_message(code: str, status: int) -> str:
    """把上游错误码翻成「用户该做什么」，真因随文案一起给出。"""
    if status >= 500:
        return f'授权服务暂时不可用（HTTP {status}），请稍后重试'
    reason = _UPSTREAM_ERROR_TEXT.get(code)
    if reason:
        return f'{reason}，请重新发起授权（{code}）'
    if code:
        return f'授权服务拒绝了本次请求：{code}，请重新发起授权'
    return f'授权服务拒绝了本次请求（HTTP {status}），请重新发起授权'


def _http_post(url: str, data: Dict[str, Any], as_json: bool = False) -> Dict[str, Any]:
    """唯一的上游 POST 出口（测试在这里打桩，不 mock requests 全局）。

    所有 endpoint 都先经 :func:`validate_token_endpoint` 校验过白名单域名。
    编码由端点协议决定，不能一刀切：DCR 按 RFC 7591 要求 **JSON body**，
    token 端点按 RFC 6749 §4.1.3 必须 **form 编码**——用错编码上游就 400。

    失败时**必须把真因带出来**：此前只记状态码、文案一律「授权已失效」，
    结果 `invalid_grant` / `invalid_client` / `redirect_uri 不一致` 在界面上
    长得一模一样，用户无法自救（2026-12-10 事故）。响应体仍然整体回显，
    只取 RFC 6749 的两个错误字段。
    """
    body = {'json': data} if as_json else {'data': data}
    response = requests.post(url, timeout=15, **body)
    if response.status_code >= 400:
        code, desc = _upstream_error(response)
        endpoint = url.rsplit('/', 1)[-1]
        logger.warning(f'MCP OAuth 上游返回 {response.status_code}（{endpoint}）error={code or "-"} desc={desc or "-"}')
        raise McpAuthError(
            f'{code}: {desc}' if (code or desc) else '',
            provider='oauth',
            http_status=response.status_code,
            message=_auth_error_message(code, response.status_code),
        )
    try:
        payload = response.json()
    except ValueError:
        raise McpAuthError(
            f'响应不是 JSON（HTTP {response.status_code}）',
            provider='oauth',
            http_status=response.status_code,
            message=f'授权服务返回了非 JSON 响应（HTTP {response.status_code}），请稍后重试',
        ) from None
    if not isinstance(payload, dict):
        raise McpAuthError(
            f'响应不是 JSON 对象（HTTP {response.status_code}）',
            provider='oauth',
            http_status=response.status_code,
            message=f'授权服务返回格式异常（HTTP {response.status_code}），请稍后重试',
        )
    return payload


def client_id_for(config: OAuthProviderConfig) -> str:
    """client_id 的真相源：env 预置 > 库（上次注册结果）> DCR 注册并落库。

    为什么必须持久化：``refresh_token`` 绑定注册时的 client_id（``none``
    客户端刷新必须携带原 id）——重启后换新 id 会让存量 refresh_token
    全部失效，等价于每次发版强制全体用户重连。存取细节在
    :mod:`app.services.mcp.oauth_client_store`（唯一约束兜并发注册）。
    """
    preset = (os.getenv(f'MCP_{config.name.upper()}_CLIENT_ID') or '').strip()
    if preset:
        return preset
    stored = read_client_id(config.name)
    if stored:
        return stored
    payload = _http_post(
        config.registration_endpoint,
        {
            # 全量候选一次注册：DCR 之后新增地址要么重注册（清 mcp_oauth_clients
            # 那一行），要么上游按 redirect_uri 不一致拒绝换 token。
            'redirect_uris': list(config.redirect_uris()),
            'client_name': '多多贝投资账本',
            'grant_types': ['authorization_code', 'refresh_token'],
            'response_types': ['code'],
            'token_endpoint_auth_method': 'none',
        },
        as_json=True,
    )
    client_id = payload.get('client_id')
    if not isinstance(client_id, str) or not client_id:
        raise McpAuthError(
            'DCR 响应里没有 client_id',
            provider='oauth',
            message='授权服务未返回 client_id（动态注册未完成），请稍后重试',
        )
    return save_client_id(config.name, client_id)


@contextmanager
def _write_session() -> Iterator[Any]:
    """授权编排的写会话：**独立短事务，写完立即提交**，不并入请求级事务。

    state 消费 / 凭据落库若挂到 teardown 才提交，会带来两个实际后果（2026-11-29
    真机事故）：
    1. 写锁在 ``flush`` 那一刻就被拿住并持有到响应结束（dev 单库时整个 verify 期间
       另开连接的写入都会被堵满 30s timeout，见 ``user_credentials._session_for_write``）；
    2. 回调里「消费 state → 换 token」之间横着一次上游调用，期间 state 仍是对其它请求
       可见的未使用态，消费不是原子的。

    自带事务边界后，锁只覆盖单次写（毫秒），消费与凭据写都即时可见。
    """
    db = user_session_factory()()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _now_naive() -> datetime:
    return now_shanghai().replace(tzinfo=None)


def browser_binding_hash(browser_token: str) -> str:
    """把浏览器绑定因子折成定长哈希；cookie 原文不进库、不进日志。"""
    return hashlib.blake2s(browser_token.encode('utf-8'), digest_size=16).hexdigest()


def begin(
    provider: str,
    user_id: int,
    browser_token: Optional[str] = None,
    origin: str = '',
) -> Dict[str, Any]:
    """发起授权：DCR → PKCE → 落 state → 返回浏览器授权 URL。

    ``state`` 与 verifier 分离保存：URL 里只有 state，verifier 加密落库，
    回调时再取出来换 token（PKCE 的关键就是 verifier 只在本机出现过）。

    ``browser_token`` 是 HTTP 入口下发的 HttpOnly cookie 值。它被折成哈希后
    与 verifier 一起加密落库；回调必须用同一浏览器的 cookie 比对才能消费 state。
    服务直调（测试 / 内部编排）不传则不产生绑定，HTTP 入口必须传。

    ``origin`` 是用户**当前访问地址**（浏览器 ``Origin``）。回调地址必须与它
    同源，否则跨源回跳时 HttpOnly cookie 不会随请求发出，绑定校验必然失败
    （2026-12-10 事故：前端 8848 / 回调写死 8000）。选定值写进 state，回调换
    token 时复用它——保证 authorize 与 token 两处 redirect_uri 逐字节一致。
    """
    config = provider_config(provider)
    validate_token_endpoint(config.token_endpoint, provider)
    client_id = client_id_for(config)
    redirect_uri = pick_redirect_uri(config, origin)
    verifier, challenge = pkce_pair()
    state = secrets.token_urlsafe(32)
    expires_at = _now_naive() + DEFAULT_STATE_TTL
    payload: Dict[str, str] = {'verifier': verifier, 'redirect_uri': redirect_uri}
    if browser_token:
        payload['browser_hash'] = browser_binding_hash(browser_token)

    with _write_session() as db:
        db.add(
            McpOAuthState(
                state=state,
                user_id=user_id,
                provider=provider,
                verifier_cipher=encrypt_payload(payload, current_version()),
                key_version=current_version(),
                expires_at=expires_at,
            )
        )
        db.flush()

    from urllib.parse import urlencode

    query = urlencode(
        {
            'response_type': 'code',
            'client_id': client_id,
            'redirect_uri': redirect_uri,
            'scope': config.scope,
            'state': state,
            'code_challenge': challenge,
            'code_challenge_method': 'S256',
            **_resource_param(config),
        }
    )
    return {
        'authorization_url': f'{config.authorization_endpoint}?{query}',
        'state': state,
        'expires_in': int(DEFAULT_STATE_TTL.total_seconds()),
    }


def current_version() -> int:
    """复用凭据模块的密钥版本（state 与凭据共用一套密钥，少一处配置）。"""
    from app.services.mcp.user_credentials import current_key_version

    return current_key_version()


def _consume_state(
    provider: str,
    state: str,
    browser_token: Optional[str] = None,
    callback_host: str = '',
) -> Tuple[int, str, str]:
    """原子消费 state：条件 UPDATE 保证并发下只有一个请求能成功。

    浏览器绑定必须在 UPDATE **之前**校验：不匹配就直接拒绝，不能把 state 烧掉，
    否则攻击者拿别人的 state 乱点一次就能让真正发起者的回调失效。

    每个失败分支都留一条 warning：此前只回一句「授权已失效」，线上排查只能
    反查数据库才知道卡在哪一步（2026-12-10 事故）。``callback_host`` 只进日志，
    用来肉眼比对「发起地址 vs 回调地址」是否同源。

    Returns:
        ``(user_id, verifier, redirect_uri)``；redirect_uri 是发起时选定的那条，
        换 token 必须原样带回（RFC 6749 §4.1.3 要求与 authorize 时一致）。
    """
    prefix = (state or '')[:8]
    if not state or len(state) > 100:
        logger.warning(f'MCP OAuth state 形态非法 provider={provider} state={prefix!r}')
        raise McpAuthError(
            '授权回调缺少有效的 state',
            provider='oauth',
            message='授权回调参数不完整（缺少 state），请重新发起连接',
        )
    with _write_session() as db:
        row = (
            db.query(McpOAuthState)
            .filter(
                and_(
                    McpOAuthState.state == state,
                    McpOAuthState.provider == provider,
                    McpOAuthState.used_at.is_(None),
                )
            )
            .first()
        )
        if row is None:
            logger.warning(f'MCP OAuth state 不存在或已消费 provider={provider} state={prefix}')
            raise McpAuthError(
                'state 不存在或已被使用',
                provider='oauth',
                message='授权链接已失效（已使用过或已过期清理），请重新发起连接',
            )
        if row.expires_at <= _now_naive():
            logger.warning(f'MCP OAuth state 已超时 provider={provider} state={prefix} expires_at={row.expires_at}')
            raise McpAuthError(
                f'state 已超时（expires_at={row.expires_at}）',
                provider='oauth',
                message='授权链接已超过 5 分钟有效期，请重新发起连接',
            )
        payload = decrypt_payload(row.verifier_cipher, row.key_version)
        verifier = payload.get('verifier')
        if not verifier:
            logger.warning(f'MCP OAuth state 数据缺 verifier provider={provider} state={prefix}')
            raise McpAuthError(
                'state 密文里没有 verifier',
                provider='oauth',
                message='授权状态数据异常（缺少 PKCE 校验串），请重新发起连接',
            )
        browser_hash = payload.get('browser_hash')
        if browser_hash is not None and (
            not browser_token or not secrets.compare_digest(str(browser_hash), browser_binding_hash(browser_token))
        ):
            # 两种形态分开报：没带 Cookie（跨源/换浏览器）与值不一致（换了浏览器）
            # 修法不同，文案不能合并成一句。
            logger.warning(
                f'MCP OAuth 浏览器绑定不匹配 provider={provider} state={prefix} '
                f'has_cookie={bool(browser_token)} callback_host={callback_host or "-"}'
            )
            message = (
                '授权回调没有携带浏览器标识 Cookie：通常是「发起授权」与「回调」的访问地址不同源'
                '（例如从 localhost 发起、回调落在 127.0.0.1）。请用同一个地址重新发起连接'
                if not browser_token
                else '授权回调的浏览器标识与发起时不一致（换了浏览器或隐身窗口），请重新发起连接'
            )
            raise McpAuthError('浏览器绑定因子不匹配', provider='oauth', message=message)
        updated = (
            db.query(McpOAuthState)
            .filter(
                and_(
                    McpOAuthState.state == state,
                    McpOAuthState.provider == provider,
                    McpOAuthState.used_at.is_(None),
                )
            )
            .update({'used_at': _now_naive()}, synchronize_session=False)
        )
        if not updated:
            logger.warning(f'MCP OAuth state 并发消费失败 provider={provider} state={prefix}')
            raise McpAuthError(
                'state 已被并发请求消费',
                provider='oauth',
                message='授权链接已被使用（另一个请求先完成），请重新发起连接',
            )
        return row.user_id, verifier, str(payload.get('redirect_uri') or '')


def provider_for_state(state: str) -> Optional[str]:
    """回调反查 provider：上游只回 state/code，provider 在发起时绑进了 state 行。

    为什么不能猜（``supported_providers()[0]``）：排序随登记顺序漂移，两家以上
    OAuth provider 后必然拿别的服务的 state 来消费——这是双 provider 化（#3304）
    时在测试网里现形的存量缺陷，修法就是「provider 只信 state 行」。
    """
    if not state or len(state) > 100:
        return None
    with _write_session() as db:
        row = (
            db.query(McpOAuthState.provider)
            .filter(
                and_(
                    McpOAuthState.state == state,
                    McpOAuthState.used_at.is_(None),
                )
            )
            .first()
        )
        return row[0] if row else None


def callback_param_error(args: Mapping[str, str], host: str = '') -> str:
    """回调入参校验失败：留痕 + 返回给用户看的文案（视图只负责 abort）。

    两种来源必须能分开：上游没把 code 带回来（授权流程中断）与用户手改 URL。
    此前共用一个不带日志的 400，事后无法区分（2026-12-10 事故）。
    """
    logger.warning(
        f'MCP OAuth 回调参数不完整 host={host or "-"} '
        f'has_state={bool(args.get("state"))} has_code={bool(args.get("code"))}'
    )
    return '授权回调参数不完整（缺少 state 或 code），请重新发起连接'


def resolve_callback_provider(state: str, args: Mapping[str, str], host: str = '') -> str:
    """回调认领 provider：查不到就留痕并抛 ``McpAuthError``。

    provider 只信发起时绑定的 state 行——回调 URL 用户可控，按查询参数选
    provider 等于让人指定「用哪家的 client 去消费这个 state」（#3304 起有两家）。
    ``args`` 里的 provider 仅进日志做对照，便于判断「是参数给错了还是 state 没了」。
    """
    explicit = str(args.get('provider') or '')
    provider = explicit or provider_for_state(state)
    if provider:
        return provider
    logger.warning(
        f'MCP OAuth 回调 state 反查不到 provider state={(state or "")[:8]} '
        f'host={host or "-"} explicit_provider={explicit or "-"}'
    )
    raise McpAuthError(
        'state 反查不到 provider',
        provider='oauth',
        message='授权链接已失效（state 已使用或已过期），请重新发起连接',
    )


def callback(
    provider: str,
    state: str,
    code: str,
    browser_token: Optional[str] = None,
    callback_host: str = '',
) -> int:
    """授权回调：校验 state + 浏览器绑定 → code 换 token → 加密入库；返回所属 user_id。

    ``redirect_uri`` 取 state 行里存下的那一条，不用「当前配置」重算：
    配置改动后重算会让 token 请求与 authorize 时的值不一致，上游直接
    ``invalid_grant``（RFC 6749 §4.1.3 要求两处一致）。
    """
    config = provider_config(provider)
    if not code:
        raise McpAuthError(
            '回调未携带 code',
            provider='oauth',
            message='授权未完成（回调缺少 code），请重新发起连接',
        )
    user_id, verifier, redirect_uri = _consume_state(provider, state, browser_token, callback_host)
    payload = _http_post(
        config.token_endpoint,
        {
            'grant_type': 'authorization_code',
            'code': code,
            'redirect_uri': redirect_uri or config.redirect_uri(),
            'client_id': client_id_for(config),
            'code_verifier': verifier,
            **_resource_param(config),
        },
    )
    access_token = payload.get('access_token')
    if not isinstance(access_token, str) or not access_token:
        raise McpAuthError(
            'token 端点未返回 access_token',
            provider='oauth',
            message='授权服务未返回可用凭证，请重新发起连接',
        )
    save_oauth_token(
        user_id,
        provider,
        access_token=access_token,
        refresh_token=payload.get('refresh_token'),
        expires_in=payload.get('expires_in'),
        token_endpoint=config.token_endpoint,
    )
    return user_id


def refresh(provider: str, user_id: int) -> None:
    """用 refresh_token 换新 access_token；没有 refresh_token 时要求重连。

    必须以 ``allow_expired=True`` 读凭据：access_token 过期后 refresh_token
    仍然有效，若按默认口径读，过期凭据自己就取不出 refresh_token（死锁）。
    """
    config = provider_config(provider)
    cred = load_credential(user_id, provider, allow_expired=True)
    if cred is None:
        raise McpUserTokenMissing('用户尚未连接该服务', provider=provider)
    if not cred.refresh_token:
        raise McpAuthError(
            '凭据里没有 refresh_token',
            provider=provider,
            message='这次授权没有 refresh_token，无法自动续期，请点「重新授权」',
        )
    payload = _http_post(
        config.token_endpoint,
        {
            'grant_type': 'refresh_token',
            'refresh_token': cred.refresh_token,
            'client_id': client_id_for(config),
            **_resource_param(config),
        },
    )
    access_token = payload.get('access_token')
    if not isinstance(access_token, str) or not access_token:
        raise McpAuthError(
            '刷新响应里没有 access_token',
            provider='oauth',
            message='授权服务刷新未返回可用凭证，请重新发起授权',
        )
    save_oauth_token(
        user_id,
        provider,
        access_token=access_token,
        refresh_token=payload.get('refresh_token') or cred.refresh_token,
        expires_in=payload.get('expires_in'),
        token_endpoint=config.token_endpoint,
    )


def revoke(provider: str, user_id: int) -> None:
    """断开连接：先通知上游撤销（失败不阻断本地删除），再删本地凭据。

    ``allow_expired=True``：过期恰恰是最需要断开的时刻（用户得先断开才能重连），
    读凭据不能被 access_token 过期短路——与刷新编排同款理由。
    """
    config = provider_config(provider)
    cred = load_credential(user_id, provider, allow_expired=True)
    if cred is None:
        return
    if config.revocation_endpoint:
        try:
            _http_post(
                config.revocation_endpoint,
                {'token': cred.token, 'token_type_hint': 'access_token', 'client_id': client_id_for(config)},
            )
        except Exception as exc:  # noqa: BLE001  # 撤销失败不阻断本地删除（见 docstring）
            # 这里原来只捕获 McpAuthError：revoke 端点超时/5xx 会一路冒到视图变 500，
            # 本地凭据**没删成**——用户以为「已断开」，实际还在，重连又是旧授权。
            logger.warning(f'MCP 授权撤销失败（仍删除本地凭据）：{sanitize(exc)}')
    delete_credential(user_id, provider)
