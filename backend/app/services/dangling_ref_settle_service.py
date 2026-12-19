# -*- coding: utf-8 -*-
"""无归属组「建清仓持仓并挂回」（#3126 的第 5 个出口）。

## 为什么需要它

`unownedOutcome` 此前只有四条出口：补字段 / 按流水重建 / 核对并挂回 / **只能删除**。
其中 `deleteOnly` 兜住两种完全不同的组：

1. 同账本有多条同标的持仓 —— 系统不替你选，确实只能删；
2. **净额 ≤ 0** —— `dangling_ref_rebuild_service` 拒绝建 0 份额空壳（`MIN_NET_MIN_UNITS = 1`），
   于是界面只剩删除。

第 2 类里有一批**真实交易**：买入腿来自只带金额的旧导入（`price` / `quantity` 全 0），
卖出腿齐全，派生净额因此是负数。经济上通常已经平仓 / 转股 / 回售，但系统从没为它
建过持仓行（份额派生不出来）。此时删除会**删掉唯一的成本凭据**（金额还在 `amount` 里），
而真库既有的「已清仓转债」标准形态是：`cleared` 持仓行 + 全部流水挂在它名下
（实测 `positions.id=866` 精达转债 48 条、`id=799` 丰山转债 42 条）。

本模块就是把那个形态补出来：**建一条 0 份额的 cleared 持仓行，把整组流水挂回**。
只补「承接口」，不改任何既有持仓的份额。

## 硬边界（比删除更严，不是更松）

* 只接受 `unowned_condition` 命中、`is_income` 非真、`covered_position_id` 为空的流水
  （复用 `unowned_reattach_service._load_unowned` 这把闸门，不另写一份）；
* 组必须**同账本、单一标的、字段齐**（`symbol` 与归属日都不缺）；
* 净额必须 **≤ 0**：> 0 的正确出口是「按流水重建」（有份额可建，不该建空壳）；
* 同账本同标的**不得已有持仓**：已有持仓时的正确出口是「核对并挂回」，
  且 `uq_positions_ledger_symbol` 唯一约束也不允许同一标的第二行；
* 锚点四列 = `(0 份, 0 成本, 清仓日, manual)`，清仓日取组内最后一条流水的**归属日**
  ⇒ 派生份额 = 0 + Σ(归属日 > 清仓日) = 0。与 `reactivate_cleared_position`
  复用清仓行时的锚点口径完全一致（那一轮再买入也不会被这批历史流水二次累加）；
* 每次写入记 `adjustment_logs`（`dangling_ref_settle_cleared`），
  `undo_settle_cleared` 可整组撤销（流水指针 + 持仓行一起回退）。
"""

import hashlib
import json
from datetime import date, datetime

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.markets import market_currency
from app.core.money import Money
from app.domains.positions.models import Position
from app.domains.reconciliation.models import AdjustmentLog
from app.domains.transactions.dates import txn_day
from app.domains.transactions.models import Transaction
from app.services.dangling_identity import (
    canonical_symbol,
    identity_count,
    identity_key,
    matching_positions,
    name_symbol_index,
    symbol_forms,
)
from app.services.dangling_ref_service import _net_min_units, _normalize_ids, _shares
from app.services.unowned_reattach_service import _load_unowned

ACTION = 'dangling_ref_settle_cleared'
UNDO_ACTION = 'dangling_ref_settle_undo'

#: 与 `dangling_ref_service._net_min_units` 同源的方向划分（同模块一份，不各自手写）。
IN_TYPES = frozenset({'buy', 'deposit', 'split'})


def _block(plan: dict, reason: str) -> dict:
    plan['settleable'] = False
    plan['block_reason'] = reason
    return plan


def _ledger_and_identity(db: Session, family_id: int, txns: list[Transaction]) -> tuple[int, str]:
    """组级硬校验：同账本 + 单一标的 + 代码非空。返回 (ledger_id, symbol)。"""
    ledger_ids = {t.ledger_id for t in txns}
    if len(ledger_ids) != 1 or None in ledger_ids:
        raise ValueError('组内流水账本不一致（或缺账本），不能整组建清仓持仓')
    if any(not (t.symbol or '').strip() for t in txns):
        raise ValueError('组内流水缺标的代码，请先补全再建清仓持仓')
    if identity_count(txns, name_symbol_index(db, family_id)) != 1:
        raise ValueError('组内流水混了多个标的，请按标的分别处理')
    first = txns[0]
    symbol = canonical_symbol(first.symbol, first.asset_type, getattr(first, 'symbol_norm', None))
    return int(ledger_ids.pop()), symbol


