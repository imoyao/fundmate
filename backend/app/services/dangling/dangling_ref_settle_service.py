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
from app.services.dangling.dangling_identity import (
    canonical_symbol,
    identity_count,
    identity_key,
    matching_positions,
    name_symbol_index,
    symbol_forms,
)
from app.services.dangling.dangling_ref_remediation_service import _require_confirm
from app.services.dangling.dangling_ref_service import _net_min_units, _normalize_ids, _shares
from app.services.dangling.dangling_ref_unowned_service import scan_unowned_flows
from app.services.orphan.unowned_reattach import _load_unowned

ACTION = 'dangling_ref_settle_cleared'
UNDO_ACTION = 'dangling_ref_settle_undo'

#: 「最近补建的已清仓持仓」列表默认 / 上限（半年前的老日志不在一屏里全列）
HISTORY_DEFAULT_LIMIT = 20
HISTORY_MAX_LIMIT = 100
HISTORY_SCAN_LIMIT = 500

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


def _existing_position_reason(db: Session, family_id: int, ledger_id: int, symbol: str, asset_type=None) -> str | None:
    """同账本同标的已有持仓 ⇒ 不是本出口（该走「核对并挂回」）。

    按标的身份判（写法归一 + 场所相容），不能按 symbol 字面量：旧持仓可能存的是
    ``SZ011341`` 而规范写法是裸码 ``011341``，按字面量查会漏判「已有持仓」而撞唯一约束。
    """
    positions = db.query(Position).filter(Position.family_id == family_id, Position.ledger_id == ledger_id).all()
    rows = matching_positions(positions, symbol, asset_type)
    if rows:
        return f'同账本同标的已有 {len(rows)} 条持仓行，请走「核对并挂回」而不是建清仓持仓'
    return None


def _load_siblings(db: Session, family_id: int, ledger_id: int, symbol: str, asset_type=None) -> list[Transaction]:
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


def plan_settle_cleared(db: Session, family_id: int, transaction_ids, ledger_names: dict | None = None) -> dict:
    """只读预演：能不能建、建在哪、挂几条。**不写库**。

    ``ledger_names`` 供批量预览传入预查好的账本名映射，避免逐组 N+1 查询。
    """
    ids = _normalize_ids(transaction_ids)
    plan = {
        'settleable': False,
        'block_reason': None,
        'transaction_ids': ids,
        'txn_count': 0,
        'net_units': 0.0,
        'ledger_id': None,
        'ledger_name': None,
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
    names = ledger_names if ledger_names is not None else _ledger_names(db, family_id, [ledger_id])
    plan.update(
        ledger_id=ledger_id,
        ledger_name=names.get(ledger_id),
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
        t for t in _load_siblings(db, family_id, txns[0].ledger_id, plan['symbol'], asset_type) if t.id not in by_id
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
                'ledger_id': plan['ledger_id'],
                'ledger_name': plan['ledger_name'],
                'symbol': plan['symbol'],
                'name': position.name,
                'txn_count': len(attached_rows),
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
        'ledger_id': plan['ledger_id'],
        'ledger_name': plan['ledger_name'],
        'symbol': plan['symbol'],
        'name': position.name,
        'txn_count': len(attached_rows),
        'group_txn_count': len(txns),
        'sibling_count': len(siblings),
        'net_units': plan['net_units'],
        'avg_price': plan['avg_price'],
        'avg_price_unknown': plan['avg_price_unknown'],
        'cleared_at': plan['cleared_at'],
    }


def _undo_block_reason(position: Position | None, attached: list[Transaction], before_ids: set) -> str | None:
    """撤销判据：历史列表与 ``undo_settle_cleared`` 共用同一份「期间有没有被改过」。"""
    if position is None:
        return '目标持仓已不存在，无法撤销'
    extra = [t.id for t in attached if t.id not in before_ids]
    if extra:
        return f'该持仓后续又挂入了 {len(extra)} 条流水（{extra[:5]}…），不能自动撤销'
    if (position.quantity or 0) != 0:
        return '该持仓份额已不为 0（后续有过买卖），不能自动撤销'
    return None


def _json_value(raw, default):
    try:
        value = json.loads(raw) if raw else default
    except (TypeError, ValueError):
        return default
    return value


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
    blocked = _undo_block_reason(position, attached, ids)
    if blocked:
        raise ValueError(blocked)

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
                {
                    'source_log_id': log_id,
                    'deleted_position_id': position_id,
                    'restored_transactions': restored,
                },
                ensure_ascii=False,
            ),
            reason=f'撤销建清仓持仓（日志 {log_id}）',
        )
    )
    db.flush()
    return {'log_id': log_id, 'deleted_position_id': position_id, 'restored': len(restored)}


