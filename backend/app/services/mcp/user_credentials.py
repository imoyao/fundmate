# -*- coding: utf-8 -*-
"""用户私有 MCP 凭据的加密存储与读取（S5a/S5b，多用户隔离）。

设计文档 ``docs/dev/mcp-connection-management.md`` §2。这是 ``user_mcp_credentials``
表的**唯一**读写方；其他模块不得直接 query 这张表，否则「解密 / 过期 / 密钥版本」
三件事会被各处重复实现，且极易有人把明文写进日志。

两种连接方式共用本模块，差别只在凭据形状：

- ``oauth2``：浏览器跳转授权码流程 → access_token（+ refresh_token / 过期时间）；
- ``static_token``：用户在连接管理页粘贴的 API Key → 无过期、无刷新。

三条硬约束：

1. **明文不出本模块**：返回值只给 token 字符串本身，任何日志 / 异常 / API 响应
   不得出现密文或明文；错误文案只说「未连接 / 已过期」，不回显内容。
2. **按 user_id 隔离**：所有查询都带 ``user_id``；不存在「按 provider 取最新一条」
   这种会跨用户串号的入口。
3. **缺密钥即报错，绝不降级明文存储**：``MCP_CREDENTIAL_KEY`` 未配置时直接抛
   :class:`CredentialKeyMissing`，而不是把 token 原样塞进库——那会把「加密」变成
   注释级约定。

密钥轮换：当前版本由 ``MCP_CREDENTIAL_KEY_VERSION``（默认 1）指定，
版本 N 的密钥读 ``MCP_CREDENTIAL_KEY_V<N>``；版本 1 兼容 ``MCP_CREDENTIAL_KEY``。
每条记录自带 ``key_version``，解密时按行内版本取密钥，故轮换期间旧行仍可读。
"""

import base64
import hashlib
import json
import os
import secrets
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Dict, Iterator, Optional, Tuple

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import and_

from app.core.database import user_session
from app.core.db_factory import user_session_factory
from app.core.time_utils import now_shanghai
from app.models.user_mcp_credential import UserMcpCredential
from app.services.mcp.errors import McpAuthError, McpUserTokenMissing, display_name
from app.services.mcp.token_policy import credential_key

#: 本表支持的认证方式：浏览器 OAuth2 / 用户粘贴 API Key / CLI 扫码登录（cli_login）。
#: 三者的 access_token 都在 ``cipher_text`` 的 ``token`` 字段；cli_login 额外保存
#: 设备私钥与 session_id（``UserCredential.extra``），刷新策略由连接器自己负责。
AUTH_TYPES = ('oauth2', 'static_token', 'cli_login')

#: 允许写入 token_endpoint 的域名白名单（SSRF 边界）。
#: 新增服务必须在这里显式登记 https 域名，不接受用户自带 URL。
_TOKEN_ENDPOINT_HOSTS: Dict[str, str] = {
    'tzzb': 'tzzb.10jqka.com.cn',
    # 盈米 partner 网关（#3304）：且慢 OAuth 授权/刷新/撤销都打这台
    'qieman': 'stargate-partner.yingmi.com',
}

#: state / PKCE 的一次性参数有效期（授权编排层复用）。
DEFAULT_STATE_TTL = timedelta(minutes=5)


class CredentialKeyMissing(RuntimeError):
    """加密密钥未配置——必须配置后重试，绝不降级为明文存储。"""


class CredentialCorrupt(RuntimeError):
    """密文无法解密（密钥轮换后旧密钥已删，或数据被篡改）。"""


@dataclass(frozen=True)
class UserCredential:
    """解密后的凭据（只在内存中存在，禁止整体进日志）。"""

    provider: str
    auth_type: str
    #: ``repr=False`` 是红线：dataclass 默认 repr 会把 token 打进日志 / traceback。
    token: str = field(repr=False)
    refresh_token: Optional[str] = field(default=None, repr=False)
    expires_at: Optional[datetime] = None
    token_endpoint: Optional[str] = None
    key_version: int = 1
    #: cli_login 的设备私钥 / upstream session_id / 脱敏账号摘要等额外字段（repr=False）
    extra: Dict[str, Any] = field(default_factory=dict, repr=False)


