# -*- coding: utf-8 -*-
"""转托管（venue transfer）：同一只基金在场内 / 场外两个交易场所之间迁移份额。

设计依据：``docs/working-notes/venue-transfer-lof-arbitrage-design-2026-12-04.md``。

## 为什么是两条流水（``sell`` + ``buy``）

**不新增 `txn_type='transfer'`**：新增枚举要同步导入器、XIRR、盈亏口径、持仓重算、
对账、汇总等 8 处白名单，其中 5 处「不报错、只是少算」。基金转换已经趟过这条河
（``conversion_service``），形态直接照抄：同 ``link_group_id`` 的 2 条流水，
读侧由 ``conversion_meta.group_fields`` 给出 ``display_type='transfer'`` 与组信息。

- 转出腿：``sell``，价 = 持仓成本均价 ⇒ 已实现盈亏 = **−转托管费**（价−成本 = 0）；
- 转入腿：``buy``，同价、同份额、`fee=0`（费用只记一腿，否则成本被抬高一次）；
- 两腿同日同额 ⇒ 账户现金流净 0，L1 净投入不动（``buy``/``sell`` 是 L2 层）。

## 为什么不能用 deposit / withdraw

L1 的定义是「钱跨出本账户集合」，而 ``pair_internal_transfers`` 要求配对的两笔
分属**不同** ``ledger_id``。同一本账里的存取配不上，只会把累计入金与累计出金各
顶高一次，XIRR 还会把这笔「没动的钱」当成一次新投入。

## 场所换算不是"改个前缀"

- `symbol`：场外裸码 ↔ 场内 `{MARKET}{CODE6}`（``normalize_by_venue``，禁止各模块自拼）；
- `asset_type`：场外 `fund` ↔ 场内 `etf`。这不是装饰：``position_price_job._classify``
  按 asset_type 分桶定价（`fund`→净值、`etf`→`price_history` 收盘价），类型错了，
  价格就取错源。LOF 在场内按 ETF 规则交易（D139 已确立）。

## 边界（本文件不管的事）

- **跨账本迁移**：不做。真要做时两条腿分落两本账，现金残差各自失真、家庭合计为 0，
  是另一套口径（设计 §6）。
- **转托管失败退回**：P2，用反向 transfer 表达。
- 份额部分迁移：支持，转出腿按传入份额、转入腿同额。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from typing import Optional

from sqlalchemy.orm import Session

from app.core.constants import PositionSource
from app.core.exceptions import ErrorCode, SBException
from app.core.money import Money
from app.core.symbol_utils import normalize_by_venue
from app.core.venues import EXCHANGE, OTC, normalize_venue, venue_of_row
from app.domains.ledgers.models import Ledger
from app.domains.positions.models import Position
from app.domains.transactions.models import Transaction
from app.services.position.position_service import PositionService
from app.services.position.position_write_support import _find_existing_position

#: 场所 → 该场所下的资产类型。场外是公募基金，场内是交易所挂牌的 LOF / ETF。
_VENUE_ASSET_TYPE = {OTC: 'fund', EXCHANGE: 'etf'}

#: 允许迁移的来源类型。货基（`money_fund`）不在其中：场内货基靠代码段识别
#: （`core/venues.SH_EXCHANGE_MONEY_FUND_RE`），与 LOF 转托管不是同一条链路。
_TRANSFERABLE_ASSET_TYPES = frozenset({'fund', 'etf'})


@dataclass(frozen=True)
class _TransferContext:
    """一次转托管的两端身份与数量（校验完成后冻结，避免中途被改）。"""

    position: Position
    from_venue: str
    to_venue: str
    symbol_to: str
    asset_type_to: str
    market_to: Optional[str]
    shares: float
    price: float
    day: date
    account_name: Optional[str]
    backfill_cleared: bool = False


class VenueTransferService:
    """转托管落库（单事务，两腿同组）。"""

    @staticmethod
    def submit_transfer(
        db: Session,
        *,
        position_id: int,
        to_venue: str,
        idempotency_key: str,
        family_id: int,
        quantity: Optional[float] = None,
        fee: float = 0.0,
        trade_date: Optional[date] = None,
        ledger_id: Optional[int] = None,
        notes: Optional[str] = None,
    ) -> dict:
        """把 ``position_id`` 的份额迁移到 ``to_venue``，返回组信息与两腿概要。

        幂等：同 ``idempotency_key`` 重复提交 → 409（信封同基金转换），
        并发撞唯一约束也在此收敛，不冒成 500。
        """
        _assert_not_duplicate(db, idempotency_key, family_id)
        ctx = _resolve_context(
            db,
            position_id=position_id,
            to_venue=to_venue,
            family_id=family_id,
            quantity=quantity,
            trade_date=trade_date,
            ledger_id=ledger_id,
        )
        group_id = str(idempotency_key)
        group_no = f'T{ctx.day.strftime("%Y%m%d")}{group_id[:6].upper()}'
        direction = f'{ctx.from_venue}->{ctx.to_venue}'

        # auto_purchase=False：转出腿的"回款"是账内搬家，不是可再投资的现金，
        # 开着会触发 #1137 的自动申购（转换已在同一位置踩过）。
        PositionService.process_sell_or_withdraw(
            db,
            _out_leg(ctx, group_id, group_no, direction, fee, notes),
            skip_lot_check=True,
            auto_purchase=False,
        )
        target_position = PositionService.process_buy_or_deposit(
            db, _in_leg(ctx, group_id, group_no, direction, notes), force_create_position=True
        )
        if ctx.backfill_cleared and target_position is not None:
            # 历史回填重开锚点后，卖出腿已存在的目标持仓要按全量流水重算净额，
            # 不能停在「只加了本笔转入」的中间态。
            PositionService.recompute_position_from_transactions(db, target_position.id)
        _assert_both_legs(db, group_id, _family_id(ctx.position))
        return {
            'link_group_id': group_id,
            'group_no': group_no,
            'direction': direction,
            'quantity': ctx.shares,
            'price': ctx.price,
            'fee': float(fee or 0),
            'from_symbol': ctx.position.symbol,
            'to_symbol': ctx.symbol_to,
            'backfill_cleared': ctx.backfill_cleared,
        }


def _assert_not_duplicate(db: Session, idempotency_key: str, family_id: int) -> None:
    """幂等预检（先于任何持仓查询）：重提时持仓可能已被清仓，早退才能给稳定 409。

    两条腿的 ``import_hash`` 都查：历史/异常残留可能只落了转入腿，若只查转出腿
    会放行重提，再叠出一组完整腿造成重复。
    """
    hashes = [f'{idempotency_key}#transfer-out', f'{idempotency_key}#transfer-in']
    dup = (
        db.query(Transaction)
        .filter(Transaction.import_hash.in_(hashes), Transaction.family_id == family_id)
        .order_by(Transaction.id.asc())
        .first()
    )
    if not dup:
        return
    group_id = dup.link_group_id or str(idempotency_key)
    raise SBException(
        code=ErrorCode.DUPLICATE_ENTRY.code,
        message=f'该笔转托管已记录（组 {group_id}），请勿重复提交',
        status_code=409,
        detail={'link_group_id': group_id, 'duplicated': True},
    )


def _assert_both_legs(db: Session, group_id: str, family_id: int) -> None:
    """提交后校验两腿都在：缺任一腿立即抛错，由事务回滚整组，绝不留半组。"""
    hashes = (f'{group_id}#transfer-out', f'{group_id}#transfer-in')
    found = {
        row[0]
        for row in db.query(Transaction.import_hash)
        .filter(Transaction.import_hash.in_(hashes), Transaction.family_id == family_id)
        .all()
    }
    missing = [h for h in hashes if h not in found]
    if missing:
        raise SBException(
            code=ErrorCode.INVALID_PARAMS.code,
            message=f'转托管落库不完整（缺少 {", ".join(missing)}），已回滚，请重试',
            status_code=500,
            detail={'link_group_id': group_id, 'missing': missing},
        )


def _resolve_context(
    db: Session,
    *,
    position_id: int,
    to_venue: str,
    family_id: int,
    quantity: Optional[float],
    trade_date: Optional[date],
    ledger_id: Optional[int],
) -> _TransferContext:
    """校验并算出两端的 symbol / asset_type / 份额 / 价格。任一条不成立都报错不放行。"""
    position = db.query(Position).filter_by(id=position_id, family_id=family_id).first()
    if not position:
        raise ValueError('指定的持仓不存在')
    if ledger_id and position.ledger_id and int(ledger_id) != int(position.ledger_id):
        raise ValueError('转托管必须在同一账户内进行（本版不支持跨账本迁移）')

    from_venue = venue_of_row(position.symbol, position.asset_type)
    if not from_venue:
        raise ValueError('该持仓没有交易场所（投顾组合 / 银行理财 / 指数不支持转托管）')
    target_venue = normalize_venue(to_venue)
    if target_venue == from_venue:
        raise ValueError(f'转出与转入场所相同（{from_venue}），无需转托管')
    if position.asset_type not in _TRANSFERABLE_ASSET_TYPES:
        raise ValueError('只有公募基金 / 场内 LOF 支持转托管')

    shares = _resolve_shares(position, quantity)
    price = Money.price_units_to_yuan(position.avg_price or 0)
    if price <= 0:
        raise ValueError('该持仓成本价缺失，无法按成本结转；请先修正持仓成本')

    symbol_to, market_to, _ = normalize_by_venue(position.symbol, target_venue)
    if not symbol_to:
        raise ValueError(f'无法把 {position.symbol} 换算成 {target_venue} 形态，请核对代码')

    ledger = db.query(Ledger).filter_by(id=position.ledger_id).first()
    day = trade_date or date.today()
    return _TransferContext(
        position=position,
        from_venue=from_venue,
        to_venue=target_venue,
        symbol_to=symbol_to,
        asset_type_to=_VENUE_ASSET_TYPE[target_venue],
        market_to=market_to,
        shares=shares,
        price=price,
        # 两腿同日是「现金流净 0 + 可按组折叠」的前提，故不给两腿不同日期。
        # 用**到账日**而非申请日：份额在到账日才真正落在目标场所，确认日同此。
        day=day,
        account_name=position.account_name or (ledger.name if ledger else None),
        backfill_cleared=_needs_backfill_cleared(
            db,
            ledger_id=position.ledger_id,
            family_id=_family_id(position),
            symbol=symbol_to,
            venue=target_venue,
            day=day,
        ),
    )


def _needs_backfill_cleared(
    db: Session,
    *,
    ledger_id,
    family_id: int,
    symbol: str,
    venue: str,
    day: date,
) -> bool:
    """目标持仓已清仓且本笔日期不晚于清仓日 ⇒ 属于历史回填，不能按新一轮周期重开。

    若走常规 ``reactivate_cleared_position``，锚点落在清仓日，历史转入日 <= 清仓日
    会被锚点排除，转入等于没记（162719 的场内清仓目标即如此）。
    """
    target = _find_existing_position(
        db, ledger_id=ledger_id, family_id=family_id, symbol=symbol, venue=venue, active_only=False
    )
    if target is None or target.ownership_status != 'cleared' or target.cleared_at is None:
        return False
    cleared_day = target.cleared_at.date() if hasattr(target.cleared_at, 'date') else target.cleared_at
    return day <= cleared_day


def _resolve_shares(position: Position, quantity: Optional[float]) -> float:
    """份额：缺省或 <=0 = 全部；超持有量一律拒绝（不清仓、不静默截断）。"""
    holding = Money.min_unit_to_shares(position.quantity or 0)
    shares = float(quantity) if quantity and quantity > 0 else holding
    if shares <= 0:
        raise ValueError('转托管份额必须大于 0')
    if shares > holding + 1e-9:
        raise ValueError(f'转托管份额 {shares} 超过当前持有 {holding}')
    return shares


def _out_leg(ctx: _TransferContext, group_id: str, group_no: str, direction: str, fee, notes) -> dict:
    """转出腿（sell，价 = 成本均价）。费用只记这一腿，realized 恰为 −fee。"""
    return {
        'position_id': ctx.position.id,
        'op_type': 'sell',
        'symbol': ctx.position.symbol,
        'asset_type': ctx.position.asset_type,
        'quantity': ctx.shares,
        'avg_price': ctx.price,
        'fee': float(fee or 0),
        'trade_date': ctx.day,
        'confirm_date': ctx.day,
        'link_group_id': group_id,
        'import_hash': f'{group_id}#transfer-out',
        'notes': notes or f'转托管-转出（{direction}）',
        'ledger_id': ctx.position.ledger_id,
        'family_id': _family_id(ctx.position),
        'source': PositionSource.MANUAL.value,
        'price_basis': 'cost',
        'extra': _leg_extra('out', group_no, direction, ctx.symbol_to),
    }


def _in_leg(ctx: _TransferContext, group_id: str, group_no: str, direction: str, notes) -> dict:
    """转入腿（buy，同价同量、fee=0）。场所换算后的身份在这里落地。"""
    return {
        'symbol': ctx.symbol_to,
        'op_type': 'buy',
        'asset_type': ctx.asset_type_to,
        'quantity': ctx.shares,
        'avg_price': ctx.price,
        'fee': 0.0,
        'trade_date': ctx.day,
        'confirm_date': ctx.day,
        'link_group_id': group_id,
        'import_hash': f'{group_id}#transfer-in',
        'notes': notes or f'转托管-转入（{direction}）',
        'ledger_id': ctx.position.ledger_id,
        'family_id': _family_id(ctx.position),
        'account_name': ctx.account_name,
        'name': ctx.position.name,
        'market': ctx.market_to or ctx.position.market,
        'source': PositionSource.MANUAL.value,
        'price_basis': 'cost',
        'skip_lot_check': True,
        'backfill_cleared': ctx.backfill_cleared,
        'extra': _leg_extra('in', group_no, direction, ctx.position.symbol),
    }


def _family_id(position: Position) -> int:
    """持仓所属家庭（两腿必须同 family，否则读侧按 family 过滤会把腿拆散）。"""
    return int(position.family_id)


def _leg_extra(role: str, group_no: str, direction: str, peer_symbol: str) -> str:
    """两腿的组内元数据（读侧 `transfer_meta` 与折叠展示都按它解析）。"""
    return json.dumps(
        {
            'transfer': {
                'v': 1,
                'role': role,
                'group_no': group_no,
                'direction': direction,
                'peer_symbol': peer_symbol,
            }
        },
        ensure_ascii=False,
    )


__all__ = ['VenueTransferService']
