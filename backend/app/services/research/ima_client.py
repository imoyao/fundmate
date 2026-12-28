# -*- coding: utf-8 -*-
"""IMA OpenAPI 的受控客户端（#4133，设计稿 §9.12）。

三条硬边界（与 #4126 口径一一对应）：

1. **凭证**：只经 ``user_mcp_credentials`` 读当前用户的 ``static_token``，
   按 ``user_id`` 隔离；明文不出本模块，禁止平台级共享密钥。
2. **端点**：Base URL 钉死 ``https://ima.qq.com``，只放行 ``openapi/wiki/v1/``
   与 ``openapi/note/v1/`` 路径前缀，不接受调用方自带地址（SSRF 边界）。
3. **白名单**：所有知识库读写前必须经 :func:`assert_allowed_kb` 校验用户自选并持久化的
   目标知识库（``user_ima_target_kb``，按 ``user_id`` 隔离）；未选或不在白名单内一律
   fail-closed，不发任何 HTTP 请求。ENV ``IMA_ALLOWED_KNOWLEDGE_BASE_IDS`` 仅作可选
   上限约束，绝不写死目标库。前端限制不是安全边界。
"""

import json
import os
import re
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlparse

import requests

from app.core import db_factory
from app.models.user_ima_target_kb import UserImaTargetKb
from app.services.mcp import user_credentials

IMA_BASE_URL = 'https://ima.qq.com'
IMA_PROVIDER = 'ima'
ALLOWED_API_PREFIXES = ('openapi/wiki/v1/', 'openapi/note/v1/')
DEFAULT_TIMEOUT = 8
MAX_DOWNLOAD_BYTES = 2 * 1024 * 1024
_KB_ID_RE = re.compile(r'^[A-Za-z0-9_-]{1,128}$')

SCOPE_NOTICE = (
    'IMA 仅提供账号级 Client ID + API Key，没有按知识库或文件夹收窄的授权范围；'
    '连接后本应用技术上可访问你 IMA 账号下全部可见知识库，'
    '我们只在你自己选定并记录在服务端的目标知识库内执行读写，可随时更换。'
)
AUTHORITY_NOTICE = '我们保留一份权威副本用于摘要与认知时间线，可随时删除；断开 IMA 不会删除你的研究记录与判断快照。'


class ImaError(RuntimeError):
    """IMA 适配层的统一业务异常；视图层按 ``status_code`` 转 HTTP 错误。"""

    status_code = 400

    def __init__(self, message: str, status_code: Optional[int] = None):
        super().__init__(message)
        self.message = message
        if status_code is not None:
            self.status_code = status_code


class ImaNotConnected(ImaError):
    """当前用户未连接 IMA 或凭据格式不对。"""


class ImaWhitelistError(ImaError):
    """目标知识库未配置白名单或不在白名单内（fail-closed）。"""

    status_code = 403


class ImaSyncNotOptedIn(ImaError):
    """用户未显式勾选同步，禁止向 IMA 镜像。"""

    status_code = 403


class ImaApiError(ImaError):
    """IMA 上游返回业务错误、网络失败或下载链接越界。"""

    status_code = 502


def allowed_kb_ids(env: Optional[Dict[str, str]] = None) -> Tuple[str, ...]:
    """解析运维级可选上限（``IMA_ALLOWED_KNOWLEDGE_BASE_IDS``）；未配置即空元组。"""
    source = os.environ if env is None else env
    raw = (source.get('IMA_ALLOWED_KNOWLEDGE_BASE_IDS') or '').strip()
    if not raw:
        return ()
    seen = []
    for part in raw.split(','):
        item = part.strip()
        if item and _KB_ID_RE.fullmatch(item) and item not in seen:
            seen.append(item)
    return tuple(seen)


def user_target_kb(user_id: int, *, session_factory=None) -> Optional[Dict[str, str]]:
    """读当前用户显式选定的目标知识库（服务端持久化，按 user_id 隔离）。"""
    factory = session_factory or db_factory.user_session_factory
    db = factory()()
    try:
        row = db.query(UserImaTargetKb).filter(UserImaTargetKb.user_id == user_id).first()
        if row is None:
            return None
        return {
            'knowledge_base_id': str(row.knowledge_base_id or ''),
            'knowledge_base_name': str(row.knowledge_base_name or ''),
        }
    finally:
        db.close()