def current_key_version() -> int:
    """当前加密密钥版本（写入用）。"""
    raw = (os.getenv('MCP_CREDENTIAL_KEY_VERSION') or '1').strip()
    try:
        version = int(raw)
    except ValueError:
        raise CredentialKeyMissing('MCP_CREDENTIAL_KEY_VERSION 必须是整数') from None
    if version < 1:
        raise CredentialKeyMissing('MCP_CREDENTIAL_KEY_VERSION 必须 >= 1')
    return version


def _fernet_for(version: int) -> Fernet:
    """按版本取 Fernet；缺密钥抛 :class:`CredentialKeyMissing`（不回退明文）。"""
    env_name = 'MCP_CREDENTIAL_KEY' if version == 1 else f'MCP_CREDENTIAL_KEY_V{version}'
    raw = (os.getenv(env_name) or '').strip()
    if not raw:
        raise CredentialKeyMissing(f'未配置 {env_name}，无法加解密用户 MCP 凭据')
    try:
        return Fernet(raw.encode('ascii'))
    except (ValueError, TypeError) as exc:
        raise CredentialKeyMissing(f'{env_name} 不是合法的 Fernet 密钥') from exc


def encrypt_payload(payload: Dict[str, Any], version: int) -> str:
    """JSON → Fernet 密文（str，可直接落 Text 列）。"""
    raw = json.dumps(payload, ensure_ascii=False, separators=(',', ':'))
    return _fernet_for(version).encrypt(raw.encode('utf-8')).decode('ascii')


def decrypt_payload(cipher_text: str, version: int) -> Dict[str, Any]:
    """Fernet 密文 → JSON；密钥错 / 密文损坏都抛 :class:`CredentialCorrupt`。

    异常文案**不含密文**：把密文带进日志等于给攻击者省掉一步离线破解。
    """
    try:
        plain = _fernet_for(version).decrypt(cipher_text.encode('ascii'))
    except (InvalidToken, ValueError, TypeError) as exc:
        raise CredentialCorrupt(f'MCP 凭据密文无法解密（key_version={version}）') from exc
    try:
        data = json.loads(plain.decode('utf-8'))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CredentialCorrupt(f'MCP 凭据明文格式损坏（key_version={version}）') from exc
    if not isinstance(data, dict):
        raise CredentialCorrupt('MCP 凭据明文不是对象')
    return data


def validate_token_endpoint(url: Optional[str], provider: str) -> Optional[str]:
    """刷新端点校验：只允许 https + 该 provider 登记的域名。

    服务端 DCR 元数据里的 endpoint 也走这里 —— 元数据来自外部，
    不校验就等于把 SSRF 开关交给对方。
    """
    if not url:
        return None
    from urllib.parse import urlparse

    parsed = urlparse(url)
    expected = _TOKEN_ENDPOINT_HOSTS.get(provider)
    if parsed.scheme != 'https' or not expected or parsed.hostname != expected:
        # 文案只说"该服务登记不合法"：端点细节属于配置，不该出现在用户可见错误里。
        raise ValueError(f'provider {provider!r} 的授权服务登记不合法')
    return url


def _coerce_user_id(user_id: Any) -> Optional[int]:
    """``resolve_token`` 的历史签名是 ``Optional[str]``；这里把它安全收敛到 int。

    不可解析（例如测试里的 ``'u-1'``）返回 ``None``，调用方据此报「用户尚未连接」，
    绝不退化成「取任意一条」。
    """
    if isinstance(user_id, bool):
        return None
    try:
        value = int(user_id)
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


def _naive_now() -> datetime:
    """东八区 naive —— 与 ``expires_at`` 列同口径（SQLite 不保留时区）。"""
    return now_shanghai().replace(tzinfo=None)