def _undone_refs(db: Session, family_id: int) -> tuple[set[int], set[int]]:
    """收集已撤销的原日志 / 原持仓 id：兼容新日志的 source_log_id 与旧日志的 deleted_position_id。"""
    rows = (
        db.query(AdjustmentLog).filter(AdjustmentLog.family_id == family_id, AdjustmentLog.action == UNDO_ACTION).all()
    )
    source_ids: set[int] = set()
    position_ids: set[int] = set()
    for row in rows:
        after = _json_value(row.after_json, {})
        before = _json_value(row.before_json, {})
        if isinstance(after, dict):
            sid = after.get('source_log_id')
            if isinstance(sid, int) and not isinstance(sid, bool):
                source_ids.add(sid)
            pid = after.get('deleted_position_id')
            if isinstance(pid, int) and not isinstance(pid, bool):
                position_ids.add(pid)
        if isinstance(before, dict):
            pid = before.get('position_id')
            if isinstance(pid, int) and not isinstance(pid, bool):
                position_ids.add(pid)
    return source_ids, position_ids


def _history_candidates(db: Session, family_id: int, limit: int) -> list[tuple]:
    """取候选日志：已撤销的原日志 / 已撤销的原持仓 / metadata 坏掉的都跳过。

    窗口按 ``limit * 3`` 截断，因为下面还要剔掉「持仓已不存在」的那批；
    按 `id` 倒序取最近 ``HISTORY_SCAN_LIMIT`` 条，半年前的老日志不必扫全表。
    """
    logs = (
        db.query(AdjustmentLog)
        .filter(AdjustmentLog.family_id == family_id, AdjustmentLog.action == ACTION)
        .order_by(AdjustmentLog.id.desc())
        .limit(HISTORY_SCAN_LIMIT)
        .all()
    )
    if not logs:
        return []

    undone_sources, undone_positions = _undone_refs(db, family_id)
    candidates = []
    for log in logs:
        if log.id in undone_sources:
            continue
        after = _json_value(log.after_json, {})
        if not isinstance(after, dict):
            after = {}
        before = _json_value(log.before_json, [])
        if not isinstance(before, list):
            before = []
        pid = after.get('position_id')
        if not isinstance(pid, int) or isinstance(pid, bool) or pid in undone_positions:
            continue
        candidates.append((log, after, before, pid))
        if len(candidates) >= limit * 3:
            break
    return candidates


def _history_related(db: Session, family_id: int, candidates: list[tuple]) -> tuple[dict, dict, dict]:
    """批量装载列表要用的持仓、在挂流水、账本名（一次查询，不逐条 N+1）。"""
    pids = {pid for _log, _after, _before, pid in candidates}
    positions = {
        p.id: p for p in db.query(Position).filter(Position.family_id == family_id, Position.id.in_(pids)).all()
    }
    attached_by_pos: dict[int, list[Transaction]] = {}
    if pids:
        attached = (
            db.query(Transaction).filter(Transaction.family_id == family_id, Transaction.position_id.in_(pids)).all()
        )
        for txn in attached:
            attached_by_pos.setdefault(txn.position_id, []).append(txn)

    ledger_ids = set()
    for _log, after, _before, pid in candidates:
        position = positions.get(pid)
        lid = after.get('ledger_id')
        if not isinstance(lid, int) or isinstance(lid, bool):
            lid = position.ledger_id if position is not None else None
        if isinstance(lid, int) and not isinstance(lid, bool):
            ledger_ids.add(lid)
    return positions, attached_by_pos, _ledger_names(db, family_id, ledger_ids)


def _date_only(value):
    """把历史日志里的 cleared_at 收成 YYYY-MM-DD。

    旧日志 metadata 存过带时分秒的时间戳（`2026-01-26 00:00:00.000000`），
    与 `position.cleared_at.date().isoformat()` 的日期口径在同一列表里不一致；
    返回给前端前在此归一，避免「同页有的年月日、有的时分秒」。
    """
    if isinstance(value, str):
        head = value.strip()[:10]
        if len(head) == 10 and head[4] == '-' and head[7] == '-':
            return head
    return value


