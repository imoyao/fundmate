# -*- coding: utf-8 -*-
"""可转债转股候选的扫描与「不是转股」忽略记录（#3644）。

#3607 把转股入账口径定为 `book_value_carryover`，并落地了 `plan_carryover` /
`apply_carryover` / `undo_carryover` —— 但入口只有 CLI（`app.tools.fix_bond_conversion_carryover`）。
本模块补上界面需要的两层：

1. **扫描**：把「同日、同账本、`withdraw` + `deposit`、两个不同标的」配成对，
   逐对跑 `plan_carryover`。**判据只有一份**——面值守恒写在 service 里，
   这里不另算容差（#3608 的教训：同一判断两套容差，落在缝隙里的数据两侧都看不见）。
2. **忽略**：用户看过一对、判断「这不是转股」⇒ 记一条 `bond_conversion_ignores`，
   下次扫描不再提示。幂等键是**两条腿的流水身份**，不是内容指纹（见模型注释）。

WHY 候选不落库：它是**实时派生**的——流水金额一改、持仓均价一补，候选就该跟着变。
落一张候选表只会引入「谁负责让它过期」这个问题，而它本来可以不存在；
忽略记录相反，必须落库：它承载的是用户的判断，重算不出来。
"""

import json
from collections import defaultdict
from datetime import date
from typing import Any

from loguru import logger
from sqlalchemy.orm import Session

from app.core.time_utils import now_shanghai
from app.domains.reconciliation.models import BondConversionIgnore
from app.domains.transactions.dates import txn_day
from app.domains.transactions.models import Transaction
from app.services.bond.bond_conversion_carryover import BOND_OUT_TYPE, STOCK_IN_TYPE, plan_carryover
from app.services.ghost.ghost_display_name import ghost_display_names

#: 单家庭忽略记录上限（与 `ghost_duplicate_service.MAX_IGNORES_PER_FAMILY` 同口径）。
#: 忽略表只增不改；真实量级是「个位数」，设 200 是给异常留余量。
#: 超过时**拒绝新的忽略**（而不是静默丢弃），并把已忽略清单交给用户自行撤销。
MAX_IGNORES_PER_FAMILY = 200

#: 同 (账本, 日期) 桶内的配对上界。转股是「一笔债换一只股」，正常桶内各 1 条；
#: 同日同账本出现大量 `withdraw`（如批量卖出转债）时，笛卡尔积会白跑成百上千次
#: `plan_carryover`。超界即跳过该桶并记日志——宁可少提示，也不让一次刷新卡住。
MAX_PAIRS_PER_BUCKET = 200


def pair_key(bond_id: int, stock_id: int) -> str:
    """两腿的有序对（债腿在前）：忽略记录的幂等键。"""
    return f'{int(bond_id)}:{int(stock_id)}'


def _parse_pair_key(key: str) -> tuple[int, int] | None:
    bond_part, _, stock_part = (key or '').partition(':')
    if not bond_part.isdigit() or not stock_part.isdigit():
        return None
    return int(bond_part), int(stock_part)


def _bucket_transactions(db: Session, family_id: int) -> dict[tuple[int, date], dict[str, list[Transaction]]]:
    """未成组的 `withdraw` / `deposit` 按 (账本, 归属日) 分桶。

    已带 `link_group_id` 的直接排除：那两条腿已经被结转（或别的业务成组）过，
    再当候选提示等于让人重复确认一件已经做完的事。
    """
    rows = (
        db.query(Transaction)
        .filter(
            Transaction.family_id == family_id,
            Transaction.txn_type.in_((BOND_OUT_TYPE, STOCK_IN_TYPE)),
            Transaction.link_group_id.is_(None),
        )
        .all()
    )
    buckets: dict[tuple[int, date], dict[str, list[Transaction]]] = defaultdict(lambda: {'out': [], 'in': []})
    for txn in rows:
        day = txn_day(txn)
        if day is None:
            continue
        side = 'out' if txn.txn_type == BOND_OUT_TYPE else 'in'
        buckets[(txn.ledger_id, day)][side].append(txn)
    return buckets