def resolve_allowed_kb_ids(
    user_id: int, *, env: Optional[Dict[str, str]] = None, session_factory=None
) -> Tuple[str, ...]:
    """用户白名单 = 用户自选目标库 ∩ 可选 ENV 上限；未选一律 fail-closed。"""
    target = user_target_kb(user_id, session_factory=session_factory)
    if target is None or not target['knowledge_base_id']:
        raise ImaWhitelistError('尚未选择 IMA 目标知识库，请在连接详情中先选库')
    kb_id = target['knowledge_base_id']
    ceiling = allowed_kb_ids(env)
    if ceiling and kb_id not in ceiling:
        raise ImaWhitelistError('目标知识库不在允许范围内，已拒绝访问')
    return (kb_id,)


def assert_allowed_kb(
    knowledge_base_id: str,
    *,
    user_id: Optional[int] = None,
    env: Optional[Dict[str, str]] = None,
    session_factory=None,
) -> str:
    """所有 IMA 知识库读写的唯一白名单闸门。

    业务路径一律传 ``user_id``，走服务端按用户持久化的目标库；``user_id`` 缺省
    仅兼容旧的运维级 ENV 单测，不得在生产视图中使用。
    """
    if user_id is not None:
        allowed = resolve_allowed_kb_ids(user_id, env=env, session_factory=session_factory)
    else:
        allowed = allowed_kb_ids(env)
    if not allowed:
        raise ImaWhitelistError('未配置 IMA 目标知识库白名单，已拒绝访问')
    if not knowledge_base_id or knowledge_base_id not in allowed:
        raise ImaWhitelistError('目标知识库不在白名单内，已拒绝访问')
    return knowledge_base_id


def default_kb_id(
    user_id: Optional[int] = None, *, env: Optional[Dict[str, str]] = None, session_factory=None
) -> Optional[str]:
    """当前有效白名单的唯一目标库；未选时返回 None。"""
    try:
        ids = (
            resolve_allowed_kb_ids(user_id, env=env, session_factory=session_factory)
            if user_id is not None
            else allowed_kb_ids(env)
        )
    except ImaWhitelistError:
        return None
    return ids[0] if len(ids) == 1 else None


def list_account_knowledge_bases(creds: Dict[str, str], *, post_fn: Optional[Callable] = None) -> List[Dict[str, str]]:
    """列举当前 IMA 账号下可见的知识库（仅 id/name 元数据，不读任何正文）。"""
    data = post_openapi(
        'openapi/wiki/v1/get_addable_knowledge_base_list',
        {'cursor': '', 'limit': 50},
        creds=creds,
        post_fn=post_fn,
    )
    result: List[Dict[str, str]] = []
    seen = set()
    for item in data.get('addable_knowledge_base_list') or []:
        if not isinstance(item, dict):
            continue
        kb_id = str(item.get('id') or '').strip()
        if not _KB_ID_RE.fullmatch(kb_id) or kb_id in seen:
            continue
        seen.add(kb_id)
        result.append({'knowledge_base_id': kb_id, 'name': str(item.get('name') or kb_id).strip()})
    return result


def load_credentials(user_id: int) -> Dict[str, str]:
    """读当前用户的 IMA 账号级静态凭证（Client ID + API Key）。"""
    row = user_credentials.load_credential(user_id, IMA_PROVIDER)
    if row is None or row.auth_type != 'static_token':
        raise ImaNotConnected('尚未连接 IMA，请先填写你自己的 Client ID 与 API Key')
    try:
        data = json.loads(row.token)
    except (TypeError, ValueError) as exc:
        raise ImaNotConnected('IMA 凭据格式不正确，请重新连接') from exc
    if not isinstance(data, dict):
        raise ImaNotConnected('IMA 凭据格式不正确，请重新连接')
    client_id = str(data.get('client_id') or '').strip()
    api_key = str(data.get('api_key') or '').strip()
    if not client_id or not api_key:
        raise ImaNotConnected('IMA 凭据不完整，请重新连接')
    return {'client_id': client_id, 'api_key': api_key}


def _default_post(url: str, body: Dict[str, Any], headers: Dict[str, str], timeout: int) -> Any:
    response = requests.post(url, json=body, headers=headers, timeout=timeout)
    response.raise_for_status()
    return response.json()


