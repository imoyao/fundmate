# -*- coding: utf-8 -*-
"""扫码登录临时会话的加密存取（``connector_login_sessions`` 唯一读写方）。

写路径用独立短事务（``user_session_factory``），不并入请求级会话：扫码换 token
涉及多次上游网络调用，不能持有数据库写锁；且会话轮询可能跨进程。

设备私钥/device_code 与凭据同口径 Fernet 加密（复用 ``user_credentials`` 的
密钥版本与加解密），明文只在本模块返回给调用方时存在瞬间。
"""

from datetime import datetime
from typing import Any, Dict, Optional

from app.core.db_factory import user_session_factory
from app.core.time_utils import now_shanghai
from app.models.connector_login_session import ConnectorLoginSession
from app.services.mcp.user_credentials import (
    CredentialCorrupt,
    current_key_version,
    decrypt_payload,
    encrypt_payload,
)


def _naive_now() -> datetime:
    return now_shanghai().replace(tzinfo=None)


def create_login_session(
    user_id: int,
    provider: str,
    session_id: str,
    state: Dict[str, Any],
    *,
    expires_at: Optional[datetime] = None,
) -> None:
    """落一条 pending 会话（state 整体加密）。"""
    version = current_key_version()
    cipher = encrypt_payload(state, version)
    db = user_session_factory()()
    try:
        row = ConnectorLoginSession(
            user_id=user_id,
            provider=provider,
            session_id=session_id,
            status='pending',
            cipher_text=cipher,
            key_version=version,
            expires_at=expires_at.replace(tzinfo=None) if expires_at else None,
        )
        db.add(row)
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _to_dict(row: ConnectorLoginSession) -> Dict[str, Any]:
    return {
        'user_id': row.user_id,
        'provider': row.provider,
        'session_id': row.session_id,
        'status': row.status,
        'state': decrypt_payload(row.cipher_text, row.key_version),
        'key_version': row.key_version,
        'expires_at': row.expires_at,
    }


def load_login_session(user_id: int, provider: str, session_id: str) -> Optional[Dict[str, Any]]:
    """按 ``(user_id, provider, session_id)`` 读会话；不存在返回 None（不跨用户）。"""
    db = user_session_factory()()
    try:
        row = (
            db.query(ConnectorLoginSession)
            .filter(
                ConnectorLoginSession.user_id == user_id,
                ConnectorLoginSession.provider == provider,
                ConnectorLoginSession.session_id == session_id,
            )
            .first()
        )
        if row is None:
            return None
        try:
            return _to_dict(row)
        except CredentialCorrupt:
            return {
                'user_id': row.user_id,
                'provider': row.provider,
                'session_id': row.session_id,
                'status': 'error',
                'state': {},
                'key_version': row.key_version,
                'expires_at': row.expires_at,
            }
    finally:
        db.close()


def mark_login_session(session_id: str, status: str) -> None:
    """更新会话状态（仅按 session_id 更新；调用方已通过归属校验）。"""
    if not session_id:
        return
    db = user_session_factory()()
    try:
        (
            db.query(ConnectorLoginSession)
            .filter(ConnectorLoginSession.session_id == session_id)
            .update({'status': status}, synchronize_session=False)
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def is_expired(session: Dict[str, Any]) -> bool:
    expires_at = session.get('expires_at')
    return bool(expires_at and expires_at <= _naive_now())


def clear_pending_sessions(user_id: int, provider: str) -> int:
    """清理该用户在某连接器的未完成会话（断开连接/重新发起登录时用）。"""
    db = user_session_factory()()
    try:
        count = (
            db.query(ConnectorLoginSession)
            .filter(
                ConnectorLoginSession.user_id == user_id,
                ConnectorLoginSession.provider == provider,
                ConnectorLoginSession.status == 'pending',
            )
            .delete(synchronize_session=False)
        )
        db.commit()
        return int(count or 0)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
