# -*- coding: utf-8 -*-
"""ttskill 网关协议客户端（服务端自建扫码登录 + Ed25519 设备签名 + skill invoke）。

只封装协议，不认识具体业务（天天基金的业务适配在 ``ttfund.py``）：后续同网关的
新 Skill/连接器直接复用本模块，不需要再写一遍签名与登录协议。

安全红线：
- 异常与日志**不包含 token / 设备私钥 / 密文**；
- 上游地址来自代码常量（``TTSKILL_API_BASE`` 仅供本地测试覆盖），不接受用户输入。
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import random
import re
import secrets
import threading
import time
from typing import Any, Dict, Optional

import requests
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from loguru import logger

from app.services.connectors.errors import ConnectorAuthError, ConnectorError

DEFAULT_API_BASE = 'https://skills-api.tiantianfunds.com/ai-smart-skill-service'
DEFAULT_WEB_BASE = 'https://skills.tiantianfunds.com/ttfund-skills'
_ORIGIN = 'https://skills.tiantianfunds.com'
_REFERER = _ORIGIN + '/ttfund-skills/cli-approve'
_PREFIX = '/ai-smart-skill-service'
_TIMEOUT = 30
#: 上游限流(429)时的退避重试参数；签名一次性，重试必须重新签名（见 _request_session 注释）。
#: 实测上游是**分钟级配额**：每分钟恰好放行 30 次，第 31 次起全 429，响应体
#: detail='skill 分钟调用次数已达上限'，无 Retry-After/reset 头。因此秒级退避无效
#: （0.5~8s 远不够等配额窗口滚动），策略改为「主动限速压到配额以下 + 429 时长退避」。
_RATE_LIMIT_MAX_RETRIES = 4  # 撞配额时最多重试 4 次（配合下面的长退避覆盖分钟窗口）
_RATE_LIMIT_BACKOFF_SECONDS = 16.0  # 退避基数 16s：16/32/60/60s，累计 ≈168s 跨过分钟窗口
_RATE_LIMIT_BACKOFF_CAP = 60.0  # 单次退避封顶 60s（≈一个分钟窗口）
_RATE_LIMIT_JITTER = 0.25  # 抖动比例，打散并发重试的僧多粥少
#: 主动限速：所有 skill 调用共享的最小请求间隔（秒）。
#: 2026-12-16 日志实测（14:05~14:07 每分钟恰好 30×200 + 22~33×429）：上游配额 = 30 次/分钟。
#: 旧值 0.6s ≈ 100 次/分钟，超配额 3 倍——把秒级突发摊平后仍撞分钟墙，是「异步后仍有
#: 429/假 401」的真正根因。取 2.1s ⇒ 60/2.1 ≈ 28 次/分钟，留 2 次余量，从源头不撞配额。
#: 2 并发共享这把全局锁，总速率仍受此上限约束；用户全程无感，后台慢慢拉。
_MIN_REQUEST_INTERVAL = 2.1
_THROTTLE_LOCK = threading.Lock()
_last_request_at = 0.0

#: 线程本地无重试 session：全局 requests_patch 给所有 POST 挂了 429 自动重试，
#: 而 skill 签名头（X-Timestamp/X-Nonce/X-Signature）是一次性的——重放会被上游判为
#: 非法签名返回 401（实测 429→retry→401，用户看到的假 401 即此）。这里对 skill 请求
#: 关闭 status 重试，429 交给 invoke_skill 重新签名后退避重试。
_NO_RETRY_LOCAL = threading.local()


def _request_session():
    """当前线程专用 session：禁用 status/连接重试（保留连接池）。"""
    session = getattr(_NO_RETRY_LOCAL, 'session', None)
    if session is None:
        from requests.adapters import HTTPAdapter

        session = requests.Session()
        session.mount('https://', HTTPAdapter(max_retries=0, pool_connections=4, pool_maxsize=4))
        session.mount('http://', HTTPAdapter(max_retries=0, pool_connections=4, pool_maxsize=4))
        _NO_RETRY_LOCAL.session = session
    return session


def _throttle():
    """全局最小请求间隔：把所有 skill 调用压到上游限流阈值以下。

    线程安全（详情拉取是多线程）：锁内记录上次放行时间，不足间隔则睡眠补齐。
    这是「主动慢一点」——从源头不撞 429，比撞了再重试更稳，且用户全程无感。
    """
    global _last_request_at
    with _THROTTLE_LOCK:
        now = time.monotonic()
        wait = _last_request_at + _MIN_REQUEST_INTERVAL - now
        if wait > 0:
            time.sleep(wait)
            now = time.monotonic()
        _last_request_at = now


def api_base() -> str:
    """网关地址（代码常量；仅测试可用 env 覆盖）。"""
    return (os.getenv('TTSKILL_API_BASE') or DEFAULT_API_BASE).strip().rstrip('/')


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode('ascii').rstrip('=')


def generate_device_key() -> Dict[str, str]:
    """生成 Ed25519 设备密钥对：公钥 raw 32 字节 base64url，私钥 PKCS8 PEM。"""
    private_key = Ed25519PrivateKey.generate()
    public_raw = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    private_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode('utf-8')
    return {
        'device_public_key': _b64url(public_raw),
        'device_private_key_pem': private_pem,
    }


def sign_path(url: str) -> str:
    """签名路径：去掉 ``/ai-smart-skill-service`` 前缀（保留 /openapi/...）。"""
    from urllib.parse import urlsplit

    path = urlsplit(url).path
    if path.startswith(_PREFIX + '/openapi/'):
        return path[len(_PREFIX) :]
    return path


def build_signed_headers(
    method: str,
    url: str,
    body: bytes,
    session_id: str,
    private_key_pem: str,
) -> Dict[str, str]:
    """构造设备签名头：``METHOD\\npath\\nsha256(body)\\nts\\nnonce\\nsession_id``。"""
    timestamp = str(int(time.time()))
    nonce = secrets.token_hex(16)
    body_sha = hashlib.sha256(body).hexdigest()
    message = '\n'.join([method.upper(), sign_path(url), body_sha, timestamp, nonce, session_id])
    key = serialization.load_pem_private_key(private_key_pem.encode('utf-8'), password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise ConnectorError('设备密钥类型不合法')
    signature = _b64url(key.sign(message.encode('utf-8')))
    return {
        'X-Session-Id': session_id,
        'X-Timestamp': timestamp,
        'X-Nonce': nonce,
        'X-Body-SHA256': body_sha,
        'X-Signature': signature,
    }


def _encode_body(payload: Optional[Dict[str, Any]]) -> bytes:
    if payload is None:
        return b''
    return json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')


#: 上游错误响应里可能承载「错误码」的字段（只记键名/码值，不记 token/密文）。
_ERROR_CODE_KEYS = ('detail', 'msg', 'code', 'message', 'error', 'errcode', 'errno')


class _RateLimited(ConnectorError):
    """上游 429 限流：继承 ConnectorError 保证未特判的调用点也有友好文案；
    签名调用方（invoke_skill）特判它做「重新签名 + 退避重试」。"""

    def __init__(self):
        super().__init__('天天基金查询太频繁，请稍后重试', code='rate_limited')


_TOKEN_PATTERN = re.compile(r'(bearer\s+)\S+', re.IGNORECASE)
_JWT_PATTERN = re.compile(r'^eyJ[A-Za-z0-9._-]+$')


def _safe_error_code(value: Any) -> str:
    """错误码值脱敏：Bearer/JWT token 形态打码后截断，避免回显凭据。"""
    text = str(value)
    text = _TOKEN_PATTERN.sub(r'\1[redacted]', text)
    if _JWT_PATTERN.match(text.strip()):
        return '[redacted]'
    return text[:120]


def _log_upstream_error(status_code: int, error_payload: Any) -> None:
    """记录上游 4xx/5xx 的字段名与错误码值（凭据脱敏），供定位 401 根因。

    上游 401 若把错误码放在 ``code``/``message`` 而非 ``detail``/``msg``，旧逻辑
    取不到 detail → 落入通用 HTTP 401 文案且无日志，无法区分授权过期/风控/参数错误。
    这里把「响应结构 + 码值」记下来；异常对象与对外文案仍不含原文。
    """
    if not isinstance(error_payload, dict):
        logger.warning('上游 Skill 网关返回 HTTP {}（响应非 JSON 对象，无法提取错误码）', status_code)
        return
    codes = {
        key: _safe_error_code(error_payload[key])
        for key in _ERROR_CODE_KEYS
        if key in error_payload and error_payload[key] not in (None, '')
    }
    logger.warning(
        '上游 Skill 网关返回 HTTP {}：响应字段={}，错误码={}',
        status_code,
        sorted(str(key) for key in error_payload.keys()),
        codes or '(未匹配到已知错误码字段)',
    )


def _request_json(
    method: str,
    url: str,
    *,
    payload: Optional[Dict[str, Any]] = None,
    headers: Optional[Dict[str, str]] = None,
    timeout: int = _TIMEOUT,
) -> Dict[str, Any]:
    """发请求并返回 JSON 对象；错误脱敏（不回显 token / 上游报文全文）。"""
    body = _encode_body(payload)
    request_headers = {
        'Accept': 'application/json',
        'Content-Type': 'application/json',
        'Origin': _ORIGIN,
        'Referer': _REFERER,
        **(headers or {}),
    }
    try:
        _throttle()
        response = _request_session().request(
            method, url, data=body if body else None, headers=request_headers, timeout=timeout
        )
    except requests.RequestException as exc:
        raise ConnectorError('上游 Skill 网关暂时不可用，请稍后重试') from exc
    if response.status_code >= 400:
        detail = ''
        try:
            error_payload = response.json()
            if isinstance(error_payload, dict):
                detail = str(error_payload.get('detail') or error_payload.get('msg') or '')
        except ValueError:
            detail = ''
            error_payload = None
        _log_upstream_error(response.status_code, error_payload)
        if response.status_code == 429:
            raise _RateLimited()
        if response.status_code == 401 and detail in ('token_expired', 'invalid_token', 'invalid_session'):
            raise ConnectorAuthError('授权已过期，请重新扫码登录')
        raise ConnectorError(f'上游 Skill 网关返回错误（HTTP {response.status_code}）')
    try:
        data = response.json()
    except ValueError as exc:
        raise ConnectorError('上游 Skill 网关响应不是合法 JSON') from exc
    if not isinstance(data, dict):
        raise ConnectorError('上游 Skill 网关响应格式异常')
    if data.get('code') not in (0, None):
        message = str(data.get('message') or data.get('msg') or '上游返回业务错误')
        raise ConnectorError(f'上游调用失败：{message[:120]}')
    return data


def session_start(payload: Dict[str, Any]) -> Dict[str, Any]:
    """创建扫码登录会话，返回 ``data``（session_id / device_code / verification_uri_complete）。"""
    data = _request_json('POST', f'{api_base()}/openapi/cli-login/session/start', payload=payload)
    body = data.get('data')
    if not isinstance(body, dict) or not body.get('session_id') or not body.get('device_code'):
        raise ConnectorError('上游登录会话创建失败（缺少 session_id / device_code）')
    return body


def session_detail(session_id: str, device_code: str) -> Dict[str, Any]:
    """查询扫码会话状态（pending / approved / consumed / rejected / expired / revoked）。"""
    data = _request_json(
        'POST',
        f'{api_base()}/openapi/cli-login/session/detail',
        payload={'session_id': session_id, 'device_code': device_code},
    )
    body = data.get('data')
    if not isinstance(body, dict):
        raise ConnectorError('上游登录状态响应格式异常')
    return body


def exchange_token(session_id: str, device_code: str, private_key_pem: str) -> Dict[str, Any]:
    """用设备私钥签名换 access_token / refresh_token。"""
    url = f'{api_base()}/openapi/cli-login/session/token'
    payload = {'session_id': session_id, 'device_code': device_code}
    signed = build_signed_headers('POST', url, _encode_body(payload), session_id, private_key_pem)
    data = _request_json('POST', url, payload=payload, headers=signed)
    body = data.get('data')
    if not isinstance(body, dict) or not body.get('access_token'):
        raise ConnectorError('上游 token 交换失败（缺少 access_token）')
    return body


def invoke_skill(
    access_token: str,
    session_id: str,
    private_key_pem: str,
    *,
    skill_id: str,
    skill_version: str,
    action: str,
    fields: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """签名调用业务 skill，返回统一网关 ``data`` 节点（含 ``raw_result``）。"""
    url = f'{api_base()}/openapi/skill/invoke'
    payload = {**(fields or {}), 'skill_id': skill_id, '_skill_version': skill_version, 'action': action}
    body_bytes = _encode_body(payload)
    for attempt in range(_RATE_LIMIT_MAX_RETRIES):
        # 每次重签：签名含一次性 timestamp/nonce，429 后必须重新生成，不能重放旧头。
        signed = build_signed_headers('POST', url, body_bytes, session_id, private_key_pem)
        headers = {
            'Authorization': f'Bearer {access_token}',
            'X-TTSkill-Env': 'prod',
            **signed,
        }
        try:
            data = _request_json('POST', url, payload=payload, headers=headers)
            break
        except _RateLimited:
            if attempt == _RATE_LIMIT_MAX_RETRIES - 1:
                raise
            delay = min(_RATE_LIMIT_BACKOFF_SECONDS * (2**attempt), _RATE_LIMIT_BACKOFF_CAP)
            delay *= 1 + random.uniform(-_RATE_LIMIT_JITTER, _RATE_LIMIT_JITTER)
            logger.warning(
                '天天基金 skill 限流，{:.2f}s 后重新签名重试（{}/{}）',
                delay,
                attempt + 1,
                _RATE_LIMIT_MAX_RETRIES - 1,
            )
            time.sleep(delay)
    body = data.get('data')
    if not isinstance(body, dict):
        raise ConnectorError('上游 skill 响应格式异常')
    return body


def unwrap_result(data: Dict[str, Any]) -> Dict[str, Any]:
    """取 ``raw_result.body``；HTTP/业务失败转 :class:`ConnectorError`（不含原文）。"""
    raw = data.get('raw_result')
    if not isinstance(raw, dict):
        raise ConnectorError('上游 skill 响应缺少 raw_result')
    status = raw.get('status_code')
    body = raw.get('body')
    if status not in (None, 200):
        logger.warning('天天基金 skill 网关返回非成功状态（status_code={}）', status)
        raise ConnectorError('天天基金服务暂时不可用，请稍后重试')
    if not isinstance(body, dict):
        raise ConnectorError('上游 skill 返回体格式异常')
    if body.get('success') is False:
        error = str(body.get('firstError') or '上游业务返回失败')
        raise ConnectorError(f'上游业务失败：{error[:120]}')
    return body