def post_openapi(
    api_path: str,
    body: Dict[str, Any],
    *,
    creds: Dict[str, str],
    post_fn: Optional[Callable] = None,
    timeout: int = DEFAULT_TIMEOUT,
) -> Any:
    """向官方 IMA OpenAPI 发一次受控 POST，返回 ``data`` 字段。"""
    if not any(api_path.startswith(prefix) for prefix in ALLOWED_API_PREFIXES):
        raise ImaApiError('IMA 接口路径不在允许范围内')
    url = f'{IMA_BASE_URL}/{api_path}'
    headers = {
        'ima-openapi-clientid': creds['client_id'],
        'ima-openapi-apikey': creds['api_key'],
        'ima-openapi-ctx': 'fundmate-research-archive',
        'Content-Type': 'application/json',
    }
    invoke = post_fn or _default_post
    try:
        payload = invoke(url, body, headers, timeout)
    except Exception as exc:  # noqa: BLE001 — 统一包成不含凭证的文案
        raise ImaApiError(f'IMA 请求失败：{type(exc).__name__}') from exc
    if not isinstance(payload, dict):
        raise ImaApiError('IMA 响应格式不正确')
    code = payload.get('code')
    if code != 0:
        msg = str(payload.get('msg') or '未知错误')[:200]
        raise ImaApiError(f'IMA 返回错误（code={code}）：{msg}')
    return payload.get('data') or {}


def assert_cos_url(url: str) -> str:
    """``get_media_info`` 回传的原文链接只允许官方 COS / IMA 域名。"""
    parsed = urlparse(url or '')
    host = (parsed.hostname or '').lower()
    if parsed.scheme != 'https' or not (
        host == 'ima.qq.com' or (host.endswith('.myqcloud.com') and host != '.myqcloud.com')
    ):
        raise ImaApiError('IMA 原文链接域名不在允许范围内')
    return url


def _default_get(url: str, headers: Dict[str, str], timeout: int, max_bytes: int) -> Tuple[bytes, str]:
    with requests.get(url, headers=headers, timeout=timeout, stream=True) as response:
        response.raise_for_status()
        chunks = []
        size = 0
        for chunk in response.iter_content(chunk_size=65536):
            size += len(chunk)
            if size > max_bytes:
                raise ImaApiError('IMA 原文超过 2MB 上限')
            chunks.append(chunk)
        mime = response.headers.get('Content-Type', 'application/octet-stream')
        return b''.join(chunks), mime


def download_blob(
    url: str,
    headers: Optional[Dict[str, str]] = None,
    *,
    get_fn: Optional[Callable] = None,
    timeout: int = DEFAULT_TIMEOUT,
    max_bytes: int = MAX_DOWNLOAD_BYTES,
) -> Tuple[bytes, str]:
    """受控下载 IMA 原文（官方 COS 域名 + 超时 + 字节上限 + 透传临时头）。"""
    assert_cos_url(url)
    invoke = get_fn or _default_get
    safe_headers = {str(k): str(v) for k, v in (headers or {}).items()}
    try:
        return invoke(url, safe_headers, timeout, max_bytes)
    except ImaApiError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise ImaApiError(f'IMA 原文下载失败：{type(exc).__name__}') from exc


MAX_UPLOAD_BYTES = 10 * 1024 * 1024  # IMA Markdown / TXT 上限 10MB
_COS_KEY_RE = re.compile(r'^[A-Za-z0-9_./-]{1,1024}$')


def assert_upload_host(url: str) -> str:
    """``create_media`` 回传的 COS 上传地址只允许官方腾讯云 COS / IMA 域名。"""
    parsed = urlparse(url or '')
    host = (parsed.hostname or '').lower()
    if parsed.scheme != 'https' or not (
        host == 'ima.qq.com' or (host.endswith('.myqcloud.com') and host != '.myqcloud.com')
    ):
        raise ImaApiError('IMA 上传目标域名不在允许范围内')
    return url


def cos_upload_url(credential: Dict[str, Any]) -> str:
    """按 ``create_media`` 凭证拼官方 COS 上传 URL（#4168），先过域名白名单。"""
    cos_key = str(credential.get('cos_key') or '').strip().lstrip('/')
    if not _COS_KEY_RE.fullmatch(cos_key) or '..' in cos_key:
        raise ImaApiError('IMA 上传对象 Key 不合法')
    custom_domain = str(credential.get('custom_domain') or '').strip().rstrip('/')
    if custom_domain:
        url = f'https://{custom_domain}/{cos_key}'
    else:
        bucket = str(credential.get('bucket_name') or '').strip()
        appid = str(credential.get('appid') or '').strip()
        region = str(credential.get('region') or '').strip()
        if not bucket or not appid or not region:
            raise ImaApiError('IMA 上传凭证缺少 bucket / appid / region')
        url = f'https://{bucket}-{appid}.cos.{region}.myqcloud.com/{cos_key}'
    return assert_upload_host(url)