def _history_item(log, after: dict, before: list, position, attached: list, ledger_names: dict) -> dict:
    """组装一条列表项；不可撤销时带上原因（界面据 `undoable` 置灰 + 悬停解释）。"""
    before_ids = {
        row.get('id')
        for row in before
        if isinstance(row, dict) and isinstance(row.get('id'), int) and not isinstance(row.get('id'), bool)
    }
    blocked = _undo_block_reason(position, attached, before_ids)
    ledger_id = after.get('ledger_id')
    if not isinstance(ledger_id, int) or isinstance(ledger_id, bool):
        ledger_id = position.ledger_id
    txn_count = after.get('txn_count')
    if not isinstance(txn_count, int) or isinstance(txn_count, bool):
        txns = after.get('transactions')
        txn_count = len(txns) if isinstance(txns, list) else len(before)
    cleared_at = _date_only(after.get('cleared_at'))
    if not cleared_at and position.cleared_at:
        cleared_at = position.cleared_at.date().isoformat()
    return {
        'log_id': log.id,
        'position_id': position.id,
        'ledger_id': ledger_id,
        'ledger_name': after.get('ledger_name') or ledger_names.get(ledger_id),
        'symbol': after.get('symbol') or position.symbol,
        'name': after.get('name') or position.name,
        'txn_count': txn_count,
        'cleared_at': cleared_at,
        'created_at': log.created_at.isoformat() if log.created_at else None,
        'reason': log.reason,
        'undoable': blocked is None,
        'undo_block_reason': blocked,
    }


def list_settle_cleared_history(db: Session, family_id: int, limit=None) -> dict:
    """最近补建的已清仓持仓（只读，复用 ``adjustment_logs`` 审计）。

    仅返回仍存在、尚未撤销的记录；每条附带当前能否撤销及原因，供工作台在关闭
    结果弹窗后继续找回并撤销。旧日志缺 metadata 时从持仓 / 流水反查兼容。
    三段（取候选 / 装载关联数据 / 组装条目）各自成函数：本函数只做参数校验与
    组装顺序，否则单函数圈复杂度会越过 services 层新增文件的上限 20。
    """
    if limit is None:
        limit = HISTORY_DEFAULT_LIMIT
    if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
        raise ValueError('limit 必须是正整数')
    limit = min(limit, HISTORY_MAX_LIMIT)
    candidates = _history_candidates(db, family_id, limit)
    if not candidates:
        return {'items': []}

    positions, attached_by_pos, ledger_names = _history_related(db, family_id, candidates)
    items = []
    for log, after, before, pid in candidates:
        position = positions.get(pid)
        if position is None:
            continue
        items.append(_history_item(log, after, before, position, attached_by_pos.get(pid, []), ledger_names))
        if len(items) >= limit:
            break
    return {'items': items}


# ── 批量「补建已清仓持仓」：一次请求内逐组 plan → 写 ──────────────────────────────
# 与「批量重建持仓」同一模式：前端不必逐组「预览 → 写入」来回点。后端仍逐组跑
# 同一份 plan、每组一条审计日志；不符合条件的组跳过并给出后端原话原因，
# 不静默、不硬建。撤销同样逐条回滚，期间被动过的那条保持现状。

#: 一次批量最多几组 / 几条流水（上限只挡误点，不是性能调优）。
MAX_BATCH_GROUPS = 200
MAX_BATCH_TXN_IDS = 2000


def _normalize_groups(groups) -> list[list[int]]:
    """校验批量组列表：非空、组数 ≤ 上限、id 总数 ≤ 上限，单组沿用 500 条上限。"""
    if not isinstance(groups, (list, tuple)) or len(groups) == 0:
        raise ValueError('没有选中要处理的组')
    if len(groups) > MAX_BATCH_GROUPS:
        raise ValueError(f'一次最多处理 {MAX_BATCH_GROUPS} 组')
    normalized: list[list[int]] = []
    total = 0
    for raw in groups:
        ids = _normalize_ids(raw)
        total += len(ids)
        if total > MAX_BATCH_TXN_IDS:
            raise ValueError(f'一次最多处理 {MAX_BATCH_TXN_IDS} 条流水')
        normalized.append(ids)
    return normalized


