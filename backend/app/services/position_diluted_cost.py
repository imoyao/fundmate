# -*- coding: utf-8 -*-
"""券商口径「摊薄成本」的批量计算（D81 副列展示）。

## 为什么要算这个

用户对不上账时看的是券商 App 的成本价，而券商 App 给的是**摊薄成本**：

    摊薄成本 = 净投入（含手续费） ÷ 剩余份额
             = (Σ买入成交额 + Σ买入费 − Σ卖出成交额 + Σ卖出费) ÷ 剩余份额

它回答的是「这仓还差多少回本」——把之前卖出赚到的钱摊进了成本，所以卖出盈利会让它
往下走。这与「持仓成本」（移动加权，`derive_state_from_txns`）是**两个不同的问题**：

    摊薄成本 = 持仓成本 − 已实现盈亏 ÷ 剩余份额

不是谁对谁错，但不能混用：收益率 / XIRR 必须用持仓成本，否则已实现盈亏会被重复计入；
而用户核对券商账单要看摊薄成本。所以持仓表**主列持仓成本、副列摊薄成本**。

## 锚点

有快照锚点的持仓，锚点前的流水已被快照包含（与 `compute_anchored_state` 同一判据：
归属日 `<= snapshot_date` 的不计），期初净投入取快照成本额
（`snapshot_avg_price × snapshot_quantity`），否则会把锚点前的买入重复计一遍。

## 性能

持仓列表分页返回，逐行查流水就是 N+1。这里对整页做**一次** `IN (...)` 查询后在 Python
聚合——锚点边界要按每行自己的 `snapshot_date` 判断，放 SQL 里会变成逐行相关子查询，
比拉回来算更慢也更容易错。
"""

from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy.orm import Session

from app.core.constants import OwnershipStatus
from app.core.money import Money
from app.domains.positions.models import Position
from app.domains.transactions.models import Transaction

#: 计入「净投入」的现金流方向：买入/存入流出、卖出/取出流入。
_BUY_FLOWS = ('buy', 'deposit')
_SELL_FLOWS = ('sell', 'withdraw')


def _flow_day(txn) -> object:
    """流水的归属日：优先 `confirm_date`，缺失降级 `trade_date`。

    与 `position_write_support._txn_effective_date` 同一优先级（份额哪天变动），
    不是排序用的 `COALESCE(trade_date, confirm_date)`——两处侧重不同，勿顺手统一。
    """
    if txn.confirm_date is not None:
        return txn.confirm_date
    trade_date = txn.trade_date
    return trade_date.date() if hasattr(trade_date, 'date') else trade_date


def _cash_cents(txn) -> int:
    """成交金额（分）。`amount` 缺失的 3 条历史流水回退到 价 × 量。"""
    if txn.amount:
        return int(txn.amount)
    return Money.multiply_price_quantity(int(txn.price or 0), int(txn.quantity or 0))


def _to_price_units(net_cents: int, qty_units: int) -> int:
    """净投入（分）÷ 剩余份额（min_unit）→ 成本均价（0.0001 元/份）。"""
    per_share_yuan = Decimal(net_cents) * 100 / Decimal(qty_units)
    return int((per_share_yuan * 10000).quantize(Decimal('1'), rounding=ROUND_HALF_UP))


def _has_anchor(pos: Position) -> bool:
    """与 `compute_anchored_state` 同一判据：shadow 行没有 positions 层锚点。"""
    return pos.ownership_status != OwnershipStatus.SHADOW.value and pos.snapshot_date is not None


def _is_covered(flow, anchor_day) -> bool:
    """该流水是否已被快照包含（归属日 ≤ 锚点日 ⇒ 不计）。"""
    day = _flow_day(flow)
    return day is not None and day <= anchor_day


def _net_invested_cents(pos: Position, flows) -> int:
    """净投入（分）：期初锚点成本 + Σ买入(含费) − Σ卖出(扣费)。"""
    anchor_day = pos.snapshot_date if _has_anchor(pos) else None
    total = 0
    if anchor_day is not None:
        total = Money.multiply_price_quantity(int(pos.snapshot_avg_price or 0), int(pos.snapshot_quantity or 0))
    for flow in flows:
        if anchor_day is not None and _is_covered(flow, anchor_day):
            continue  # 已被快照包含，再计一次就是重复
        if flow.txn_type in _BUY_FLOWS:
            total += _cash_cents(flow) + int(flow.fee or 0)
        elif flow.txn_type in _SELL_FLOWS:
            total -= _cash_cents(flow) - int(flow.fee or 0)
    return total


def build_diluted_costs(db: Session, positions: list[Position]) -> dict[int, int]:
    """批量算摊薄成本的 price_units，键 = `position.id`；算不出（净投入 ≤ 0）的不返回。

    净投入 ≤ 0 意味着卖出所得已经覆盖全部买入（本金已收回），摊薄成本为 0 或负——
    此时「还差多少回本」这个问题不成立，前端显示 `--` 而不是给个负数误导人。
    """
    ids = [p.id for p in positions if p.quantity]
    if not ids:
        return {}

    flows: dict[int, list] = {}
    rows = (
        db.query(
            Transaction.position_id,
            Transaction.txn_type,
            Transaction.amount,
            Transaction.fee,
            Transaction.price,
            Transaction.quantity,
            Transaction.confirm_date,
            Transaction.trade_date,
        )
        .filter(Transaction.position_id.in_(ids))
        .all()
    )
    for row in rows:
        flows.setdefault(row.position_id, []).append(row)

    out: dict[int, int] = {}
    for pos in positions:
        if not pos.quantity:
            continue
        net_cents = _net_invested_cents(pos, flows.get(pos.id, ()))
        if net_cents > 0:
            out[pos.id] = _to_price_units(net_cents, int(pos.quantity))
    return out


def attach_diluted_cost(db: Session, items: list[dict], positions: list[Position]) -> list[dict]:
    """给持仓列表行补 `diluted_cost`（元），原地修改并返回同一个列表。

    单独一个「补字段」函数是为了不改 `ledger_service.get_positions_paginated` 的
    循环体——那个文件被 `guard_service_size` 按 699 行冻结、只减不增，而本字段只是
    展示副列。调用方把 `return items, total` 换成 `return attach_diluted_cost(...), total`
    即可，净增 0 行。

    `None` = 算不出（本金已收回 / 无份额），前端显示 `--`，不要当 0 处理。
    """
    costs = build_diluted_costs(db, positions)
    for item in items:
        units = costs.get(item['id'])
        item['diluted_cost'] = Money.price_units_to_yuan(units) if units else None
    return items