@contextmanager
def _session_for_write() -> Iterator[Any]:
    """写路径的会话：**独立短事务，写完立即提交**——不并入请求级事务。

    WHY（2026-11-29 真机事故）：``user_session()`` 在请求上下文里是共享会话，提交时机
    在 teardown。凭据一 ``flush`` 就拿到 SQLite 写锁，并一直持有到响应结束；自动刷新
    （access_token 过期）把这段窗口撑到整个 verify —— 上游握手与 ``tools/list`` 都在
    持锁期间发出，同请求内另开连接的 ``mcp_provider_tools`` 落库等满 30s timeout 后
    报 ``database is locked``（同线程自锁，重试无效）。并发请求还会读到**未提交的旧
    refresh_token**，按 rotation 口径刷新失败，用户看到「授权已过期」。

    故凭据写入自带事务边界：写锁只覆盖这一次 upsert（毫秒），刷新结果当轮即对其它
    请求可见。与 ``sync_task`` / ``tools_catalog`` 同口径：写锁绝不跨上游调用。
    """
    db = user_session_factory()()
    # 返回值是 ORM 行，调用方可能在本上下文退出后取字段：commit 默认会过期属性，
    # 会话已关时再访问就是 DetachedInstanceError。这里关掉过期行为。
    db.expire_on_commit = False
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def save_credential(
    user_id: int,
    provider: str,
    *,
    auth_type: str,
    token: str,
    refresh_token: Optional[str] = None,
    expires_at: Optional[datetime] = None,
    token_endpoint: Optional[str] = None,
    extra: Optional[Dict[str, Any]] = None,
) -> UserMcpCredential:
    """按 ``(user_id, provider)`` upsert 一份加密凭据。

    ``auth_type`` 必须是 :data:`AUTH_TYPES` 之一；``static_token`` 不带 refresh / 过期，
    传了也忽略（避免 API Key 被误当成会过期的 OAuth token）。``extra`` 合并进明文
    JSON（用于 cli_login 的设备私钥等），不允许覆盖 ``token`` / ``refresh_token``。
    """
    if auth_type not in AUTH_TYPES:
        raise ValueError(f'不支持的认证方式 {auth_type!r}（支持：{", ".join(AUTH_TYPES)}）')
    if not token or not token.strip():
        raise ValueError('凭据不能为空')
    provider = credential_key(provider)  # 分域别名折叠到用户实际连的那张卡（wind_* → wind）
    if not provider or len(provider) > 50:
        raise ValueError('provider 非法')

    version = current_key_version()
    endpoint = validate_token_endpoint(token_endpoint, provider) if auth_type == 'oauth2' else None
    payload: Dict[str, Any] = {k: v for k, v in (extra or {}).items() if k not in ('token', 'refresh_token')}
    payload['token'] = token.strip()
    cipher = encrypt_payload(payload, version)
    # refresh_token 单独加密：刷新时不必解密 access_token，
    # 也让「只有 access 泄漏」的场景不至于连长期凭据一起丢。
    can_refresh = auth_type in ('oauth2', 'cli_login')
    refresh_cipher = (
        encrypt_payload({'refresh_token': refresh_token}, version) if can_refresh and refresh_token else None
    )

    with _session_for_write() as db:
        row = (
            db.query(UserMcpCredential)
            .filter(
                and_(
                    UserMcpCredential.user_id == user_id,
                    UserMcpCredential.provider == provider,
                )
            )
            .first()
        )
        if row is None:
            row = UserMcpCredential(user_id=user_id, provider=provider)
            db.add(row)
        row.auth_type = auth_type
        row.cipher_text = cipher
        row.refresh_cipher = refresh_cipher
        row.expires_at = expires_at if can_refresh else None
        row.token_endpoint = endpoint
        row.key_version = version
        row.status = 'active'
        row.last_refreshed_at = _naive_now() if can_refresh else None
        row.last_error_kind = None
        db.flush()
        return row


def save_oauth_token(
    user_id: int,
    provider: str,
    *,
    access_token: str,
    refresh_token: Optional[str] = None,
    expires_in: Optional[int] = None,
    token_endpoint: Optional[str] = None,
) -> UserMcpCredential:
    """授权码回调 / 刷新成功后的写入口（S5b 调用）。"""
    expires_at = _naive_now() + timedelta(seconds=expires_in) if expires_in else None
    return save_credential(
        user_id,
        provider,
        auth_type='oauth2',
        token=access_token,
        refresh_token=refresh_token,
        expires_at=expires_at,
        token_endpoint=token_endpoint,
    )


