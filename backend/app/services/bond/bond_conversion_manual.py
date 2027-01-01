# -*- coding: utf-8 -*-
"""手动记账：可转债转股（M29 / P2）。

输入债持仓 + 转股张数（可补转股价/正股代码），由条款带出正股与转股价，
算应得股数与碎股现金，生成「债腿 withdraw + 股腿 deposit」并复用
`apply_carryover` 做账面价值结转；手续费/金额口径与导入转股完全同源。
"""

from __future__ import annotations

from datetime import date
from decimal import ROUND_FLOOR, ROUND_HALF_UP, Decimal
from typing import Any, Dict, Optional

from loguru import logger
from sqlalchemy.orm import Session

from app.core.money import Money
from app.core.symbol_utils import StockCodeNormalizer, symbol_identity
from app.core.venues import EXCHANGE
from app.domains.positions.models import Position
from app.services.bond.bond_conversion_carryover import apply_carryover
from app.services.position import recompute_from_transactions
from app.services.transaction import TransactionService

_NORMALIZER = StockCodeNormalizer()


def _parse_day(value: Any) -> Optional[date]:
    if isinstance(value, date):
        return value
    text = str(value or '').strip()[:10]
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def _load_terms(bond_symbol: str):
    """读 market 域条款（正股代码 / 名称 / 转股价）；不可达或缺失返回 None（降级）。"""
    try:
        from app.core.database import market_session  # noqa: PLC0415
        from app.domains.securities.models import ConvertibleBondTerm  # noqa: PLC0415

        with market_session() as mdb:
            return mdb.query(ConvertibleBondTerm).filter(ConvertibleBondTerm.symbol == bond_symbol).first()
    except Exception as exc:  # noqa: BLE001
        logger.warning(f'[bond_convert] 读取条款失败，降级为手填正股/转股价：{exc}')
        return None


def _normalize_stock(raw: str) -> str:
    normalized, _market, suggested = _NORMALIZER.normalize(raw, venue=EXCHANGE)
    return normalized or raw


def _resolve_target(data: Dict[str, Any], terms) -> tuple[str, str]:
    raw_target = data.get('target_symbol') or (terms.stock_symbol if terms else None)
    if not raw_target:
        raise ValueError('缺少正股代码（条款未命中时请手工填写）')
    symbol = _normalize_stock(str(raw_target).strip())
    name = data.get('target_name') or (terms.stock_name if terms else None) or symbol
    return symbol, str(name)


def _resolve_convert_price(data: Dict[str, Any], terms) -> Decimal:
    raw_price = data.get('convert_price')
    if raw_price not in (None, '', 0):
        price = Decimal(str(raw_price))
    elif terms and terms.convert_price:
        price = Decimal(str(terms.convert_price))
    else:
        raise ValueError('缺转股价（条款未命中时请手工填写）')
    if price <= 0:
        raise ValueError('转股价必须大于 0')
    return price


def _resolve_stock_qty(data: Dict[str, Any], bond_qty: Decimal, convert_price: Decimal) -> Decimal:
    if data.get('stock_quantity') not in (None, ''):
        stock_qty = Decimal(str(data.get('stock_quantity')))
    else:
        stock_qty = (bond_qty * Decimal('100') / convert_price).to_integral_value(rounding=ROUND_FLOOR)
    if stock_qty <= 0:
        raise ValueError('折算股数为 0，无法转股')
    return stock_qty


def _find_or_create_stock_position(
    db: Session,
    bond_pos: Position,
    stock_symbol: str,
    stock_name: str,
) -> Position:
    norm = symbol_identity(stock_symbol, 'stock')
    existing = (
        db.query(Position)
        .filter_by(ledger_id=bond_pos.ledger_id, family_id=bond_pos.family_id, symbol_norm=norm)
        .first()
    )
    if existing is not None:
        return existing
    account_name = bond_pos.account_name or ''
    if bond_pos.ledger_id:
        from app.domains.ledgers.models import Ledger  # noqa: PLC0415

        ledger = db.query(Ledger).filter_by(id=bond_pos.ledger_id).first()
        account_name = account_name or (ledger.name if ledger else '')
    pos = Position(
        family_id=bond_pos.family_id,
        ledger_id=bond_pos.ledger_id,
        symbol=stock_symbol,
        name=stock_name,
        market='CN_A',
        asset_type='stock',
        quantity=0,
        avg_price=0,
        current_price=0,
        account_name=account_name,
        allocation=bond_pos.allocation or 'longterm',
        source='manual',
    )
    db.add(pos)
    db.flush()
    return pos