def _ledger_names(db: Session, family_id: int, ledger_ids) -> dict:
    """一次查全部账本名，避免预览逐组 N+1 查询。"""
    from app.domains.ledgers.models import Ledger  # noqa: PLC0415

    wanted = {lid for lid in ledger_ids if lid}
    if not wanted:
        return {}
    rows = db.query(Ledger.id, Ledger.name).filter(Ledger.family_id == family_id, Ledger.id.in_(wanted)).all()
    return {ledger_id: name for ledger_id, name in rows}


def _group_symbol(db: Session, family_id: int, ids: list[int]) -> str | None:
    """组内标的代码（被并入 skipped 时给用户一个能认出是哪组）。"""
    rows = db.query(Transaction.symbol).filter(Transaction.id.in_(ids), Transaction.family_id == family_id).all()
    symbols = {symbol.strip() for (symbol,) in rows if symbol and symbol.strip()}
    return next(iter(symbols)) if len(symbols) == 1 else None


def _blocked_preview(ids: list[int], reason: str) -> dict:
    """plan 都取不到的组在预览里如实标成不可处理，不吞掉整次预览。"""
    return {
        'settleable': False,
        'block_reason': reason,
        'transaction_ids': ids,
        'txn_count': 0,
        'net_units': 0.0,
        'ledger_id': None,
        'ledger_name': None,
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


def preview_settle_cleared_batch(db: Session, family_id: int) -> dict:
    """批量「补建已清仓持仓」预览（纯只读）：枚举全部无归属组，逐组给出能否处理。

    判据与单组 ``plan_settle_cleared`` 同源。不可处理的组照常返回并带
    ``block_reason``，由前端说明为什么跳过；``attach_count`` 只统计可处理组实际
    会挂回的交易条数（含组外零份额流水），与「将处理 N 组」同一范围。
    """
    scan = scan_unowned_flows(db, family_id)
    ledger_names = _ledger_names(db, family_id, [g.get('ledger_id') for g in scan['groups']])
    groups = []
    for group in scan['groups']:
        ids = [t['id'] for t in group['transactions']]
        try:
            plan = plan_settle_cleared(db, family_id, ids, ledger_names=ledger_names)
        except ValueError as e:
            plan = _blocked_preview(ids, str(e))
        plan['ledger_name'] = ledger_names.get(group.get('ledger_id'))
        groups.append(plan)
    settleable = [g for g in groups if g['settleable']]
    return {
        'group_count': len(groups),
        'settleable_count': len(settleable),
        'blocked_count': len(groups) - len(settleable),
        'txn_count': sum(g['txn_count'] for g in settleable),
        'attach_count': sum(g['attach_count'] for g in settleable),
        'groups': groups,
    }


def settle_cleared_batch(db: Session, family_id: int, groups, reason=None, operator=None, confirm=False) -> dict:
    """批量「补建已清仓持仓」（写路径）：逐组 plan → 写。

    业务上不可处理的组（净额为正 / 已有同标的持仓 / 流水状态已变）记进 ``skipped``
    并给后端原话原因，其余照常处理——否则一组脏数据会卡住整批。除 ``ValueError``
    外的意外异常直接上抛，由视图整批回滚，不留半套持仓与审计日志。
    """
    _require_confirm(confirm)
    normalized = _normalize_groups(groups)
    settled: list[dict] = []
    skipped: list[dict] = []
    log_ids: list[int] = []
    for ids in normalized:
        try:
            result = settle_cleared(db, family_id, ids, reason=reason, operator=operator)
        except ValueError as e:
            skipped.append({'transaction_ids': ids, 'symbol': _group_symbol(db, family_id, ids), 'reason': str(e)})
            continue
        settled.append({**result, 'transaction_ids': ids})
        log_ids.append(result['log_id'])
    return {'settled': settled, 'skipped': skipped, 'log_ids': log_ids}


def undo_settle_cleared_batch(db: Session, family_id: int, log_ids) -> dict:
    """批量撤销「补建已清仓持仓」：逐条回滚，单条失败不影响其余（期间动过则保持现状）。"""
    ids = _normalize_ids(log_ids)
    results: list[dict] = []
    restored = 0
    skipped = 0
    for log_id in ids:
        try:
            result = undo_settle_cleared(db, family_id, log_id)
        except ValueError as e:
            results.append(
                {
                    'log_id': log_id,
                    'deleted_position_id': None,
                    'restored': 0,
                    'skipped': 1,
                    'skip_reason': str(e),
                }
            )
            skipped += 1
            continue
        results.append({**result, 'skipped': 0, 'skip_reason': None})
        restored += result['restored']
    return {'results': results, 'restored': restored, 'skipped': skipped}