def _days(txns: list[Transaction]) -> list[date]:
    days = [txn_day(t) for t in txns]
    if any(d is None for d in days):
        raise ValueError('组内流水缺交易日期，请先补全再建清仓持仓')
    return days  # type: ignore[return-value]


def _existing_position_reason(
    db: Session, family_id: int, ledger_id: int, symbol: str, asset_type=None
) -> str | None:
    """同账本同标的已有持仓 ⇒ 不是本出口（该走「核对并挂回」）。

    按标的身份判（写法归一 + 场所相容），不能按 symbol 字面量：旧持仓可能存的是
    ``SZ011341`` 而规范写法是裸码 ``011341``，按字面量查会漏判「已有持仓」而撞唯一约束。
    """
    positions = db.query(Position).filter(Position.family_id == family_id, Position.ledger_id == ledger_id).all()
    rows = matching_positions(positions, symbol, asset_type)
    if rows:
        return f'同账本同标的已有 {len(rows)} 条持仓行，请走「核对并挂回」而不是建清仓持仓'
    return None


def _load_siblings(
    db: Session, family_id: int, ledger_id: int, symbol: str, asset_type=None
) -> list[Transaction]:
    """同账本同标的、`position_id` 为空的**零份额**流水（旧导入只带金额的那批）。

    为什么必须一起挂：`unowned_condition` 刻意排除 `quantity = 0` 的行（真库 146 条货基
    买卖 + 77 条分红全为 0，报出来只是噪声）。于是「买入腿缺张数」的组里，真正记录成本
    的买入流水**根本不在组里**——只挂卖出腿，等于建了个空壳又把成本留在原地。
    本函数把那批零份额行捞回来一起承接：它们对派生份额贡献恒为 0，不会改变锚点口径。

    标的按 `symbol_norm`（身份键）匹配，缺身份键时退回 `symbol_forms` 的写法变体；
    `is_income` / 已归置一律不碰。
    """
    query = db.query(Transaction).filter(
        Transaction.family_id == family_id,
        Transaction.ledger_id == ledger_id,
        Transaction.position_id.is_(None),
        Transaction.covered_position_id.is_(None),
        Transaction.is_income.isnot(True),
        func.coalesce(Transaction.quantity, 0) == 0,
    )
    norm = identity_key(symbol, asset_type)
    if norm:
        query = query.filter(Transaction.symbol_norm == norm)
    else:
        forms = sorted(symbol_forms(symbol))
        if not forms:
            return []
        query = query.filter(Transaction.symbol.in_(forms))
    return query.order_by(Transaction.id).all()


def _avg_price_units(txns: list[Transaction]) -> int:
    """加权成本（价格最小单位）。买入腿缺份额时返回 0 —— 不拿金额反推张数。

    反推看似能补出一个「合理」单价，但那等于把猜出来的数量固化成成本口径：
    同组若还有别的买入 / 卖出被漏记，反推值会静默偏大或偏小。宁可交 0 + `avg_price_unknown`，
    让「成本未知」留在接口里（前端据此提示），也不伪造一个看起来精确的均价。
    """
    in_qty = sum((t.quantity or 0) for t in txns if (t.txn_type or '') in IN_TYPES)
    in_amount = sum((t.amount or 0) for t in txns if (t.txn_type or '') in IN_TYPES)
    if in_qty <= 0 or in_amount <= 0:
        return 0
    return Money.yuan_to_price_units(Money.cents_to_yuan(in_amount) / _shares(in_qty))


def _last_price_units(txns: list[Transaction]) -> int:
    """最后一条带价流水的价格（价格最小单位），没有则 0。"""
    for t in sorted(txns, key=lambda x: (txn_day(x) or date.min, x.id), reverse=True):
        if (t.price or 0) > 0:
            return int(t.price)
    return 0