def create_manual_conversion(db: Session, family_id: int, data: Dict[str, Any]) -> Position:
    """创建一笔手动可转债转股，返回正股持仓。"""
    bond_pos = db.query(Position).filter_by(id=data.get('position_id'), family_id=family_id).first()
    if bond_pos is None:
        raise ValueError('指定的债券持仓不存在')
    if bond_pos.asset_type != 'bond':
        raise ValueError('所选持仓不是可转债')
    bond_qty = Decimal(str(data.get('quantity') or 0))
    qty_units = Money.shares_to_min_unit(bond_qty)
    if bond_qty <= 0 or qty_units <= 0:
        raise ValueError('转股张数必须大于 0')
    if qty_units > (bond_pos.quantity or 0):
        raise ValueError('转股张数超过当前持有')
    trade_date = _parse_day(data.get('trade_date'))
    if trade_date is None:
        raise ValueError('转股日期格式错误（应为 YYYY-MM-DD）')
    confirm_date = _parse_day(data.get('confirm_date')) or trade_date

    terms = _load_terms(bond_pos.symbol)
    stock_symbol, stock_name = _resolve_target(data, terms)
    convert_price = _resolve_convert_price(data, terms)
    stock_qty = _resolve_stock_qty(data, bond_qty, convert_price)
    stock_qty_units = Money.shares_to_min_unit(stock_qty)
    face_cents = int(qty_units)
    gross_cents = Money.yuan_to_cents((stock_qty * convert_price).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))
    if gross_cents > face_cents:
        raise ValueError('股腿金额（股数×转股价）超过债面值，请检查股数/转股价')
    stock_pos = _find_or_create_stock_position(db, bond_pos, stock_symbol, stock_name)
    account_name = bond_pos.account_name or stock_pos.account_name or ''
    book_cost = Money.multiply_price_quantity(int(bond_pos.avg_price or 0), qty_units)
    common = {
        'ledger_id': bond_pos.ledger_id,
        'family_id': family_id,
        'source': 'manual',
        'account_name': account_name,
        'trade_date': trade_date,
        'confirm_date': confirm_date,
    }
    bond_txn = TransactionService.create(
        db=db,
        position_id=bond_pos.id,
        symbol=bond_pos.symbol,
        asset_type='bond',
        txn_type='withdraw',
        quantity=qty_units,
        price=int(bond_pos.avg_price or 0),
        amount=book_cost,
        fee=0,
        position_name=bond_pos.name,
        **common,
    )
    stock_txn = TransactionService.create(
        db=db,
        position_id=stock_pos.id,
        symbol=stock_symbol,
        asset_type='stock',
        txn_type='deposit',
        quantity=stock_qty_units,
        price=Money.yuan_to_price_units(convert_price),
        amount=gross_cents,
        fee=0,
        position_name=stock_pos.name,
        **common,
    )
    db.flush()
    apply_carryover(
        db,
        family_id,
        bond_txn_id=bond_txn.id,
        stock_txn_id=stock_txn.id,
        reason='手动记账可转债转股',
        source='manual',
        operation_rule='bond_convert.manual_v1',
        operation_evidence={
            'bond_symbol': bond_pos.symbol,
            'stock_symbol': stock_symbol,
            'bond_quantity': float(bond_qty),
            'stock_quantity': float(stock_qty),
            'convert_price': float(convert_price),
            'fractional_cash_cents': face_cents - gross_cents,
            'source': 'manual',
        },
    )
    recompute_from_transactions(db, bond_pos.id)
    recompute_from_transactions(db, stock_pos.id)
    db.flush()
    db.refresh(stock_pos)
    return stock_pos


__all__ = ['create_manual_conversion']