def save_static_token(user_id: int, provider: str, api_key: str) -> UserMcpCredential:
    """用户在连接管理页粘贴 API Key 的写入口（无过期、无刷新、无 URL）。"""
    return save_credential(user_id, provider, auth_type='static_token', token=api_key)


def save_cli_login_credential(
    user_id: int,
    provider: str,
    *,
    access_token: str,
    refresh_token: Optional[str] = None,
    device_private_key_pem: str = '',
    device_public_key: str = '',
    session_id: str = '',
    account_summary: Optional[Dict[str, Any]] = None,
    expires_in: Optional[int] = None,
) -> UserMcpCredential:
    """扫码登录完成后的写入口（cli_login）：access/refresh 与设备私钥同库加密。

    设备私钥必须与 access_token 同生命周期保存：后续每次 skill invoke 都要用
    它做 Ed25519 请求签名，丢了等价于凭据失效。
    """
    expires_at = _naive_now() + timedelta(seconds=expires_in) if expires_in else None
    extra = {
        'device_private_key_pem': device_private_key_pem,
        'device_public_key': device_public_key,
        'session_id': session_id,
    }
    if account_summary:
        extra['account_summary'] = account_summary
    return save_credential(
        user_id,
        provider,
        auth_type='cli_login',
        token=access_token,
        refresh_token=refresh_token,
        expires_at=expires_at,
        extra=extra,
    )


@contextmanager
def _session_for_read() -> Iterator[Any]:
    """读路径的会话：**独立短会话，读完即关**——不并入请求级共享会话。

    WHY（2026-12-19 真机事故：且慢 verify 偶发「授权已失效，请更新 Token」，
    再点一次又好了）：verify 在**同一个请求**里先 ``load_credential`` 判过期
    （请求级 Session 把该 ORM 行载入 identity map，并可能持有一个 WAL 读快照），
    过期后 ``_refresh_credential`` 经 :func:`_session_for_write` 用**另一条连接**
    写入新 token 并提交；回到 ``user_token_with_refresh`` 再读时，``user_session()``
    复用的还是同一个请求级 Session —— identity map 直接返回旧对象（WAL 下读快照
    同样看不到刚提交的写）⇒ 重读仍是「已过期」⇒ 刷新明明成功却报授权失效。
    2026-12-19 用户实测：日志里 ``POST /oauth/token`` 200 后 43ms 即 400，
    其间无任何上游 MCP 请求。

    与写路径同一条原则：凭据的读写不与请求事务共享快照。
    """
    db = user_session_factory()()
    try:
        yield db
    finally:
        db.close()


def credential_auth_type(user_id: Any, provider: str) -> Optional[str]:
    """读凭据的认证方式（纯列值，不解密、不看过期）。

    verify 路由用（#3304）：同一 provider 的 oauth2 与 static_token 凭据指向
    **不同网关**（用户私有 partner 端点 vs 平台端点），按认证方式选路。
    无凭据返回 ``None``——调用方据此回落 provider 默认端点。
    """
    uid = _coerce_user_id(user_id)
    provider = credential_key(provider)  # 分域别名折叠（wind_* → wind）
    if uid is None or not provider:
        return None
    with _session_for_read() as db:
        row = (
            db.query(UserMcpCredential.auth_type)
            .filter(
                and_(
                    UserMcpCredential.user_id == uid,
                    UserMcpCredential.provider == provider,
                )
            )
            .first()
        )
        return row[0] if row else None


#: 凭据过期后**用户真正能做的动作**（按认证方式区分）。
#:
#: 模板统一写「请更新 Token」会误导浏览器授权 / 扫码登录的用户：他们手里没有
#: Token 可更新，唯一出路是点卡片上的「重新授权」/「重新扫码」（2026-12-19 反馈）。
_EXPIRED_ACTION = {
    'oauth2': '请点「重新授权」恢复连接',
    'cli_login': '请点「重新扫码」恢复连接',
    'static_token': '请更新 API Key 后重新连接',
}


