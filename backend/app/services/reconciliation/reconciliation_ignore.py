# -*- coding: utf-8 -*-
"""差异的忽略与撤销（#3872）。

`POST /discrepancies/<id>/ignore/` 把行改成 ignored + 写审计；`DELETE` 是它的逆操作：
把差异放回待办队列、清掉忽略痕迹，并补一条 `unignore` 审计。

为什么单开一个模块：`reconciliation_service.py` 已被体量闸门冻结基线（只减不增），
视图层也冻结（`check_view_thickness`），而「忽略/撤销」既不属于「跑对账算差额」，
也不该让视图自己掌 ORM。视图只留入参解析与 404。
"""

import json
from datetime import datetime

from sqlalchemy.orm import Session

from app.domains.reconciliation.models import AdjustmentLog, ReconciliationDiscrepancy

# 撤销后允许回到的状态：待处理 / 已轧平。忽略只可能发生在这两种状态之后，
# 其它值（如 ignored 本身）一律回落 pending——撤销的语义就是「放回待办队列」。
_RESTORABLE_STATUSES = ('pending', 'cleared')


def ignore_discrepancy(
    db: Session,
    family_id: int,
    discrepancy_id: int,
    *,
    permanent: bool = False,
    reason: str | None = None,
    operator: int | None = None,
) -> dict | None:
    """忽略一条差异（临时或永久）。

    - 差异不存在或不属于本家庭 → None（视图层 404）
    - 临时（默认）：`is_permanent=False`，下期 run 的 upsert 会把状态重置回 pending
    - 永久：`is_permanent=True`，下期 run 不覆盖（逃生舱，靠本条撤销解锁）
    写 adjustment_logs 审计（用户主动操作，§5.5）。
    """
    disc = _find(db, family_id, discrepancy_id)
    if disc is None:
        return None
    before = {
        'status': disc.status,
        'is_permanent': disc.is_permanent,
        'diff': disc.diff,
        'symbol': disc.symbol,
    }
    disc.status = 'ignored'
    disc.is_permanent = permanent
    disc.ignored_reason = reason
    disc.ignored_at = datetime.utcnow()
    disc.ignored_by = operator
    db.add(
        AdjustmentLog(
            family_id=family_id,
            discrepancy_id=disc.id,
            run_id=disc.last_run_id,
            action='ignore_permanent' if permanent else 'ignore_temporary',
            before_json=json.dumps(before, ensure_ascii=False),
            reason=reason,
            operator=operator,
        )
    )
    db.flush()
    return {'id': disc.id, 'status': disc.status, 'is_permanent': disc.is_permanent}


def undo_ignore_discrepancy(
    db: Session, family_id: int, discrepancy_id: int, operator: int | None = None
) -> dict | None:
    """撤销一条差异的忽略（幂等）。

    - 差异不存在或不属于本家庭 → 返回 None（视图层 404，与 ignore 一致）
    - 当前不是 ignored → 返回 restored=False 不报错：用户想「不忽略」的意图已经达成，
      再报红字只会制造噪音（语义同 ghost-duplicate 的撤销）
    - 恢复状态取最近一次 ignore 审计里的 `before_json.status`（仅接受 pending/cleared），
      取不到回落 pending
    """
    disc = _find(db, family_id, discrepancy_id)
    if disc is None:
        return None
    if disc.status != 'ignored':
        return {'id': disc.id, 'status': disc.status, 'restored': False}

    before = {
        'status': disc.status,
        'is_permanent': disc.is_permanent,
        'diff': disc.diff,
        'symbol': disc.symbol,
    }
    disc.status = _status_before_ignore(db, disc)
    disc.is_permanent = False
    disc.ignored_reason = None
    disc.ignored_at = None
    disc.ignored_by = None
    db.add(
        AdjustmentLog(
            family_id=family_id,
            discrepancy_id=disc.id,
            run_id=disc.last_run_id,
            action='unignore',
            before_json=json.dumps(before, ensure_ascii=False),
            after_json=json.dumps({'status': disc.status, 'is_permanent': False}, ensure_ascii=False),
            operator=operator,
        )
    )
    db.flush()
    return {'id': disc.id, 'status': disc.status, 'restored': True}


def _find(db: Session, family_id: int, discrepancy_id: int) -> ReconciliationDiscrepancy | None:
    """按 id + 家庭归属取差异（跨家庭一律当不存在，避免越权读改）。"""
    return (
        db.query(ReconciliationDiscrepancy)
        .filter(
            ReconciliationDiscrepancy.id == discrepancy_id,
            ReconciliationDiscrepancy.family_id == family_id,
        )
        .first()
    )


def _status_before_ignore(db: Session, disc: ReconciliationDiscrepancy) -> str:
    """忽略前这条差异是什么状态（读最近一次 ignore 审计的 before_json）。"""
    log = (
        db.query(AdjustmentLog)
        .filter(
            AdjustmentLog.discrepancy_id == disc.id,
            AdjustmentLog.action.in_(('ignore_temporary', 'ignore_permanent')),
        )
        .order_by(AdjustmentLog.id.desc())
        .first()
    )
    if log and log.before_json:
        try:
            status = json.loads(log.before_json).get('status')
        except (AttributeError, TypeError, ValueError):
            status = None
        if status in _RESTORABLE_STATUSES:
            return status
    return 'pending'
