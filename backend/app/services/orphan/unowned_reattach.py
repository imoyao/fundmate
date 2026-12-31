# -*- coding: utf-8 -*-
"""#3126 无归属组「核对并立即挂回」的写路径（与被动夜间回填互补）。

为什么单独开一个模块：``dangling_ref_service.py`` / ``dangling_ref_unowned_service.py``
都被体量守卫冻结，而这里需要把「无归属 + 唯一候选」这一格从死胡同变成可点的出口。

安全边界（比域 F 的 ``reattach_transactions`` 更严，不是更松）：
1. 只接受 ``unowned_condition`` 命中、且 ``is_income`` 非真、``covered_position_id``
   为空的流水——已经挂回 / 已归置 / 收益类一行都不许再动；
2. 目标持仓**由服务层现算**：同账本、同标的、恰好 1 条候选，且必须等于调用方传来的
   ``target_position_id``。前端拿到的 ``candidates`` 只是提示，不是授权；
3. 写入收口到 ``attach_and_finalize``：清 ``entry_status``、按需重算、写审计，
   重算过 ``assert_recompute_keeps_position`` 闸门——有份额却被算到 0 时整批 400。

预览与写入共用同一套装载与唯一候选校验，避免「预览说能挂、点确认却 400」。
"""

from sqlalchemy.orm import Session

from app.domains.positions.models import Position
from app.domains.transactions.models import Transaction
from app.services.dangling.dangling_identity import (
    identity_count,
    name_symbol_index,
    position_candidates,
    unowned_condition,
)
from app.services.dangling.dangling_ref_service import (
    _assess_safety,
    _load_target,
    _normalize_ids,
    _pos_brief,
)
from app.services.orphan.reattach_recompute import attach_and_finalize


def _load_unowned(db: Session, family_id: int, ids: list[int]) -> list[Transaction]:
    rows = (
        db.query(Transaction)
        .filter(
            unowned_condition(family_id),
            Transaction.id.in_(ids),
            Transaction.is_income.isnot(True),
            Transaction.covered_position_id.is_(None),
        )
        .all()
    )
    found = {t.id: t for t in rows}
    missing = [i for i in ids if i not in found]
    if missing:
        raise ValueError(f'以下流水已不处于无归属状态，不能再次挂回：{missing}')
    return [found[i] for i in ids]


def _unique_target(db: Session, family_id: int, txns: list[Transaction]) -> Position:
    """现算唯一候选；不信任前端传来的候选列表。"""
    ledger_id = txns[0].ledger_id
    if ledger_id is None:
        raise ValueError('流水没有账本，无法判定挂回目标')
    if any(t.ledger_id != ledger_id for t in txns):
        raise ValueError('组内流水账本不一致，不能整组挂回同一持仓')
    if any(not t.symbol for t in txns):
        raise ValueError('组内流水缺标的代码，请先补全再挂回')
    if identity_count(txns, name_symbol_index(db, family_id)) != 1:
        raise ValueError('组内流水混了多个标的，请按标的分别处理')
    positions = db.query(Position).filter(Position.family_id == family_id, Position.ledger_id == ledger_id).all()
    asset_type = next((t.asset_type for t in txns if t.asset_type), None)
    cands, _ = position_candidates(positions, txns[0].symbol, asset_type)
    if len(cands) != 1:
        raise ValueError(f'同账本同标的持仓有 {len(cands)} 条，系统不会替你选；只有唯一候选才能挂回')
    return cands[0]


def _checked_target(db: Session, family_id: int, txns: list[Transaction], target_position_id) -> Position:
    target = _unique_target(db, family_id, txns)
    if target.id != target_position_id:
        raise ValueError('目标持仓与系统算出的唯一候选不一致，请刷新后重试')
    return _load_target(db, family_id, target.id)


def preview_unowned_reattach(db: Session, family_id: int, transaction_ids, target_position_id) -> dict:
    """只读预览：返回与域 F 相同的 ``DanglingRefPreview`` 形状。"""
    txns = _load_unowned(db, family_id, _normalize_ids(transaction_ids))
    target = _checked_target(db, family_id, txns, target_position_id)
    safe, warnings, q_before, q_if, delta = _assess_safety(txns, target)
    return {
        'txn_count': len(txns),
        'target_position': _pos_brief(target),
        'quantity_before': q_before,
        'quantity_if_recomputed': q_if,
        'delta': delta,
        'safe': safe,
        'warnings': warnings,
    }


def reattach_unowned(
    db: Session,
    family_id: int,
    transaction_ids,
    target_position_id,
    reason=None,
    operator=None,
) -> dict:
    """核对后写回：指针 + 份额（闸门）+ 审计，一次事务由调用方收口。"""
    txns = _load_unowned(db, family_id, _normalize_ids(transaction_ids))
    target = _checked_target(db, family_id, txns, target_position_id)
    return attach_and_finalize(
        db,
        family_id,
        txns,
        target,
        recompute=True,
        reason=reason,
        operator=operator,
    )
