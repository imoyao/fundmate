# -*- coding: utf-8 -*-
"""DCR 注册集合的真相源与漂移自愈（2026-12-10 事故通用解）。

问题：``client_id`` 一旦注册，回调地址集合就固化在上游；而本地回调候选随
``MCP_OAUTH_REDIRECT_URIS`` / 用户访问源变化。此前库里只存 client_id，
配置改了也不会重新注册，于是 authorize 被上游以 ``invalid_redirect_uri``
拒绝——用户看到一个没法自救的错误页，我们只能手工删库行。

不变量：**发起授权前，当前配置里的每一条回调地址都已在上游注册**。
做法是随 client_id 一起存下注册时的集合；每次取 id 比对，漂移就自动重新
DCR 并原子更新同一行，同时把该 provider 的旧凭据标记成需要重连（新
client_id 与旧 refresh_token 不兼容，且上游未提供 RFC 7592 更新端点）。

只做存取与比对，不碰 HTTP 实现：``http_post`` 由编排层注入，避免循环导入。
"""

import json
import os
from typing import Any, Callable, Dict, Optional, Tuple

from loguru import logger
from sqlalchemy import update

from app.core.db_factory import user_session_factory
from app.core.time_utils import now_shanghai
from app.models.mcp_oauth_client import McpOAuthClient
from app.models.user_mcp_credential import UserMcpCredential
from app.services.mcp.errors import McpAuthError

#: 凭据上的失败标记：前端 connectionState 据此翻到「需要重新连接」
STALE_ERROR_KIND = 'oauth_registry_drift'


def _decode(raw: Optional[str]) -> Optional[Tuple[str, ...]]:
    """库里 JSON → 集合；NULL = 老行（注册时没记集合），按漂移处理。"""
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return None
    if not isinstance(data, list) or not data or not all(isinstance(x, str) and x for x in data):
        return None
    return tuple(dict.fromkeys(data))


def read_registration(provider: str) -> Tuple[Optional[str], Optional[Tuple[str, ...]]]:
    """读 ``(client_id, 注册时的回调集合)``；没有行 / 老行返回空值。"""
    if not provider:
        return None, None
    db = user_session_factory()()
    try:
        row = db.query(McpOAuthClient).filter(McpOAuthClient.provider == provider).first()
        if row is None:
            return None, None
        return row.client_id, _decode(row.registered_redirect_uris)
    finally:
        db.close()


def save_registration(provider: str, client_id: str, redirect_uris: Tuple[str, ...]) -> str:
    """原子写入注册结果；并发下保留先写者（两个 id 都有效，但库里只留一行）。"""
    if not provider or not client_id or not redirect_uris:
        raise ValueError('provider / client_id / redirect_uris 不能为空')
    raw = json.dumps(list(dict.fromkeys(redirect_uris)), ensure_ascii=False)
    registered_at = now_shanghai().replace(tzinfo=None)
    db = user_session_factory()()
    try:
        row = db.query(McpOAuthClient).filter(McpOAuthClient.provider == provider).first()
        if row is None:
            db.add(
                McpOAuthClient(
                    provider=provider,
                    client_id=client_id,
                    registered_redirect_uris=raw,
                    registered_at=registered_at,
                )
            )
        else:
            row.client_id = client_id
            row.registered_redirect_uris = raw
            row.registered_at = registered_at
        db.commit()
        # 提交后回读：唯一键竞态下别把「我以为写进去的 id」当成真相。
        final = db.query(McpOAuthClient.client_id).filter(McpOAuthClient.provider == provider).scalar()
        return final or client_id
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def mark_credentials_stale(provider: str) -> int:
    """换 id 后把该 provider 的存量 OAuth 凭据标为过期，引导用户重连。

    refresh_token 绑定注册时的 client_id，换 id 后刷新必然 ``invalid_grant``。
    与其让用户等下一次调用拿到看不懂的错误，不如当场把卡片翻成 problem 态。
    """
    if not provider:
        return 0
    db = user_session_factory()()
    try:
        result = db.execute(
            update(UserMcpCredential)
            .where(
                UserMcpCredential.provider == provider,
                UserMcpCredential.auth_type == 'oauth2',
                UserMcpCredential.status == 'active',
            )
            .values(status='expired', last_error_kind=STALE_ERROR_KIND)
        )
        db.commit()
        return result.rowcount or 0
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def ensure_registration(
    config: Any,
    http_post: Callable[..., Dict[str, Any]],
) -> str:
    """取 client_id：env 预置 > 集合一致的老注册 > 重新 DCR（自愈）。

    env 预置的 id 由外部登记，本地无从知道它的集合，按调用方的责任保留原样；
    其余情况只要注册集合与当前配置不同就重注册——不再要求人工删库行。
    """
    preset = (os.getenv(f'MCP_{config.name.upper()}_CLIENT_ID') or '').strip()
    if preset:
        return preset

    wanted = config.redirect_uris()
    stored, registered = read_registration(config.name)
    if stored and registered is not None and registered == wanted:
        return stored

    payload = http_post(
        config.registration_endpoint,
        {
            'redirect_uris': list(wanted),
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
    final = save_registration(config.name, client_id, wanted)
    if stored and final != stored:
        affected = mark_credentials_stale(config.name)
        logger.info(f'MCP OAuth 注册集合已更新：{config.name} 旧凭据 {affected} 条需重连')
    return final