def _expired_message(provider: str, auth_type: str) -> str:
    """过期文案：说清「该点哪个按钮」，而不是一律要求换 Token。"""
    action = _EXPIRED_ACTION.get(auth_type, '请重新连接')
    return f'{display_name(provider)}授权已过期，{action}'


def load_credential(user_id: Any, provider: str, allow_expired: bool = False) -> Optional[UserCredential]:
    """按 ``(user_id, provider)`` 读凭据；不存在返回 ``None``。

    过期判定在这里做，但**不自动刷新**——刷新涉及网络调用与 state/锁，
    属于授权编排层（S5b）的职责。这里只把过期事实抛成 ``McpAuthError``，
    让上层决定是刷新还是提示用户重连。
    ``allow_expired=True`` 仅供刷新编排读取 refresh_token：access_token 过期后
    refresh_token 仍然有效，若过期即抛错，刷新链路自己就取不到凭据（死锁）。

    读走 :func:`_session_for_read`（独立短会话）：刷新写入发生在另一条连接上，
    若复用请求级共享 Session，identity map / 旧 WAL 读快照会让「刷新后重读」
    仍拿到过期凭据（见该函数 docstring 的事故记录）。
    """
    uid = _coerce_user_id(user_id)
    provider = credential_key(provider)  # 分域别名折叠（wind_* → wind）
    if uid is None or not provider:
        return None
    with _session_for_read() as db:
        row = (
            db.query(UserMcpCredential)
            .filter(
                and_(
                    UserMcpCredential.user_id == uid,
                    UserMcpCredential.provider == provider,
                )
            )
            .first()
        )
        if row is None or row.status != 'active':
            return None
        data = decrypt_payload(row.cipher_text, row.key_version)
        token = data.get('token')
        if not token:
            raise CredentialCorrupt('MCP 凭据缺少 token 字段')

        refresh = data.get('refresh_token')
        if row.refresh_cipher:
            refresh_data = decrypt_payload(row.refresh_cipher, row.key_version)
            refresh = refresh_data.get('refresh_token')

        if row.expires_at and row.expires_at <= _naive_now() and not allow_expired:
            raise McpAuthError(
                '授权已过期，请重新连接',
                provider=provider,
                message=_expired_message(provider, row.auth_type),
            )

        return UserCredential(
            provider=row.provider,
            auth_type=row.auth_type,
            token=token,
            refresh_token=refresh,
            expires_at=row.expires_at,
            token_endpoint=row.token_endpoint,
            key_version=row.key_version,
            extra={k: v for k, v in data.items() if k not in ('token', 'refresh_token')},
        )


def user_token(user_id: Any, provider: str) -> str:
    """``resolve_token`` 的用户私有分支唯一入口（保持 credentials.py 轻薄）。

    无凭据 / 非活跃 → 直接抛 ``McpUserTokenMissing``。异常类型在凭据路由层定义，
    但「缺用户凭据」这个判断必须和「查表解密」待在一起，否则调用方会各自写一遍
    ``if not token``，其中一处漏了就退化成空字符串继续调用上游。

    ## 过期在这里刷新（不是 ``load_credential`` 里）

    ``load_credential`` 的契约是**纯读取**（过期即抛 ``McpAuthError``）；「取 token
    去用」才是该决定刷新的位置，两者混在一起会让「查一下凭据」也触发网络调用。

    这段重试此前**根本不存在**：``oauth.refresh()`` 全仓零调用点，而 tzzb 的
    access_token 只活约 5 分钟（实测 15:08:58 签发 / 15:13:57 到期）——过期后每一次
    用户私有调用（账户列表、对账）都直接报「授权已失效，请重新连接」，refresh_token
    明明还有效，用户被迫反复重新授权，还会以为是授权本身坏了。

    只重试一次：没有 refresh_token、或刷新本身失败时原样抛出（前端据此翻
    「重新授权」）。绝不吞错返回空 token——那会变成看不懂原因的 401。
    """
    cred = load_credential(user_id, provider)
    if cred is None:
        raise McpUserTokenMissing('用户尚未连接该服务', provider=provider)
    return cred.token


