# -*- coding: utf-8 -*-
"""分红方式的读写口径：现金分红 ↔ 红利再投资（编辑交易弹窗，2026-12-24）。

## 为什么不新增列

分红方式的事实来源已经是流水本身（与 `services/dividend/dividend_service.py` 同源）：

- 现金分红：``txn_type='dividend'`` 行没有所属组，或同组里没有 ``buy``；
- 红利再投资：同一 ``link_group_id`` 下同时存在 ``dividend`` 与 ``buy``
  （``_create_dividend_cash_txn`` + ``_build_reinvest_buy_data`` 双流水）。

``txn_type='dividend_reinvest'`` **从不落库**（它只是手动记账的入参 ``op_type``）。
因此「修改分红方式」不是改类型，而是建 / 删配对 ``buy``，再按流水重算持仓。

## 规范化

- 红利再投：分红行 ``quantity=0`` / ``price=0``，再投份额与净值落在配对的 ``buy`` 上；
- 现金分红：分红行 ``quantity=0`` / ``price=0``，无配对 ``buy``；
- 两种模式下分红行的 ``realized_pnl`` 都等于分红金额（与 ``process_dividend`` /
  ``_create_dividend_cash_txn`` 的口径一致）。

## 边界

只接受 ``txn_type='dividend'``。`dividend_cash` 暂不开放：`dividend_service` 的统计集合
当前不含它（与 ``core/constants.DIVIDEND_TXN_TYPES`` 存在既有漂移），允许切换会造出
「已再投但统计不认」的新分叉；该漂移另开卡处理。
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Optional

from sqlalchemy.orm import Session

from app.core.constants import PositionSource
from app.core.money import Money
from app.domains.positions.models import Position
from app.domains.transactions.models import Transaction
from app.services.transaction.trading import TransactionService

DIVIDEND_MODE_CASH = 'cash'
DIVIDEND_MODE_REINVEST = 'reinvest'
EDITABLE_DIVIDEND_TYPES = ('dividend',)


class DividendPairError(ValueError):
    """分红方式编辑的业务错误：调用方转成 400（不依赖 HTTP 栈）。"""


@dataclass(frozen=True)
class DividendPair:
    """一条分红流水的派生分红方式。"""

    mode: str
    nav: Optional[float] = None
    shares: Optional[float] = None
    buy_id: Optional[int] = None

    def row_fields(self) -> dict:
        return {
            'dividend_mode': self.mode,
            'reinvest_nav': self.nav,
            'reinvest_shares': self.shares,
        }


def row_fields(pair: Optional[DividendPair]) -> dict:
    """序列化用的固定键集：非分红 / 现金分红也要给 ``None``，避免前端缺键。"""
    if pair is None:
        return {'dividend_mode': None, 'reinvest_nav': None, 'reinvest_shares': None}
    return pair.row_fields()


def pair_map(db: Session, family_id: int, txns: list[Transaction]) -> dict[int, DividendPair]:
    """批量解析一组流水的分红方式（一次查询，禁止逐行 N+1）。

    只认 ``dividend``；非分红流水不出现在结果里。组内有多笔 ``buy`` 时仍算再投
    （与 ``dividend_service._reinvest_group_ids`` 的「存在即再投」一致），条款取最早一笔，
    真正的「能否编辑」由 :func:`apply_edit` 校验。
    """
    group_ids = {t.link_group_id for t in txns if t.txn_type in EDITABLE_DIVIDEND_TYPES and t.link_group_id}
    groups: dict[str, list[Transaction]] = {}
    if group_ids:
        buys = (
            db.query(Transaction)
            .filter(
                Transaction.family_id == family_id,
                Transaction.txn_type == 'buy',
                Transaction.link_group_id.in_(group_ids),
            )
            .order_by(Transaction.id)
            .all()
        )
        for buy in buys:
            groups.setdefault(buy.link_group_id, []).append(buy)

    result: dict[int, DividendPair] = {}
    for txn in txns:
        if txn.txn_type not in EDITABLE_DIVIDEND_TYPES:
            continue
        buys = groups.get(txn.link_group_id) if txn.link_group_id else None
        if buys:
            buy = buys[0]
            result[txn.id] = DividendPair(
                DIVIDEND_MODE_REINVEST,
                Money.price_units_to_yuan(buy.price),
                Money.min_unit_to_shares(buy.quantity),
                buy.id,
            )
        else:
            result[txn.id] = DividendPair(DIVIDEND_MODE_CASH)
    return result


def pair_of(db: Session, family_id: int, txn: Transaction) -> Optional[DividendPair]:
    """单条流水的分红方式；非分红返回 ``None``。"""
    return pair_map(db, family_id, [txn]).get(txn.id)


def attach_row_fields(db: Session, family_id: int, txns: list[Transaction], rows: list[dict]) -> list[dict]:
    """把分红方式批量回填到已经序列化好的列表行（一次查询，禁止逐行 N+1）。

    放在这里而不是各序列化函数里：`/api/transactions`、账本 Tab、持仓抽屉三处的
    行结构本来就不完全一致，但「分红方式」这三个键必须同源、同口径。调用方只多一行。
    """
    if not txns or not rows:
        return rows
    pairs = pair_map(db, family_id, txns)
    for txn, row in zip(txns, rows):
        row.update(row_fields(pairs.get(txn.id)))
    return rows


def terms(db: Session, txn: Transaction) -> Optional[dict]:
    """分红方式的可读快照（审计用）。"""
    pair = pair_of(db, txn.family_id, txn)
    if pair is None:
        return None
    return {
        'mode': pair.mode,
        'buy_id': pair.buy_id,
        'nav': pair.nav,
        'shares': pair.shares,
        'amount': Money.cents_to_yuan(txn.amount or 0),
    }


def edit_reason(data: dict) -> str:
    mode = data.get('dividend_mode')
    if mode == DIVIDEND_MODE_CASH:
        return '编辑交易：分红方式改为现金分红'
    if mode == DIVIDEND_MODE_REINVEST:
        return '编辑交易：分红方式改为红利再投资'
    return '编辑交易：更新红利再投资条款'


def apply_edit(db: Session, txn: Transaction, data: dict) -> bool:
    """在通用字段补丁之后应用分红方式/再投条款；返回是否改动了配对流水。

    调用方（``ledger_write_service.update_ledger_transaction``）负责：
    - 先完成 amount / 日期 / 备注等通用补丁（``_patch_ledger_transaction``）；
    - 把 :class:`DividendPairError` 转成 400。

    配对流水变化时本函数自己按 ``txn.position_id`` 重算持仓——判定与动作放在一起，
    调用方就不必再维护一个「changed 才重算」的分支。
    """
    has_pair_input = any(key in data for key in ('dividend_mode', 'reinvest_nav', 'reinvest_shares'))
    if txn.txn_type not in EDITABLE_DIVIDEND_TYPES:
        if has_pair_input:
            raise DividendPairError('只有分红流水可以设置分红方式')
        return False

    mode = data.get('dividend_mode')
    if mode is not None and mode not in (DIVIDEND_MODE_CASH, DIVIDEND_MODE_REINVEST):
        raise DividendPairError('分红方式取值非法')

    # 分红金额改了，已实现盈亏必须跟着走（现金与再投同口径）。
    if 'amount' in data:
        txn.realized_pnl = int(txn.amount or 0)

    if not has_pair_input:
        return False

    before = terms(db, txn)
    if mode == DIVIDEND_MODE_CASH:
        changed = _switch_to_cash(db, txn)
    elif mode == DIVIDEND_MODE_REINVEST:
        changed = _switch_to_reinvest(db, txn, data.get('reinvest_nav'), data.get('reinvest_shares'))
    else:
        changed = _sync_pair(db, txn, data.get('reinvest_nav'), data.get('reinvest_shares'))

    if changed:
        # 生产 / 测试会话都是 autoflush=False：不显式 flush，下面的 terms() 与
        # 随后的持仓重算都还看得见「已删除 / 已改值」的旧行。
        db.flush()
        after = terms(db, txn)
        # 延迟导入：transaction_edit / position_service 只依赖领域模型与更底层的服务，
        # 放在函数内避免任何加载期循环。
        from app.services.transaction import transaction_edit  # noqa: PLC0415

        transaction_edit.record_pair_change(
            db,
            txn,
            reason=edit_reason(data),
            before=before,
            after=after,
        )
        if txn.position_id:
            from app.services.position.position_service import PositionService  # noqa: PLC0415

            PositionService.recompute_position_from_transactions(db, txn.position_id)
    return changed


def _switch_to_cash(db: Session, txn: Transaction) -> bool:
    rows = _group_rows(db, txn)
    others = [row for row in rows if row.id != txn.id]
    amount_cents = int(txn.amount or 0)

    if not others:
        changed = bool(txn.quantity or txn.price or txn.import_hash) or int(txn.realized_pnl or 0) != amount_cents
        txn.quantity = 0
        txn.price = 0
        txn.realized_pnl = amount_cents
        txn.import_hash = None
        return changed

    buys = [row for row in others if row.txn_type == 'buy']
    if len(others) != 1 or len(buys) != 1:
        raise DividendPairError('该分红与其他流水成组，不能改为现金分红')

    db.delete(buys[0])
    txn.link_group_id = None
    txn.quantity = 0
    txn.price = 0
    txn.realized_pnl = amount_cents
    txn.import_hash = None
    return True


def _switch_to_reinvest(db: Session, txn: Transaction, nav, shares) -> bool:
    position = _require_position(db, txn)
    nav_value = _positive_number(nav, '再投净值')
    shares_value = _positive_number(shares, '再投份额')
    if int(txn.amount or 0) <= 0:
        raise DividendPairError('分红金额必须大于 0')

    rows = _group_rows(db, txn)
    others = [row for row in rows if row.id != txn.id]
    buys = [row for row in others if row.txn_type == 'buy']
    if others and (len(others) != 1 or len(buys) != 1):
        raise DividendPairError('该分红与其他流水成组，不能改为红利再投资')
    if buys:
        return _update_pair(db, txn, buys[0], nav_value, shares_value)

    group_id = uuid.uuid4().hex
    txn.link_group_id = group_id
    txn.quantity = 0
    txn.price = 0
    txn.realized_pnl = int(txn.amount or 0)
    txn.import_hash = None

    price_units = Money.yuan_to_price_units(nav_value)
    qty_units = Money.shares_to_min_unit(shares_value)
    TransactionService.create(
        db=db,
        position_id=position.id,
        txn_type='buy',
        symbol=txn.symbol or position.symbol,
        trade_date=txn.trade_date,
        confirm_date=txn.confirm_date,
        asset_type=txn.asset_type or position.asset_type,
        link_group_id=group_id,
        quantity=qty_units,
        price=price_units,
        fee=0,
        amount=Money.multiply_price_quantity(price_units, qty_units),
        realized_pnl=0,
        status='success',
        entry_status='success',
        position_name=txn.position_name or position.name,
        account_name=txn.account_name or position.account_name,
        ledger_id=txn.ledger_id or position.ledger_id,
        notes='红利再投资（申购）',
        import_hash=None,
        family_id=txn.family_id,
        source=txn.source or PositionSource.MANUAL.value,
    )
    db.flush()
    return True


def _sync_pair(db: Session, txn: Transaction, nav, shares) -> bool:
    rows = _group_rows(db, txn)
    others = [row for row in rows if row.id != txn.id]
    buys = [row for row in others if row.txn_type == 'buy']
    if len(others) != 1 or len(buys) != 1:
        raise DividendPairError('该分红当前不是可编辑的红利再投资配对')
    if nav is None or shares is None:
        raise DividendPairError('更新红利再投资需同时提供净值和份额')
    return _update_pair(
        db,
        txn,
        buys[0],
        _positive_number(nav, '再投净值'),
        _positive_number(shares, '再投份额'),
    )


def _update_pair(db: Session, txn: Transaction, buy: Transaction, nav: float, shares: float) -> bool:
    price_units = Money.yuan_to_price_units(nav)
    qty_units = Money.shares_to_min_unit(shares)
    amount_cents = Money.multiply_price_quantity(price_units, qty_units)
    amount_cents = int(amount_cents)
    dividend_amount = int(txn.amount or 0)

    changed = (
        int(buy.price or 0) != price_units
        or int(buy.quantity or 0) != qty_units
        or int(buy.amount or 0) != amount_cents
        or buy.trade_date != txn.trade_date
        or buy.confirm_date != txn.confirm_date
        or int(txn.quantity or 0) != 0
        or int(txn.price or 0) != 0
        or int(txn.realized_pnl or 0) != dividend_amount
        or buy.import_hash is not None
        or txn.import_hash is not None
    )

    buy.price = price_units
    buy.quantity = qty_units
    buy.amount = amount_cents
    buy.trade_date = txn.trade_date
    buy.confirm_date = txn.confirm_date
    buy.import_hash = None
    txn.quantity = 0
    txn.price = 0
    txn.realized_pnl = dividend_amount
    txn.import_hash = None
    return changed


def _group_rows(db: Session, txn: Transaction) -> list[Transaction]:
    if not txn.link_group_id:
        return []
    return (
        db.query(Transaction)
        .filter(
            Transaction.family_id == txn.family_id,
            Transaction.link_group_id == txn.link_group_id,
        )
        .order_by(Transaction.id)
        .all()
    )


def _require_position(db: Session, txn: Transaction) -> Position:
    if not txn.position_id:
        raise DividendPairError('该分红未关联持仓，无法改为红利再投资')
    position = db.query(Position).filter(Position.id == txn.position_id, Position.family_id == txn.family_id).first()
    if not position:
        raise DividendPairError('该分红关联的持仓不存在，无法改为红利再投资')
    return position


def _positive_number(value, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        raise DividendPairError(f'{label}必须是大于 0 的数字')
    return float(value)
