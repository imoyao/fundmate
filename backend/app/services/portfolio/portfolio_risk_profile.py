# -*- coding: utf-8 -*-
"""组合风险偏好解析（#1943 P1）：作用域 → 目标区间（唯一出口）。

风险偏好挂在 ``portfolios.risk_profile``（用户自述，可空）。**只有落到某个具体组合
时才谈得上「这一篮子的目标区间」**：

| 作用域 | 风险偏好来源 | 说明 |
|---|---|---|
| 组合档（``portfolio_id``） | 该组合自己的 ``risk_profile`` | 唯一说得通的 |
| 账户档（``ledger_id``） | 该账户所属组合（``Ledger.portfolio_id``）的 | 账户继承组合的偏好 |
| 家庭档（都不传） | **不解析** | 家庭跨多个组合，各组合偏好可不同，拿一个去判全体就是错数 |

解析不到（未设 / 家庭档 / 无归属组合）⇒ ``None``，由诊断侧记「数据不足」，
绝不替用户选一档（D202：存量行留 NULL 就是等用户自己填）。
"""

from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from app.domains.ledgers.models import Ledger
from app.domains.portfolios.models import Portfolio


def _profile_of(db: Session, portfolio_id: Optional[int], family_id: int) -> Optional[str]:
    if portfolio_id is None:
        return None
    row = (
        db.query(Portfolio.risk_profile)
        .filter(
            Portfolio.id == portfolio_id,
            Portfolio.family_id == family_id,
            Portfolio.is_deleted.is_(False),
        )
        .first()
    )
    return (row[0] or None) if row else None


def resolve_risk_profile(
    db: Session,
    family_id: int,
    *,
    ledger_id: Optional[int] = None,
    portfolio_id: Optional[int] = None,
) -> Optional[str]:
    """作用域 → 风险偏好（``conservative`` / ``balanced`` / ``aggressive``）；解析不到 None。"""
    if portfolio_id is not None:
        return _profile_of(db, portfolio_id, family_id)
    if ledger_id is not None:
        row = db.query(Ledger.portfolio_id).filter(Ledger.id == ledger_id, Ledger.family_id == family_id).first()
        return _profile_of(db, row[0] if row else None, family_id)
    # 家庭档：跨多个组合，不解析（见模块 docstring）
    return None


__all__ = ['resolve_risk_profile']
