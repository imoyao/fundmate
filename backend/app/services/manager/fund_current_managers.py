# -*- coding: utf-8 -*-
"""基金「当前在任经理」判据（单一实现，供基金详情读侧共用）。

## 为什么独立成模块

- ``fund_managers`` 只是**历史关联**（东财全量经理表不区分现任 / 曾任），
  在任与否只能看 ``manager_tenures``（``end_date IS NULL``，见
  :class:`app.domains.funds.models.ManagerTenure` 注释）；
- ``fund_profile._managers_of`` 与 ``manager_profile`` 等读侧都要同一份口径，
  各写一遍必然漂移。

## 失败语义：拿不到任期行 ≠「没人管」

该基金**一条任期行都没有**时（jjjl 逐只 F10 抓取，只覆盖目标池），返回
``None`` 表示「无法判定」，调用方应退回关联表或标未知，**不得把它们当成在任**，
也不得因此把经理列表清空（会让未回填基金整批显示「—」）。
"""

from __future__ import annotations

from typing import Optional, Set

from sqlalchemy.orm import Session


def current_manager_ids(db: Session, fund_id: int) -> Optional[Set[int]]:
    """该基金当前在任的经理 id 集合；无任何任期行时返回 ``None``（无法判定）。"""
    from app.domains.funds.models import ManagerTenure

    rows = (
        db.query(ManagerTenure.mgr_id, ManagerTenure.end_date, ManagerTenure.current)
        .filter(ManagerTenure.fund_id == fund_id)
        .all()
    )
    if not rows:
        return None
    return {mgr_id for mgr_id, end_date, current in rows if end_date is None or current}


def active_from_tenure(tenure) -> Optional[bool]:
    """有任期段时「未写卸任日」为在任；无任期段（从未回填）返回 ``None``（未知）。"""
    if tenure is None:
        return None
    return tenure.end_date is None


__all__ = ['active_from_tenure', 'current_manager_ids']
