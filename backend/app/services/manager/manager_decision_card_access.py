# -*- coding: utf-8 -*-
"""私人决策卡数据库层授权判定与审核流程（#4157，设计稿 §7）。

## 唯一信任边界

本模块读写 ``user`` 域的 ``manager_decision_card_access`` 与
``manager_decision_card_audit``，是 ``audience='private'`` 的**唯一**放行依据：
- 无行 / ``pending`` / ``rejected`` / ``revoked`` / 过期 ⇒ fail-closed；
- **与付费等级、家庭角色完全解耦**：付费用户也不自动获得资格；
- 审核人由 env ``MANAGER_DECISION_CARD_REVIEWER_USER_IDS`` 白名单指定，
  未配置时审核端点不可用（同样 fail-closed）。

`strip_for_audience` 仍是渲染裁剪唯一出口；本模块只回答「能不能按 private 渲染」。
"""

from __future__ import annotations

import os
from datetime import datetime
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from app.core.exceptions import ErrorCode, SBException
from app.core.time_utils import as_shanghai, now_shanghai
from app.models.manager_decision_card_access import (
    ACCESS_BASES,
    BASIS_MANUAL,
    STATUS_APPROVED,
    STATUS_PENDING,
    STATUS_REJECTED,
    STATUS_REVOKED,
    ManagerDecisionCardAccess,
)
from app.models.manager_decision_card_audit import (
    ACTION_APPROVE,
    ACTION_REJECT,
    ACTION_REQUEST,
    ACTION_REVOKE,
    ManagerDecisionCardAudit,
)

ENV_REVIEWER_IDS = 'MANAGER_DECISION_CARD_REVIEWER_USER_IDS'
DECISIONS = (ACTION_APPROVE, ACTION_REJECT, ACTION_REVOKE)
DENIED_MESSAGE = '私人决策卡未获授权，请等待审核'


def _bad(message: str, status_code: int) -> SBException:
    return SBException(code=ErrorCode.FORBIDDEN.code, message=message, status_code=status_code)


def reviewer_user_ids() -> tuple:
    """解析审核人 user_id 白名单；未配置或非法值一律空元组（fail-closed）。"""
    raw = (os.getenv(ENV_REVIEWER_IDS) or '').strip()
    ids = set()
    for part in raw.split(','):
        part = part.strip()
        if part.isdigit() and int(part) > 0:
            ids.add(int(part))
    return tuple(sorted(ids))


def is_reviewer(user_id: int) -> bool:
    return int(user_id) in reviewer_user_ids()


def _iso(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat() if value else None


def _to_db_time(value: Optional[datetime]) -> Optional[datetime]:
    """SQLite DateTime 列不保留时区：统一落东八区墙钟 naive，读回比较才不炸。"""
    return as_shanghai(value).replace(tzinfo=None) if value is not None else None


def _is_expired(value: Optional[datetime]) -> bool:
    return value is not None and as_shanghai(value) <= now_shanghai()


def get_access(user_db: Session, user_id: int) -> Dict[str, Any]:
    """当前授权态；到期当作未授权返回（不改写行，审核留痕保持原样）。"""
    row = user_db.query(ManagerDecisionCardAccess).filter(ManagerDecisionCardAccess.user_id == user_id).first()
    if row is None:
        return {
            'granted': False,
            'status': 'none',
            'basis': None,
            'request_note': None,
            'reviewer': None,
            'review_note': None,
            'decided_at': None,
            'expires_at': None,
        }
    expired = _is_expired(row.expires_at)
    return {
        'granted': row.status == STATUS_APPROVED and not expired,
        'status': 'expired' if expired else row.status,
        'basis': row.basis,
        'request_note': row.request_note,
        'reviewer': row.reviewer,
        'review_note': row.review_note,
        'decided_at': _iso(row.decided_at),
        'expires_at': _iso(row.expires_at),
    }


def require_private_access(user_db: Session, user_id: int) -> Dict[str, Any]:
    """私人决策卡放行守卫：未授权直接 403，不泄露任何代表作字段。"""
    state = get_access(user_db, user_id)
    if not state['granted']:
        raise _bad(DENIED_MESSAGE, 403)
    return state


def _append_audit(
    user_db: Session,
    *,
    user_id: int,
    action: str,
    basis: Optional[str],
    actor: Optional[str],
    note: Optional[str],
    expires_at: Optional[datetime] = None,
) -> None:
    user_db.add(
        ManagerDecisionCardAudit(
            user_id=user_id,
            action=action,
            basis=basis,
            actor=actor,
            note=note,
            expires_at=expires_at,
        )
    )


def request_access(user_db: Session, user_id: int, basis: str, note: Optional[str] = None) -> Dict[str, Any]:
    """用户提交申请；已授权时不降级，其他状态转为 pending 并追加审计行。"""
    if basis not in ACCESS_BASES:
        raise SBException(code=ErrorCode.INVALID_PARAMS.value[0], message=f'非法申请依据：{basis}', status_code=400)
    row = user_db.query(ManagerDecisionCardAccess).filter(ManagerDecisionCardAccess.user_id == user_id).first()
    if row is not None and row.status == STATUS_APPROVED and not _is_expired(row.expires_at):
        return get_access(user_db, user_id)
    if row is None:
        row = ManagerDecisionCardAccess(user_id=user_id, status=STATUS_PENDING, basis=basis)
        user_db.add(row)
    else:
        row.status = STATUS_PENDING
        row.basis = basis
        row.reviewer = None
        row.review_note = None
        row.decided_at = None
        row.expires_at = None
    row.request_note = note
    _append_audit(user_db, user_id=user_id, action=ACTION_REQUEST, basis=basis, actor=str(user_id), note=note)
    user_db.commit()
    return get_access(user_db, user_id)


def review_access(
    user_db: Session,
    *,
    target_user_id: int,
    decision: str,
    actor: int,
    basis: str = BASIS_MANUAL,
    note: Optional[str] = None,
    expires_at: Optional[datetime] = None,
) -> Dict[str, Any]:
    """审核决定（approve / reject / revoke）；只由视图层 env 白名单审核人调用。"""
    if decision not in DECISIONS:
        raise SBException(code=ErrorCode.INVALID_PARAMS.value[0], message=f'非法审核决定：{decision}', status_code=400)
    if basis not in ACCESS_BASES:
        raise SBException(code=ErrorCode.INVALID_PARAMS.value[0], message=f'非法授予依据：{basis}', status_code=400)
    if not is_reviewer(actor):
        raise _bad('审核人未获授权', 403)
    status = {
        ACTION_APPROVE: STATUS_APPROVED,
        ACTION_REJECT: STATUS_REJECTED,
        ACTION_REVOKE: STATUS_REVOKED,
    }[decision]
    row = user_db.query(ManagerDecisionCardAccess).filter(ManagerDecisionCardAccess.user_id == target_user_id).first()
    if row is None:
        row = ManagerDecisionCardAccess(user_id=target_user_id, status=status)
        user_db.add(row)
    row.status = status
    row.basis = basis
    row.reviewer = str(actor)
    row.review_note = note
    row.decided_at = now_shanghai()
    row.expires_at = _to_db_time(expires_at) if decision == ACTION_APPROVE else None
    _append_audit(
        user_db,
        user_id=target_user_id,
        action=decision,
        basis=basis,
        actor=str(actor),
        note=note,
        expires_at=row.expires_at,
    )
    user_db.commit()
    return get_access(user_db, target_user_id)