def scan_candidates(
    db: Session,
    family_id: int,
    *,
    ledger_id: int | None = None,
    days: set[date] | None = None,
) -> list[dict]:
    """适用候选（不扣忽略），按日期倒序；可按账本/归属日集合收窄（导入后自动识别用）。

    每条 = `plan_carryover` 的返回值 + `pair_key` / `ledger_id` / 两腿展示名。
    `applicable=False` 的配对**不出现在结果里**：它们要么不是转股（面值不守恒），
    要么已无可结转的成本——提示一个点不动的按钮只会制造噪音。
    """
    buckets = _bucket_transactions(db, family_id)
    candidates: list[dict] = []
    txn_by_id: dict[int, Transaction] = {}
    for (bucket_ledger_id, _day), sides in sorted(buckets.items(), key=lambda kv: kv[0][1], reverse=True):
        if ledger_id is not None and bucket_ledger_id != ledger_id:
            continue
        if days is not None and _day not in days:
            continue
        outs, ins = sides['out'], sides['in']
        if not outs or not ins:
            continue
        if len(outs) * len(ins) > MAX_PAIRS_PER_BUCKET:
            logger.info(
                '转股候选扫描跳过桶 ledger={} day={}：{} 条 withdraw x {} 条 deposit 超出配对上界',
                bucket_ledger_id,
                _day,
                len(outs),
                len(ins),
            )
            continue
        for bond in outs:
            for stock in ins:
                plan = plan_carryover(db, family_id, bond_txn_id=bond.id, stock_txn_id=stock.id)
                if not plan['applicable']:
                    continue
                plan['pair_key'] = pair_key(bond.id, stock.id)
                plan['ledger_id'] = bucket_ledger_id
                candidates.append(plan)
                txn_by_id[bond.id] = bond
                txn_by_id[stock.id] = stock

    if candidates:
        pairs = [
            [txn_by_id[c['bond_transaction_id']], txn_by_id[c['stock_transaction_id']]]
            for c in candidates
            if c['bond_transaction_id'] in txn_by_id and c['stock_transaction_id'] in txn_by_id
        ]
        names = ghost_display_names(db, family_id, pairs)
        for cand in candidates:
            cand['bond_name'] = names.get(cand['bond_transaction_id'])
            cand['stock_name'] = names.get(cand['stock_transaction_id'])
    return candidates


def ignored_pair_keys(db: Session, family_id: int) -> set[str]:
    """已忽略的配对键集合。"""
    rows = db.query(BondConversionIgnore.pair_key).filter(BondConversionIgnore.family_id == family_id).all()
    return {r[0] for r in rows}


def list_visible_candidates(db: Session, family_id: int) -> list[dict]:
    """扫描结果减去已忽略（列表页数据源）。"""
    ignored = ignored_pair_keys(db, family_id)
    return [c for c in scan_candidates(db, family_id) if c['pair_key'] not in ignored]


def list_ignores(db: Session, family_id: int) -> list[dict]:
    """已忽略清单（撤销入口的数据源）。快照坏了只降级展示，不影响撤销。"""
    rows = (
        db.query(BondConversionIgnore)
        .filter(BondConversionIgnore.family_id == family_id)
        .order_by(BondConversionIgnore.created_at.desc())
        .all()
    )
    result: list[dict] = []
    for row in rows:
        snapshot: dict[str, Any] = {}
        if row.snapshot_json:
            try:
                snapshot = json.loads(row.snapshot_json)
            except (TypeError, ValueError):
                logger.warning('转股忽略记录快照解析失败 id={}', row.id)
        parsed = _parse_pair_key(row.pair_key) or (None, None)
        result.append(
            {
                'id': row.id,
                'pair_key': row.pair_key,
                'bond_transaction_id': parsed[0],
                'stock_transaction_id': parsed[1],
                'bond_symbol': snapshot.get('bond_symbol'),
                'stock_symbol': snapshot.get('stock_symbol'),
                'bond_name': snapshot.get('bond_name'),
                'stock_name': snapshot.get('stock_name'),
                'day': snapshot.get('day'),
                'reason': row.ignored_reason,
                'ignored_at': row.ignored_at.isoformat() if row.ignored_at else None,
            }
        )
    return result


