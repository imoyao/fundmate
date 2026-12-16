# -*- coding: utf-8 -*-
"""跨来源「同一笔业务」的重复判定：精确指纹 + 近似命中。

## 为什么精确指纹挡不住（2026-12-04 010710 事故）

``compute_record_hash`` 的输入是
``source|confirm_date|symbol|business_type|shares|nav``。其中 ``source`` 与 ``nav``
恰好是跨来源最不稳的两个维度：

===========  ==========================  =============================
维度         2026-06-11 手工导入         2026-12-04 AI 识别补录
===========  ==========================  =============================
source       ``''``                      ``ai_txn``
nav          1.5200（截图只给到分）      1.5218（确认净值 4 位）
confirm_date 2025-09-24                  2025-09-24（相同）
shares       657.12 份                   657.12 份（相同）
amount       1000.01 元                  1000.01 元（相同）
===========  ==========================  =============================

同一笔申购因此算出两个 hash：预览阶段判不出重复，落库也撞不上
``uq_txn_import_hash`` ⇒ 同一笔在账本里记了两遍，持仓份额直接翻倍。
用户看到的现象是「AI 识别把申请日和确认日弄混、产生重复导入和交易」。

## 判据（缺一不可，宁可漏判不可错杀）

1. 同 ``ledger_id`` / 同 ``symbol`` / 同方向 —— 跨账本、跨标的、买卖相反都不算；
2. 日期对齐：``confirm_date`` ±1 天，缺失时用 ``trade_date`` 顶替。
   **不能按 trade_date 建索引**：各来源对「申请日 T / 确认日 T+1」的记法不一致，
   本例两边 confirm_date 完全相同、trade_date 反而差一天；按 trade_date 比对
   （``importer.flow_dedup.is_near_duplicate`` 的口径）在这种数据上必然漏判；
3. 金额差 ≤ 1% —— 跨来源的四舍五入与手续费口径差；
4. 两边都有份额时份额差 ≤ 0.5%；**金额完全相同（≤0.01%）时放宽到 2%**——同一笔因
   两次录入净值口径不同（2 位 / 4 位）会差 1%~2%，同日同基金净值只有一个 ⇒ 同额却
   份额不同正是重复信号（2026-12-14 ledger 15：30 组重复里 21 组落在这个缝隙）；
5. **一对一消费**：一条本地流水只能抵掉一条待判行。本地只有 1 条、批内来 2 条时，
   第 2 条必须放行 —— 同一天分两笔申购是真实现象，静默吞掉等于让账变少。

## 两个入口

- :func:`mark_duplicates`：预览阶段就地打 ``is_duplicate``（供前端逐行核对）；
- :func:`drop_confirmed_duplicates`：落库前**复核**一遍并剔除。
  预览标记只是建议值（前端可改、草稿可能存了几天），落库前重判才守得住
  「一条业务只记一遍」——这也是 #1882「前端放、后端拦」的反面。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Dict, List, Optional, Sequence, Tuple

from loguru import logger
from sqlalchemy import and_, or_

from app.domains.transactions.dates import filter_by_confirm_range
from app.domains.transactions.dates import preview_row_day as _row_day
from app.domains.transactions.models import Transaction
from app.services.importer.mappings import dup_type_key

#: 确认日容差（天）：T 日申请、T+1 确认的记法差异
DATE_WINDOW = 1
#: 金额相对容差
AMOUNT_TOL = Decimal('0.01')
#: 份额相对容差
SHARES_TOL = Decimal('0.005')
#: 金额「完全相同」容差 / 同额时的份额容差（净值口径差 1%~2%，判据 4）
EXACT_AMOUNT_TOL, SHARES_TOL_EXACT = Decimal('0.0001'), Decimal('0.02')

_CENTS = Decimal('100')
_UNITS = Decimal('10000')


@dataclass(frozen=True)
class LocalFlow:
    """本地已存在的一条流水（金额单位元、份额单位份，便于与预览行直接比）。"""

    id: int
    ledger_id: Optional[int]
    symbol: str
    name: str
    op_type: str
    day: date
    amount: Decimal
    shares: Optional[Decimal]


def _within(base: Decimal, other: Decimal, tol: Decimal) -> bool:
    """相对差是否在容差内；两边都为 0 视为相同（现金行的份额就是 0）。"""
    if base == 0 and other == 0:
        return True
    scale = max(abs(base), abs(other), Decimal('1'))
    return abs(base - other) / scale <= tol


def _to_decimal(value: Any) -> Optional[Decimal]:
    if value is None or value == '':
        return None
    try:
        return Decimal(str(value))
    except Exception:  # noqa: BLE001 — 脏值一律当缺失，不让判重把导入打挂
        return None


def _identity(row: Dict[str, Any]) -> str:
    """判重用标的身份：红利税没有证券代码（落库侧长期不写 symbol），只能按名称。

    2026-12-16 实测：同花顺交割单的「股息红利扣税」在预览行里有代码，
    但 `_commit_tax_record` 落库时没传 symbol，库里 symbol 全是 NULL；
    判重又只按 symbol 建索引，于是同一笔扣税每次重导都算新行。
    """
    if dup_type_key(row.get('op_type')) == 'dividend_tax':
        return str(row.get('name') or row.get('position_name') or '').strip()
    return str(row.get('symbol') or '').strip()


def _row_key(row: Dict[str, Any]) -> Optional[Tuple[int, str, str]]:
    ledger_id = row.get('ledger_id')
    identity = _identity(row)
    op_type = dup_type_key(row.get('op_type'))
    if not ledger_id or not identity or not op_type:
        return None
    return int(ledger_id), identity, op_type


def _load_local(
    db,
    family_id: int,
    ledger_ids: Sequence[int],
    symbols: Sequence[str],
    names: Sequence[str],
    lo: date,
    hi: date,
) -> List[LocalFlow]:
    """取日期窗口内的本地流水；窗口按归属日（confirm_date 优先、trade_date 兜底），
    #3453——此前只比 confirm_date，trade_date-only 流水在 SQL 层被整批排除。
    """
    rows = filter_by_confirm_range(
        db.query(
            Transaction.id,
            Transaction.ledger_id,
            Transaction.symbol,
            Transaction.position_name,
            Transaction.txn_type,
            Transaction.confirm_date,
            Transaction.trade_date,
            Transaction.amount,
            Transaction.quantity,
        ).filter(
            Transaction.family_id == family_id,
            Transaction.ledger_id.in_(ledger_ids),
            or_(
                Transaction.symbol.in_(symbols),
                and_(
                    Transaction.txn_type.in_(('dividend_tax', 'tax')),
                    Transaction.position_name.in_(names),
                ),
            ),
        ),
        lo - timedelta(days=DATE_WINDOW),
        hi + timedelta(days=DATE_WINDOW),
    ).all()
    flows = []
    for t in rows:
        day = t.confirm_date or (t.trade_date.date() if t.trade_date else None)
        if day is None:
            continue
        flows.append(
            LocalFlow(
                id=t.id,
                ledger_id=t.ledger_id,
                symbol=str(t.symbol or ''),
                name=str(t.position_name or ''),
                op_type=dup_type_key(t.txn_type),
                day=day,
                amount=Decimal(int(t.amount or 0)) / _CENTS,
                shares=(Decimal(int(t.quantity)) / _UNITS) if t.quantity else None,
            )
        )
    return flows


def _index(flows: Sequence[LocalFlow]) -> Dict[Tuple[int, str, str], List[LocalFlow]]:
    index: Dict[Tuple[int, str, str], List[LocalFlow]] = {}
    for flow in flows:
        identity = flow.name.strip() if flow.op_type == 'dividend_tax' else flow.symbol
        index.setdefault((int(flow.ledger_id or 0), identity, flow.op_type), []).append(flow)
    return index


def _match(row: Dict[str, Any], candidates: Sequence[LocalFlow]) -> Optional[LocalFlow]:
    """在候选里找第一条「同一天 + 金额/份额都对得上」的本地流水（未消费优先）。"""
    day = _row_day(row)
    amount = _to_decimal(row.get('amount'))
    if day is None or amount is None:
        return None
    shares = _to_decimal(row.get('quantity'))
    for unit in candidates:
        if abs((unit.day - day).days) > DATE_WINDOW:
            continue
        if not _within(amount, unit.amount, AMOUNT_TOL):
            continue
        # 两边都有份额才比份额：AI 常只给金额，缺一头时退回纯金额判据。
        # 同额（≤0.01%）时份额放宽到 2%（净值口径差），其余仍 0.5%（判据 4）。
        tol = SHARES_TOL_EXACT if _within(amount, unit.amount, EXACT_AMOUNT_TOL) else SHARES_TOL
        if shares is not None and unit.shares is not None and not _within(shares, unit.shares, tol):
            continue
        return unit
    return None


def _mark_hash_hits(db, family_id: int, rows: List[Dict[str, Any]]) -> None:
    """精确指纹命中（原有口径）：同一来源重跑时拦住，行为保持不变。"""
    hashes = [r['import_hash'] for r in rows if r.get('import_hash')]
    if not hashes:
        return
    existing = set()
    for t in (
        db.query(Transaction.ledger_id, Transaction.import_hash)
        .filter(Transaction.family_id == family_id, Transaction.import_hash.in_(hashes))
        .all()
    ):
        existing.add((t.ledger_id, t.import_hash))
    for row in rows:
        if row.get('import_hash') and (row.get('ledger_id'), row['import_hash']) in existing:
            row['is_duplicate'] = True
            row.setdefault('duplicate_reason', 'hash')


def _mark_near_hits(db, family_id: int, rows: List[Dict[str, Any]]) -> None:
    """跨来源近似命中：同账本 + 同标的 + 同方向 + 确认日 ±1 天 + 金额/份额容差。"""
    pending = [
        r
        for r in rows
        if not r.get('is_duplicate')
        and not r.get('error')
        and not r.get('keep_duplicate')
        and _row_key(r) is not None
        and _row_day(r) is not None
    ]
    if not pending:
        return

    keys = [_row_key(r) for r in pending]
    ledger_ids = sorted({k[0] for k in keys})
    symbols = sorted(
        {
            str(r.get('symbol') or '').strip()
            for r in pending
            if dup_type_key(r.get('op_type')) != 'dividend_tax'
            and str(r.get('symbol') or '').strip()
        }
    )
    names = sorted({_identity(r) for r in pending if dup_type_key(r.get('op_type')) == 'dividend_tax'})
    days = [d for d in (_row_day(r) for r in pending) if d is not None]
    local = _load_local(db, family_id, ledger_ids, symbols, names, min(days), max(days))
    index = _index(local)

    for row, key in zip(pending, keys):
        candidates = index.get(key) or []
        if not candidates:
            continue
        unit = _match(row, candidates)
        if unit is None:
            continue
        candidates.remove(unit)  # 一对一消费：同一条本地流水不再抵第二条新行
        row['is_duplicate'] = True
        row['duplicate_reason'] = row.get('duplicate_reason') or 'near'
        row['duplicate_of'] = {
            'id': unit.id,
            'confirm_date': unit.day.isoformat(),
            'amount': float(unit.amount),
        }


def mark_duplicates(db, family_id: int, rows: List[Dict[str, Any]]) -> None:
    """就地在预览行上打 ``is_duplicate`` / ``duplicate_reason`` / ``duplicate_of``。

    先精确指纹（同来源重跑），再近似命中（跨来源 / 跨精度补录）——
    两段互不覆盖：已被指纹命中的行不再进近似段，省一次比对。
    """
    _mark_hash_hits(db, family_id, rows)
    _mark_near_hits(db, family_id, rows)


def drop_confirmed_duplicates(db, family_id: int, rows: List[Dict[str, Any]]) -> int:
    """落库前复核：未标重复的行再判一次，命中即就地剔除，返回剔除条数。

    前端回传的 ``is_duplicate`` 只是预览时的建议值；``keep_duplicate`` 是用户
    显式「我就要再记一遍」的逃生门，这里必须尊重（与 #1882 语义一致）。
    **只剔除本次复核新命中的行**：已带 ``is_duplicate`` 却走到这里的行，是分流时
    按 ``keep_duplicate`` 放行的保留行，再删一次就把用户的选择吃掉了。
    """
    candidates = [r for r in rows if not r.get('is_duplicate') and not r.get('keep_duplicate')]
    if not candidates:
        return 0
    _mark_near_hits(db, family_id, candidates)
    blocked_ids = {id(r) for r in candidates if r.get('is_duplicate')}
    if not blocked_ids:
        return 0
    rows[:] = [r for r in rows if id(r) not in blocked_ids]
    logger.info('导入落库前复核拦截近似重复 {} 条', len(blocked_ids))
    return len(blocked_ids)