def plan_settle_cleared(db: Session, family_id: int, transaction_ids) -> dict:
    """只读预演：能不能建、建在哪、挂几条。**不写库**。"""
    ids = _normalize_ids(transaction_ids)
    plan = {
        'settleable': False,
        'block_reason': None,
        'transaction_ids': ids,
        'txn_count': 0,
        'net_units': 0.0,
        'ledger_id': None,
        'symbol': None,
        'name': None,
        'cleared_at': None,
        'anchor_date': None,
        'avg_price': 0.0,
        'avg_price_unknown': True,
        'sibling_ids': [],
        'sibling_count': 0,
        'attach_count': 0,
    }
    txns = _load_unowned(db, family_id, ids)
    plan['txn_count'] = len(txns)
    plan['net_units'] = _shares(_net_min_units(txns))
    plan['name'] = next((t.position_name for t in txns if t.position_name), None)
    try:
        ledger_id, symbol = _ledger_and_identity(db, family_id, txns)
        last_day = max(_days(txns))
    except ValueError as e:
        return _block(plan, str(e))
    avg_units = _avg_price_units(txns)
    plan.update(
        ledger_id=ledger_id,
        symbol=symbol,
        cleared_at=last_day.isoformat(),
        anchor_date=last_day.isoformat(),
        avg_price=Money.price_units_to_yuan(avg_units),
        avg_price_unknown=avg_units == 0,
    )
    asset_type = next((t.asset_type for t in txns if t.asset_type), None)
    siblings = [
        t for t in _load_siblings(db, family_id, ledger_id, symbol, asset_type) if t.id not in {x.id for x in txns}
    ]
    plan['sibling_ids'] = [t.id for t in siblings]
    plan['sibling_count'] = len(siblings)
    plan['attach_count'] = len(txns) + len(siblings)
    blocked = _existing_position_reason(db, family_id, ledger_id, symbol, asset_type)
    if blocked:
        return _block(plan, blocked)
    if _net_min_units(txns) > 0:
        return _block(plan, '这批流水净额为正，应走「按流水重建持仓」，不该建空壳持仓')
    plan['settleable'] = True
    return plan


def _build_position(
    db: Session, family_id: int, plan: dict, txns: list[Transaction], attached: list[Transaction]
) -> Position:
    """按计划建持仓行：0 份额 + 锚点 (0, 0, 清仓日, manual)，与既有清仓行同形。

    `account_name` / `symbol_norm` 由 Position 的 mapper 事件按 `ledger_id` / `symbol`
    自动补齐（`_fill_position_account_name` / `_fill_position_symbol_norm`），不在这里传。
    """
    days = _days(txns)
    last_day = max(days)
    asset_type = next((t.asset_type for t in txns if t.asset_type), None)
    # 成本只按**有份数的组内流水**摊：零份额兄弟行的金额没有对应张数，
    # 混进分母会把均价抬成「金额 / 较少的份额」——那是另一种伪造。
    avg_units = _avg_price_units(txns)
    _mk, _cur = market_currency(plan['symbol'] or '')
    return Position(
        symbol=plan['symbol'],
        name=plan['name'] or plan['symbol'],
        market=_mk,
        asset_type=asset_type or 'stock',
        currency=_cur,
        confirm_date=min(days),
        notes=(
            f'对账工作台补建已清仓持仓：承接 {len(attached)} 条历史流水（净额 {plan["net_units"]:g}，买入腿可能缺份额）'
        ),
        ledger_id=plan['ledger_id'],
        family_id=family_id,
        import_hash=hashlib.md5(
            f'settle-cleared:{family_id}:{plan["ledger_id"]}:{plan["symbol"]}'.encode()
        ).hexdigest(),
        source='manual',
        ownership_status='cleared',
        valuation_mode='nav',
        is_money_fund=0,
        avg_price=avg_units,
        current_price=_last_price_units(attached) or avg_units,
        quantity=0,
        snapshot_quantity=0,
        snapshot_avg_price=0,
        snapshot_date=last_day,
        anchor_kind='manual',
        cleared_at=datetime(last_day.year, last_day.month, last_day.day),
        allocation_source='default',
    )


