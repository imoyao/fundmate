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

金额容差**只有一处定义**（:data:`NEAR_DUP_PCT`，相对 1%），两条判据共用
:func:`_match_candidate`——2026-12-13 之前 ``mark_already_recorded`` 自己写死「1 分钱」，
与这里的 1% 分叉，于是「同日同标同向、金额差 0.1~0.7 元」的重复行两套判据都认不出
（#3608：账本 12 有 28 对同一笔导入两遍）。**两套容差并存 = 一定会漏在那个缝隙里。**

但只放宽金额容差是不够的：同日同标同向、金额差在 1% 内的两笔**真实**交易会被吞掉，
而用户 2026-12-09 对 #3448 的定调是「判据分不清真两笔，拦=替用户删账」。所以
:func:`_shares_compatible` 补第二道：两边都有份额时份额也得在 0.5% 内；一边缺份额
（``quantity=0`` 的旧导入行）才退回纯金额判据。命中时把 ``duplicate_of`` /
``duplicate_reason`` 一并写回行上，前端与回执能看见「被谁挡掉、差多少」而不是静默少一条。
"""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.services.conversion.conversion_meta import conversion_meta
from app.services.importer.mappings import dup_type_key

#: 近似重复的金额容差（相对值）：金额有汇率/费用尾差时仍要认得出同一笔。
NEAR_DUP_PCT = Decimal('0.01')

#: 两边都有份额时的份额相对容差：份额比金额稳，用来挡住「同日同额但真是两笔」。
SHARES_PCT = Decimal('0.005')

_CENTS = Decimal('100')
_UNITS = Decimal('10000')

#: 本地索引的一个候选：``(金额元, 份额或 None, 流水 id, 是否转股腿)``。
#: 转股腿结转后金额被改成账面成本（上游原值为 0），金额判据必然失配；靠份额与日期已能确切认出。
Candidate = Tuple[Decimal, Optional[Decimal], int, bool]
Index = Dict[Tuple[str, str, str], List[Candidate]]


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


def near_local_index(db: Session, ledger_id: int) -> Index:
    """本地该账本已有流水的 (代码, 日期, 类型) 索引 → [(金额元, 份额, 流水 id)]。

    只用来判「这笔本地是不是已经手工录过」，不参与任何写入决策 —— 所以容忍
    ``symbol_norm`` 为空（历史行）而用 ``symbol`` 原文做键。

    ``shares`` 取 ``quantity`` 换算成「份/张/股」，``quantity=0`` 时给 ``None``：
    零张的旧导入行在份额维度上**没有信息**，不能当成「份额为 0 的一笔」去比。
    """
    from app.domains.transactions.dates import effective_day_expr  # noqa: PLC0415
    from app.domains.transactions.models import Transaction  # noqa: PLC0415

    index: Index = {}
    query = db.query(
        Transaction.symbol,
        effective_day_expr(),
        Transaction.txn_type,
        Transaction.amount,
        Transaction.quantity,
        Transaction.id,
        Transaction.extra,
    )
    for symbol, day_value, txn_type, amount, quantity, txn_id, extra in query.filter(
        Transaction.ledger_id == ledger_id
    ).all():
        key = (str(symbol or ''), str(day_value or '')[:10], dup_type_key(txn_type))
        index.setdefault(key, []).append(
            (
                Decimal(int(amount or 0)) / _CENTS,
                (Decimal(int(quantity)) / _UNITS) if quantity else None,
                txn_id,
                conversion_meta(SimpleNamespace(extra=extra)) is not None,
            )
        )
    return index


def _row_candidates(index: Index, row: Dict[str, Any]) -> List[Candidate]:
    """行 → 该键下的本地候选。键的构造**只有这一处**：两侧各拼一次就会分叉。"""
    key = (str(row.get('symbol') or ''), row_day(row), dup_type_key(row.get('op_type')))
    return index.get(key) or []


def _row_shares(row: Dict[str, Any]) -> Optional[Decimal]:
    """行的份额；缺字段或为 0 时给 ``None``（与本地零张行同义：份额维度无信息）。"""
    raw = row.get('quantity')
    if raw is None:
        return None
    value = Decimal(str(raw))
    return value if value else None


def _amount_close(local_amount: Decimal, amount: Decimal) -> bool:
    """金额是否算「同一笔」：相对 1%；金额不足 1 元时等价于 1 分钱以内。

    ``base`` 取 max(..., 1) 是这个等价关系的来源，也是原来的「每笔 1 分钱」
    在小额上仍然成立的原因——不需要再单独写一个绝对容差。
    """
    base = max(abs(local_amount), abs(amount), Decimal('1'))
    return abs(local_amount - amount) / base <= NEAR_DUP_PCT


def _shares_compatible(local_shares: Optional[Decimal], shares: Optional[Decimal]) -> bool:
    """两边都有份额时份额也得对上（0.5%）；任一侧缺份额则不比、交给金额判据。"""
    if local_shares is None or shares is None:
        return True
    base = max(abs(local_shares), abs(shares), Decimal('1'))
    return abs(local_shares - shares) / base <= SHARES_PCT


def _match_candidate(row: Dict[str, Any], candidates: List[Candidate]) -> Optional[Candidate]:
    """在候选里找第一条「金额近似 + 份额不冲突」的本地流水。

    转股腿例外：确认转股后本地金额被改写为账面成本（上游原值为 0），金额判据必然
    失配；但同日同标的同方向、份额一致已经足够认得出同一笔（转股腿的份额就是转出
    张数 / 转入股数），不能因为金额改写过就再导一遍。
    """
    amount = Decimal(str(row.get('amount') or 0))
    shares = _row_shares(row)
    for candidate in candidates:
        local_amount, local_shares, _txn_id, is_conversion_leg = candidate
        if _amount_close(local_amount, amount) and _shares_compatible(local_shares, shares):
            return candidate
        if (
            is_conversion_leg
            and local_shares is not None
            and shares is not None
            and _shares_compatible(local_shares, shares)
        ):
            return candidate
    return None


def is_near_duplicate(row: Dict[str, Any], index: Index) -> bool:
    return _match_candidate(row, _row_candidates(index, row)) is not None


def mark_duplicates(db: Session, ledger_id: int, rows: List[Dict[str, Any]]) -> None:
    """就地打 ``is_duplicate``：指纹命中（同一次同步重跑）或本地已有近似流水。"""
    hashes = [r['import_hash'] for r in rows if r.get('import_hash')]
    existing = local_hashes(db, ledger_id, hashes)
    index: Index | None = None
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

    **判据与预览阶段完全同一套**（:func:`_match_candidate`）：这里曾经自己写死
    「金额 1 分钱内」，与 :data:`NEAR_DUP_PCT` 的 1% 分叉，结果「同一笔导入两遍、
    两遍金额差几角」的流水两边都认不出（#3608，账本 12 实测 28 对）。两套容差
    并存时，缝隙里的数据不会被任何一侧发现——所以这里不再有第二份判据。

    同一笔本地流水只能抵一次：命中后从候选里摘掉，免得两笔同额上游行被同一行吞掉。

    **命中时写回 ``duplicate_of`` / ``duplicate_reason``**：这一步在提交时执行、
    用户已经没有预览页可改，若只标 ``is_duplicate`` 就是「静默少写一条」。带上
    被挡的流水 id 与金额差，回执与日志才说得清「为什么这条没进来」。

    已知边界（**未**在本轮对齐）：日期仍是「精确同日、交易日优先」。``near_duplicate``
    用「确认日优先 ±1 天」处理各来源 T/T+1 的记法差异，这里没有 —— #3608 那 28 对
    日期本就相同，不是日期问题；但「本地行交易日 X、上游 T+1」的重复仍会漏判。
    要改这个窗口得先有一条真样本，别凭直觉放宽（±1 天会顺带吞掉「连续两天各一笔
    金额相近」的真流水）。用例 ``test_same_day_across_trade_and_confirm_day_is_not_matched``
    把这个边界钉住了。
    """
    from app.core.database import user_session  # noqa: PLC0415

    with user_session() as db:
        # 按账本分开建索引：跨账本混在一个索引里，会把「另一个账本导过同一笔」误判
        # 成本账本已导过（同 `local_hashes` 的 `uq_txn_import_hash` 口径）。
        indexes = {int(ledger_id): near_local_index(db, ledger_id) for ledger_id in ledger_ids}

    marked = 0
    for row in rows:
        if row.get('error') or row.get('keep_duplicate'):
            continue
        index = indexes.get(int(row.get('ledger_id') or 0))
        if not index:
            continue
        candidates = _row_candidates(index, row)
        if not candidates:
            continue
        matched = _match_candidate(row, candidates)
        if matched is None:
            continue
        local_amount, _local_shares, txn_id, _is_conversion = matched
        candidates.remove(matched)
        amount = Decimal(str(row.get('amount') or 0))
        row['is_duplicate'] = True
        row['duplicate_of'] = txn_id
        row['duplicate_reason'] = (
            f'库内已有同一笔（流水 id={txn_id}：本地 ¥{local_amount} / 本行 ¥{amount}，'
            f'相差 ¥{abs(local_amount - amount)}）'
        )
        marked += 1
    return marked


__all__ = [
    'is_near_duplicate',
    'local_hashes',
    'mark_already_recorded',
    'mark_duplicates',
    'near_local_index',
    'row_day',
]