def user_token_with_refresh(user_id: Any, provider: str) -> str:
    """同 :func:`user_token`，但 access_token 过期时**先刷新一次**再重取。

    供 ``credentials.resolve_token`` 的用户私有分支使用（它是所有用户私有调用的
    唯一入口，也是刷新的唯一触发点）。

    刷新成功后**直接用返回值**，不再重读库：重读这一步曾让「刷新成功」变回
    「授权已失效」（旧快照 / identity map 拿到过期行，见 :func:`_session_for_read`）。
    读取路径已隔离会话，重读本应也能读到新值；少一次查询，也少一个失败面。
    """
    try:
        return user_token(user_id, provider)
    except McpAuthError:
        # 只捞「可能靠刷新解决」的情况：有 refresh_token 才刷；cli_login 的刷新
        # 协议由连接器自己负责，不走进 OAuth refresh()。
        expired = load_credential(user_id, provider, allow_expired=True)
        if expired is None or expired.auth_type != 'oauth2' or not expired.refresh_token:
            raise
        return _refresh_credential(provider, user_id)


def _refresh_credential(provider: str, user_id: Any) -> str:
    """局部导入 ``oauth``：它模块级依赖本模块，放在文件顶部会成环。"""
    from app.services.mcp.oauth import refresh

    return refresh(provider, user_id)


def delete_credential(user_id: int, provider: str) -> bool:
    """断开连接：物理删除（不留 revoked 残行，避免管理页出现幽灵连接）。"""
    provider = credential_key(provider)  # 分域别名折叠（wind_* → wind）
    with _session_for_write() as db:
        deleted = (
            db.query(UserMcpCredential)
            .filter(
                and_(
                    UserMcpCredential.user_id == user_id,
                    UserMcpCredential.provider == provider,
                )
            )
            .delete(synchronize_session=False)
        )
        return bool(deleted)


def list_connections(user_id: int) -> list[Dict[str, Any]]:
    """连接管理页列表：**只返回可展示字段**，绝不返回密文 / token。

    ``has_refresh_token`` 给前端的是**凭据健康度事实**，不是 token 本身：同为
    ``active`` 且 ``expires_at`` 已过的两行，有 refresh_token 的那条下次调用会
    自动续期（用户不必做任何事），没有的那条只能重授权。只回布尔——前端既拿不到
    内容，也无从反推长度或前缀，与「密文不出本模块」同一条红线。
    """
    with user_session() as db:
        rows = (
            db.query(UserMcpCredential)
            .filter(UserMcpCredential.user_id == user_id)
            .order_by(UserMcpCredential.provider)
            .all()
        )
        return [
            {
                'provider': row.provider,
                'auth_type': row.auth_type,
                'has_refresh_token': bool(row.refresh_cipher),
                'status': row.status,
                'expires_at': row.expires_at.isoformat() if row.expires_at else None,
                'updated_at': row.updated_at.isoformat() if row.updated_at else None,
                'last_error_kind': row.last_error_kind,
                'key_version': row.key_version,
            }
            for row in rows
        ]


def connected_providers(user_id: Any) -> frozenset:
    """该用户已连接（``status='active'``）的卡片 provider 集合 —— **只读状态列，不解密**。

    能力目录的 ``connected`` 字段读它（能力卡据此给「去连接」入口）。把卡片别名
    折叠后返回（``wind_*`` 一并算 ``wind`` 已连接）；不可解析的 user_id 返回空集
    （不猜「已连」）。
    """
    uid = _coerce_user_id(user_id)
    if uid is None:
        return frozenset()
    with user_session() as db:
        rows = (
            db.query(UserMcpCredential.provider)
            .filter(
                and_(
                    UserMcpCredential.user_id == uid,
                    UserMcpCredential.status == 'active',
                )
            )
            .all()
        )
    return frozenset(credential_key(row[0]) for row in rows if row and row[0])


def pkce_pair() -> Tuple[str, str]:
    """生成 PKCE verifier / S256 challenge（授权编排层调用）。"""
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode('ascii')).digest()).rstrip(b'=').decode('ascii')
    return verifier, challenge
