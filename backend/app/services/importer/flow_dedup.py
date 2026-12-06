# -*- coding: utf-8 -*-
"""流水同步的**本地对齐判重**（从 ``mcp_flow`` 下沉，2026-12-06）。

上游（``queryMoneyHistory`` / ``queryFundSummaryHistory``）**不提供任何交易唯一号**，
幂等只能靠「内容指纹 + 本地已有流水比对」两段：指纹认得出「同一次同步重跑」，
本模块认得出「这笔本地已经手工录过」。两者职责不同，故与映射/拉取分开。

## 两条判据的日期口径必须与库内同源

本地侧一律走 ``effective_day_expr``（``COALESCE(trade_date, confirm_date)``），
预览行侧一律走 :func:`row_day`（同一优先序）。**任何一侧只取 ``trade_date`` 都会判重失效**：

- 历史导入只填确认日、``trade_date`` 是 NULL（真实库账本 12 有 1,465 笔），NULL 变
  字符串 ``'None'`` 后与上游日期永远对不上 ⇒ 2026-11-30 的同步把同一笔又写了一遍，
  持仓成倍虚高（#3326）；
- 基金流水的上游只有 ``confirmDate``（没有交易日列），落库后 ``trade_date`` 为空。
  行侧若只看 ``trade_date``，键里是空串 ⇒ 同一批重跑照样翻倍。

金额容差按「精确到分」定：上游金额是字符串两位小数，本地存分（整数），
1 分以内视为同一笔；指纹认不出的手工流水只能靠这条兜。
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Dict, List, Tuple

from sqlalchemy.orm import Session

#: 近似重复的金额容差（相对值）：金额有汇率/费用尾差时仍要认得出同一笔。
NEAR_DUP_PCT = Decimal('0.01')

#: 提交前「库里已有同一笔」的金额容差（元）：金额精确到分，1 分内视为同一笔。
_DUP_AMOUNT_TOLERANCE = Decimal('0.01')


def row_day(row: Dict[str, Any]) -> str:
    """预览行的**有效日**（``YYYY-MM-DD``）：交易日优先、确认日兜底。

    与域内 ``effective_day_expr`` 同一优先序，是这里唯一的行侧取值入口——两个判据
    各写一份表达式就会分叉（本模块下沉前正是如此）。
    """
    return str(row.get('trade_date') or row.get('confirm_date') or '')[:10]


def local_hashes(db: Session, ledger_id: int, hashes: List[str]) -> set:
    """本地**该账本**已占用的 import_hash。

    ``uq_txn_import_hash`` 的唯一键是 ``(ledger_id, import_hash)``：不带 ledger 过滤
    会把「另一个账本导过同一笔」误判成本账本已导过，新账本的第一笔流水被静默吞掉。
    """
    from app.domains.transactions.models import Transaction  # noqa: PLC0415 - 避免循环导入

    existing: set = set()
    for start in range(0, len(hashes), 400):  # SQLite 变量上限 999
        chunk = hashes[start : start + 400]
        existing.update(
            h
            for (h,) in db.query(Transaction.import_hash)
            .filter(Transaction.ledger_id == ledger_id, Transaction.import_hash.in_(chunk))
            .all()
            if h
        )
    return existing


def near_local_index(db: Session, ledger_id: int) -> Dict[Tuple[str, str, str], List[Tuple[Decimal, int]]]:
    """本地该账本已有流水的 (代码, 日期, 类型) 索引 → [(金额元, 流水 id)]。

    只用来判「这笔本地是不是已经手工录过」，不参与任何写入决策 —— 所以容忍
    ``symbol_norm`` 为空（历史行）而用 ``symbol`` 原文做键。
    """
    from app.domains.transactions.dates import effective_day_expr  # noqa: PLC0415
    from app.domains.transactions.models import Transaction  # noqa: PLC0415

    index: Dict[Tuple[str, str, str], List[Tuple[Decimal, int]]] = {}
    query = db.query(Transaction.symbol, effective_day_expr(), Transaction.txn_type, Transaction.amount, Transaction.id)
    for symbol, day_value, txn_type, amount, txn_id in query.filter(Transaction.ledger_id == ledger_id).all():
        key = (str(symbol or ''), str(day_value or '')[:10], str(txn_type or ''))
        index.setdefault(key, []).append((Decimal(int(amount or 0)) / Decimal('100'), txn_id))
    return index


def is_near_duplicate(row: Dict[str, Any], index: Dict[Tuple[str, str, str], List[Tuple[Decimal, int]]]) -> bool:
    candidates = index.get((row['symbol'], row_day(row), row['op_type']))
    if not candidates:
        return False
    amount = Decimal(str(row.get('amount') or 0))
    for local_amount, _txn_id in candidates:
        base = max(abs(local_amount), abs(amount), Decimal('1'))
        if abs(local_amount - amount) / base <= NEAR_DUP_PCT:
            return True
    return False


def mark_duplicates(db: Session, ledger_id: int, rows: List[Dict[str, Any]]) -> None:
    """就地打 ``is_duplicate``：指纹命中（同一次同步重跑）或本地已有近似流水。"""
    hashes = [r['import_hash'] for r in rows if r.get('import_hash')]
    existing = local_hashes(db, ledger_id, hashes)
    index: Dict[Tuple[str, str, str], List[Tuple[Decimal, int]]] | None = None
    for row in rows:
        if row.get('error'):
            continue
        if row['import_hash'] in existing:
            row['is_duplicate'] = True
            continue
        if index is None:  # 只在确实需要比对时才把本地流水读进内存
            index = near_local_index(db, ledger_id)
        row['is_duplicate'] = is_near_duplicate(row, index)


def mark_already_recorded(ledger_ids: set, rows: List[Dict[str, Any]]) -> int:
    """把「库里已经有同一笔」的行标成 ``is_duplicate``，返回标记行数。

    WHY 预览判过还要再判一次：预览行是客户端回传的，账本/日期都可能被改过，也可能
    隔几天才点提交；而历史导入的行 ``trade_date`` 是 NULL、指纹也来自另一套公式，
    只有「有效日 + 标的 + 方向 + 金额」才认得出它们是同一笔。

    同一笔本地流水只能抵一次：命中后从候选里摘掉，免得两笔同额上游行被同一行吞掉。
    """
    from app.core.database import user_session  # noqa: PLC0415
    from app.domains.transactions.dates import effective_day_expr  # noqa: PLC0415
    from app.domains.transactions.models import Transaction  # noqa: PLC0415

    with user_session() as db:
        index: Dict[Tuple[str, str, str], List[Decimal]] = {}
        query = db.query(Transaction.symbol, effective_day_expr(), Transaction.txn_type, Transaction.amount)
        for symbol, day_value, txn_type, amount in query.filter(Transaction.ledger_id.in_(ledger_ids)).all():
            key = (str(symbol or ''), str(day_value or '')[:10], str(txn_type or ''))
            index.setdefault(key, []).append(Decimal(int(amount or 0)) / Decimal('100'))

    marked = 0
    for row in rows:
        if row.get('error') or row.get('keep_duplicate'):
            continue
        candidates = index.get((row['symbol'], row_day(row), str(row.get('op_type') or '')))
        if not candidates:
            continue
        amount = Decimal(str(row.get('amount') or 0))
        for candidate in candidates:
            if abs(candidate - amount) <= _DUP_AMOUNT_TOLERANCE:
                candidates.remove(candidate)
                row['is_duplicate'] = True
                marked += 1
                break
    return marked


__all__ = [
    'is_near_duplicate',
    'local_hashes',
    'mark_already_recorded',
    'mark_duplicates',
    'near_local_index',
    'row_day',
]