def _snapshot(cand: dict) -> str:
    return json.dumps(
        {
            'bond_symbol': cand.get('bond_symbol'),
            'stock_symbol': cand.get('stock_symbol'),
            'bond_name': cand.get('bond_name'),
            'stock_name': cand.get('stock_name'),
            'day': cand.get('day'),
            'bond_amount_before_cents': cand.get('bond_amount_before_cents'),
            'stock_amount_before_cents': cand.get('stock_amount_before_cents'),
        },
        ensure_ascii=False,
    )


def ignore_pair(
    db: Session,
    family_id: int,
    bond_txn_id: int,
    stock_txn_id: int,
    reason: str | None = None,
    operator: int | None = None,
) -> dict:
    """记下「这一对不是转股」（幂等）。

    幂等：同一对已忽略过 ⇒ 直接返回既有记录（`created=False`），不报错也不重复写。
    前端「点不是」与「刷新」可能重放，报错只会制造无意义的红字。

    快照取「当时扫描到的候选」：查不到不算错误（请求可能来自已过期的列表，
    比如流水刚被删），忽略仍然成立——用户确实表达了「这一对不要再提示」。
    """
    key = pair_key(bond_txn_id, stock_txn_id)
    existing = (
        db.query(BondConversionIgnore)
        .filter(BondConversionIgnore.family_id == family_id, BondConversionIgnore.pair_key == key)
        .first()
    )
    if existing:
        return {'id': existing.id, 'pair_key': existing.pair_key, 'created': False}

    total = db.query(BondConversionIgnore).filter(BondConversionIgnore.family_id == family_id).count()
    if total >= MAX_IGNORES_PER_FAMILY:
        raise ValueError(f'已忽略记录已达上限 {MAX_IGNORES_PER_FAMILY} 条，请先在已忽略清单中撤销部分记录')

    current = next((c for c in scan_candidates(db, family_id) if c['pair_key'] == key), None)
    row = BondConversionIgnore(
        family_id=family_id,
        pair_key=key,
        ignored_reason=reason,
        ignored_at=now_shanghai().replace(tzinfo=None),
        ignored_by=operator,
        snapshot_json=_snapshot(current) if current else None,
    )
    db.add(row)
    db.flush()
    from app.services.bond.bond_operation_annotation import stamp_conversion_annotation  # noqa: PLC0415

    stamp_conversion_annotation(
        db,
        bond_txn_id,
        stock_txn_id,
        status='rejected',
        origin='auto_detect',
        rule='bond_convert.ignored',
        evidence={'reason': reason} if reason else None,
    )
    return {'id': row.id, 'pair_key': row.pair_key, 'created': True}


def undo_ignore_by_id(db: Session, family_id: int, ignore_id: int) -> bool:
    """按记录 id 撤销忽略（幂等：已不存在返回 False，不报 404）。"""
    deleted = (
        db.query(BondConversionIgnore)
        .filter(BondConversionIgnore.id == ignore_id, BondConversionIgnore.family_id == family_id)
        .delete(synchronize_session=False)
    )
    return bool(deleted)


def undo_ignore_by_pair(db: Session, family_id: int, bond_txn_id: int, stock_txn_id: int) -> bool:
    """按配对撤销忽略（幂等，语义同 id 版）。"""
    deleted = (
        db.query(BondConversionIgnore)
        .filter(
            BondConversionIgnore.family_id == family_id,
            BondConversionIgnore.pair_key == pair_key(bond_txn_id, stock_txn_id),
        )
        .delete(synchronize_session=False)
    )
    return bool(deleted)


__all__ = [
    'MAX_IGNORES_PER_FAMILY',
    'ignore_pair',
    'ignored_pair_keys',
    'list_ignores',
    'list_visible_candidates',
    'pair_key',
    'scan_candidates',
    'undo_ignore_by_id',
    'undo_ignore_by_pair',
]