def settle_cleared(
    db: Session,
    family_id: int,
    transaction_ids,
    *,
    reason=None,
    operator=None,
) -> dict:
    """建清仓持仓 + 挂回整组 + 写审计。调用方负责事务边界（本函数只 flush）。"""
    plan = plan_settle_cleared(db, family_id, transaction_ids)
    if not plan['settleable']:
        raise ValueError(plan['block_reason'] or '这组流水不能建清仓持仓')
    txns = _load_unowned(db, family_id, plan['transaction_ids'])
    by_id = {t.id: t for t in txns}
    asset_type = next((t.asset_type for t in txns if t.asset_type), None)
    siblings = [
        t
        for t in _load_siblings(db, family_id, txns[0].ledger_id, plan['symbol'], asset_type)
        if t.id not in by_id
    ]
    attached_rows = [*txns, *siblings]
    before = [{'id': t.id, 'position_id': t.position_id, 'entry_status': t.entry_status} for t in attached_rows]

    position = _build_position(db, family_id, plan, txns, attached_rows)
    db.add(position)
    db.flush()
    for t in attached_rows:
        t.position_id = position.id
        t.entry_status = None
    db.flush()

    log = AdjustmentLog(
        family_id=family_id,
        action=ACTION,
        before_json=json.dumps(before, ensure_ascii=False),
        after_json=json.dumps(
            {
                'position_id': position.id,
                'created': 'cleared_position',
                'quantity': 0,
                'snapshot_quantity': 0,
                'snapshot_date': plan['anchor_date'],
                'cleared_at': plan['cleared_at'],
                'transactions': [{'id': t.id, 'position_id': position.id} for t in attached_rows],
            },
            ensure_ascii=False,
        ),
        reason=reason,
        operator=operator,
    )
    db.add(log)
    db.flush()
    return {
        'position_id': position.id,
        'log_id': log.id,
        'txn_count': len(attached_rows),
        'group_txn_count': len(txns),
        'sibling_count': len(siblings),
        'net_units': plan['net_units'],
        'avg_price': plan['avg_price'],
        'avg_price_unknown': plan['avg_price_unknown'],
        'cleared_at': plan['cleared_at'],
    }


def undo_settle_cleared(db: Session, family_id: int, log_id) -> dict:
    """整组撤销：流水指针还原 + 持仓行删除。期间被动过则整体拒绝。"""
    if isinstance(log_id, bool) or not isinstance(log_id, int):
        raise ValueError('log_id 必须是整数')
    log = (
        db.query(AdjustmentLog)
        .filter(AdjustmentLog.id == log_id, AdjustmentLog.family_id == family_id, AdjustmentLog.action == ACTION)
        .first()
    )
    if log is None:
        raise ValueError(f'日志 {log_id} 不存在或不是「建清仓持仓」记录')
    after = json.loads(log.after_json or '{}')
    before = json.loads(log.before_json or '[]')
    position_id = after.get('position_id')
    ids = {row['id'] for row in before}
    position = db.query(Position).filter(Position.id == position_id, Position.family_id == family_id).first()
    if position is None:
        raise ValueError(f'目标持仓 {position_id} 已不存在，无法撤销')

    attached = (
        db.query(Transaction).filter(Transaction.position_id == position_id, Transaction.family_id == family_id).all()
    )
    extra = [t.id for t in attached if t.id not in ids]
    if extra:
        raise ValueError(f'该持仓后续又挂入了 {len(extra)} 条流水（{extra[:5]}…），不能自动撤销')
    if (position.quantity or 0) != 0:
        raise ValueError('该持仓份额已不为 0（后续有过买卖），不能自动撤销')

    restored = []
    for t in attached:
        t.position_id = None
        prior = next((row for row in before if row['id'] == t.id), {})
        t.entry_status = prior.get('entry_status')
        restored.append(t.id)
    db.delete(position)
    db.flush()
    db.add(
        AdjustmentLog(
            family_id=family_id,
            action=UNDO_ACTION,
            before_json=json.dumps(after, ensure_ascii=False),
            after_json=json.dumps(
                {'deleted_position_id': position_id, 'restored_transactions': restored}, ensure_ascii=False
            ),
            reason=f'撤销建清仓持仓（日志 {log_id}）',
        )
    )
    db.flush()
    return {'log_id': log_id, 'deleted_position_id': position_id, 'restored': len(restored)}
