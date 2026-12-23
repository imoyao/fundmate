# -*- coding: utf-8 -*-
"""转托管成组流水的生命周期：成组删除、孤立腿识别、编辑保护。

转托管在库里是共享 ``link_group_id`` 的两条流水（转出 ``sell`` + 转入 ``buy``），
读侧由 ``conversion_meta.transfer_meta`` 折叠展示。两腿必须同生共死：

- 只删一条会留下另一条「无配对」的腿，按份额重算会多出一笔虚假的买入/卖出，
  对账口径再无逻辑能把它们区分开；
- 历史脏数据里已经存在只有单腿的残留（如 160723 的孤立转入 68 份），这些行
  按「残留清理」处理：删除时提示并移除，不假装它还能配对。

所以删除口径是：**完整组 → 一个事务内删除全部腿并重算所有涉及持仓；
孤立腿 → 仅删除该腿并提示这是残留清理**。编辑口径：转托管腿字段互相耦合
（份额/价格/日期/两端持仓），单腿改写必然破坏配对，一律拒绝并给出处理方式。
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.domains.transactions.models import Transaction
from app.services.conversion_meta import transfer_meta
from app.services.position_service import PositionService


@dataclass(frozen=True)
class TransferGroupDeleteResult:
    deleted_count: int
    is_transfer_group: bool
    orphan_leg: bool
    group_no: str | None
    affected_position_ids: tuple[int, ...]

    def as_dict(self) -> dict:
        return {
            'deleted_count': self.deleted_count,
            'is_transfer_group': self.is_transfer_group,
            'orphan_leg': self.orphan_leg,
            'group_no': self.group_no,
            'affected_position_ids': list(self.affected_position_ids),
        }


def is_transfer_leg(txn) -> bool:
    """该流水是否转托管腿（与读侧 `transfer_meta` 同口径）。"""
    return bool(transfer_meta(txn)) and bool(getattr(txn, 'link_group_id', None))


def transfer_group_members(db: Session, txn) -> list[Transaction]:
    """返回与 ``txn`` 同组的全部转托管腿（含自身）；非转托管行只返回自身。"""
    if not is_transfer_leg(txn):
        return [txn]
    rows = (
        db.query(Transaction)
        .filter(
            Transaction.link_group_id == txn.link_group_id,
            Transaction.family_id == txn.family_id,
        )
        .order_by(Transaction.id.asc())
        .all()
    )
    return [row for row in rows if transfer_meta(row)] or [txn]


def delete_transaction_with_group(db: Session, txn: Transaction) -> TransferGroupDeleteResult:
    """删除流水；若为转托管腿则连同同组全部腿一起删除，并重算涉及持仓。

    调用方负责事务提交/回滚与可见性校验。返回删除条数、是否成组、是否孤立残留
    以及涉及的持仓 id，供响应体给出准确提示。
    """
    transfer_leg = is_transfer_leg(txn)
    members = transfer_group_members(db, txn) if transfer_leg else [txn]
    recompute_types = {'buy', 'sell', 'deposit', 'withdraw', 'split'}
    position_ids = sorted(
        {
            int(m.position_id)
            for m in members
            if m.position_id and (transfer_leg or m.txn_type in recompute_types)
        }
    )
    meta = transfer_meta(txn) if transfer_leg else None
    group_no = meta.get('group_no') if isinstance(meta, dict) else None

    for member in members:
        db.delete(member)
    db.flush()

    for pid in position_ids:
        # 逐持仓重算：转托管两端各自按剩余流水决定清仓 / 复活 / 删除空行。
        PositionService.recompute_position_from_transactions(db, pid)

    return TransferGroupDeleteResult(
        deleted_count=len(members),
        is_transfer_group=transfer_leg,
        orphan_leg=transfer_leg and len(members) == 1,
        group_no=group_no,
        affected_position_ids=tuple(position_ids),
    )


def delete_transactions_with_groups(db: Session, txns, *, exclude_position_id: int | None = None) -> tuple[int, tuple[int, ...]]:
    """按给定流水集合删除，转托管腿连带整组删除并重算对端持仓（持仓删除入口用）。"""
    seed = list(txns)
    if not seed:
        return 0, ()
    group_ids = {t.link_group_id for t in seed if is_transfer_leg(t)}
    by_id = {t.id: t for t in seed}
    if group_ids:
        extras = (
            db.query(Transaction)
            .filter(
                Transaction.family_id == seed[0].family_id,
                Transaction.link_group_id.in_(group_ids),
            )
            .all()
        )
        for row in extras:
            if is_transfer_leg(row):
                by_id[row.id] = row
    position_ids = sorted(
        {
            int(t.position_id)
            for t in by_id.values()
            if t.position_id and int(t.position_id) != exclude_position_id
        }
    )
    for row in by_id.values():
        db.delete(row)
    db.flush()
    for pid in position_ids:
        PositionService.recompute_position_from_transactions(db, pid)
    return len(by_id), tuple(position_ids)


def delete_position_transactions(db: Session, position, *, ledger_id=None, fallback_identity: bool = True) -> int:
    """删除持仓名下全部流水；转托管腿连带整组删除并重算对端持仓。"""
    query = db.query(Transaction).filter(Transaction.position_id == position.id)
    if ledger_id is not None:
        query = query.filter(Transaction.ledger_id == ledger_id)
    rows = query.all()
    if not rows and fallback_identity:
        from app.services.position_txn_read import query_transactions_by_identity  # noqa: PLC0415

        rows = query_transactions_by_identity(db, position).all()
    if not rows:
        return 0
    deleted, _ = delete_transactions_with_groups(db, rows, exclude_position_id=position.id)
    return deleted


def transfer_edit_block_message(txn) -> str | None:
    """转托管腿不允许单腿编辑时返回可执行提示；非转托管行返回 ``None``。"""
    if not is_transfer_leg(txn):
        return None
    meta = transfer_meta(txn) or {}
    role = '转出' if meta.get('role') == 'out' else '转入'
    return (
        f'这条记录是转托管的{role}腿，不能单独修改（会破坏转出/转入的配对）。'
        '如需更正，请到「交易记录」删除整组转托管后重新录入。'
    )


__all__ = [
    'TransferGroupDeleteResult',
    'delete_transaction_with_group',
    'delete_transactions_with_groups',
    'is_transfer_leg',
    'transfer_edit_block_message',
    'transfer_group_members',
]
