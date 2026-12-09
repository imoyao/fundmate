# -*- coding: utf-8 -*-
"""演示账户的**播种**。

设计纪律（与 docs/dev/demo-account.md §4 一致）：
- 持仓份额一律由 `PositionService.dispatch_position_op` 派生，**从不直接写 positions**；
- 名称一律从名录实读（`store.resolve_name`），价格一律取库里行情（`store.resolve_price`）；
- 计划内的每一步都能单独复算（给定同一份行情，结果确定），不使用随机数。
"""

import json
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional, Tuple

from loguru import logger
from sqlalchemy.orm import Session

from app.core.database import get_db  # noqa: F401  (类型提示用途，实际由 cli 传入)
from app.core.money import Money
from app.domains.families.models import Family, FamilyMember
from app.domains.ledgers.models import Ledger
from app.domains.portfolios.models import Portfolio
from app.domains.positions.models import Position
from app.domains.recurring.models import RecurringPlan
from app.domains.strategy.models import TargetAllocation
from app.domains.transactions.models import Transaction
from app.domains.users.models import User
from app.domains.watchlist.models import WatchlistItem
from app.services.dividend_tax_service import record_tax
from app.services.position_service import PositionService
from app.services.reconciliation_service import run_reconciliation
from app.services.summary_service import write_asset_snapshot
from app.services.trading import TransactionService
from scripts.demo import reset, spec, store

PORTFOLIO_ALLOCATION = {'growth': 'longterm', 'steady': 'stable', 'cash': 'liquid'}

# 场内整手单位：股票/ETF 100 股，可转债 10 张
LOT_SIZE = {'stock': 100, 'etf': 100, 'bond': 10}


def _lot(asset_type: str) -> int:
    return LOT_SIZE.get(asset_type, 1)


def _round_qty(value: float, asset_type: str) -> float:
    """份额取整口径：场内按整手向下取整，场外保留 4 位小数。"""
    lot = _lot(asset_type)
    if lot > 1:
        return float(int(value // lot) * lot)
    return round(value, 4)


def _round_sell_qty(value: float, asset_type: str) -> float:
    """卖出份额口径：场外基金按**整数份**（`validate_sell` 对 fund 是 1 份起、步长 1，
    给 4 位小数会被判「步长不符」——这条是实测踩出来的，不是猜的）。"""
    lot = _lot(asset_type)
    if lot > 1:
        return float(int(value // lot) * lot)
    return float(int(value))


def _trade_date(raw: str) -> date:
    return datetime.strptime(raw, '%Y-%m-%d').date()


def _dt(day: date) -> datetime:
    """`transactions.trade_date` 是 DateTime 列：一律传 datetime，别让方言层去猜 date。"""
    return datetime.combine(day, datetime.min.time())


def _confirm_date(trade: date, asset_type: str) -> date:
    """确认日：场外基金/货基 T+1（跳过周末），场内当日确认。"""
    if asset_type not in ('fund', 'money_fund', 'bank_wealth', 'portfolio', 'bank'):
        return trade
    nxt = trade + timedelta(days=1)
    while nxt.weekday() >= 5:
        nxt += timedelta(days=1)
    return nxt


# ── 账户骨架 ────────────────────────────────────────────────────────────


def _create_identity(db: Session) -> Tuple[Family, User]:
    family = Family(name=spec.DEMO_FAMILY_NAME)
    db.add(family)
    db.flush()
    user = User(
        family_id=family.id,
        username=spec.DEMO_USERNAME,
        nickname=spec.DEMO_NICKNAME,
        email=spec.DEMO_EMAIL,
        role='admin',
        is_active=1,
    )
    db.add(user)
    db.flush()
    db.add(FamilyMember(family_id=family.id, name='本人', role='self', user_id=user.id, is_active=True))
    db.add(FamilyMember(family_id=family.id, name='配偶', role='spouse', is_active=True))
    db.flush()
    return family, user


def _create_portfolios(db: Session, family_id: int) -> Dict[str, Portfolio]:
    result: Dict[str, Portfolio] = {}
    for item in spec.PORTFOLIOS:
        portfolio = Portfolio(
            family_id=family_id,
            name=item.name,
            description=f'{item.name}：{item.purpose}',
            purpose=item.purpose,
            target_return=item.target_return,
            benchmark='CSI300',
            is_deleted=False,
        )
        db.add(portfolio)
        result[item.key] = portfolio
    db.flush()
    return result


def _create_ledgers(db: Session, family_id: int, portfolios: Dict[str, Portfolio]) -> Dict[str, Ledger]:
    result: Dict[str, Ledger] = {}
    for order, item in enumerate(spec.ACCOUNTS, start=1):
        ledger = Ledger(
            family_id=family_id,
            name=item.name,
            ledger_type=item.ledger_type,
            channel_category=item.channel_category,
            default_allocation=PORTFOLIO_ALLOCATION.get(item.portfolio, 'longterm'),
            fee_config=json.dumps(item.fee_config, ensure_ascii=False) if item.fee_config else None,
            is_active=item.is_active,
            display_order=order,
            portfolio_id=portfolios[item.portfolio].id,
        )
        db.add(ledger)
        result[item.key] = ledger
    db.flush()
    return result


# ── 交易执行 ────────────────────────────────────────────────────────────


def _buy_fee(asset_type: str, amount: float) -> Tuple[float, Dict[str, float]]:
    """按账户费率档算买入费用，并给出四类拆分（#2137 的四列要齐才落拆分）。"""
    commission = 0.0
    transfer = 0.0
    if asset_type in ('stock', 'etf'):
        commission = round(max(5.0, amount * 0.00025), 2)
        transfer = round(amount * 0.00001, 2)
    elif asset_type == 'bond':
        commission = round(max(1.0, amount * 0.0001), 2)
    elif asset_type == 'fund':
        commission = round(amount * 0.0015, 2)  # 1.5% 申购费打 1 折
    return round(commission + transfer, 2), {
        'fee_commission': commission,
        'fee_stamp_duty': 0.0,
        'fee_transfer_fee': transfer,
        'fee_other': 0.0,
    }


def _sell_fee(asset_type: str, amount: float) -> Tuple[float, Dict[str, float]]:
    commission = stamp = transfer = 0.0
    if asset_type in ('stock', 'etf'):
        commission = round(max(5.0, amount * 0.00025), 2)
        transfer = round(amount * 0.00001, 2)
        if asset_type == 'stock':
            stamp = round(amount * 0.0005, 2)  # 印花税仅卖出
    elif asset_type == 'bond':
        commission = round(max(1.0, amount * 0.0001), 2)
    elif asset_type == 'fund':
        commission = round(amount * 0.005, 2)  # 持有不满 1 年 0.5% 赎回费
    return round(commission + stamp + transfer, 2), {
        'fee_commission': commission,
        'fee_stamp_duty': stamp,
        'fee_transfer_fee': transfer,
        'fee_other': 0.0,
    }


def _base_data(
    *,
    family_id: int,
    item: spec.Instrument,
    ledger_id: int,
    portfolio_id: int,
    name: str,
    op_type: str,
) -> dict:
    return {
        'family_id': family_id,
        'symbol': item.symbol,
        'name': name,
        'market': 'CN_A' if item.asset_type in ('stock', 'etf', 'bond', 'fund', 'money_fund') else '',
        'asset_type': item.asset_type,
        'venue': item.venue or None,
        'ledger_id': ledger_id,
        'portfolio_id': portfolio_id,
        'currency': 'CNY',
        'op_type': op_type,
        'source': 'manual',
        'valuation_mode': item.mode,
    }


def _do_buy(
    db: Session,
    *,
    family_id: int,
    item: spec.Instrument,
    ledger: Ledger,
    portfolio_id: int,
    name: str,
    trade: date,
    price: float,
    qty: Optional[float] = None,
    amount: Optional[float] = None,
    notes: str = '',
) -> Position:
    data = _base_data(
        family_id=family_id,
        item=item,
        ledger_id=ledger.id,
        portfolio_id=portfolio_id,
        name=name,
        op_type='buy',
    )
    data['trade_date'] = _dt(trade)
    data['confirm_date'] = _confirm_date(trade, item.asset_type)
    data['price_basis'] = 'market' if item.asset_type in ('stock', 'etf', 'bond') else 'nav'
    data['notes'] = notes or item.notes or None

    if item.mode == 'balance':
        data['amount'] = amount
        data['market_value_override'] = amount
        if item.maturity:
            data['maturity_date'] = _trade_date(item.maturity)
        return PositionService.dispatch_position_op(db, data, 'buy')

    gross = round(qty * price, 2)
    fee, breakdown = _buy_fee(item.asset_type, gross)
    data.update(
        quantity=qty,
        avg_price=price,
        amount=gross,
        fee=fee,
        **breakdown,
    )
    return PositionService.dispatch_position_op(db, data, 'buy')


def _do_sell(
    db: Session,
    *,
    family_id: int,
    item: spec.Instrument,
    position: Position,
    trade: date,
    price: float,
    qty: float,
    notes: str = '',
) -> Optional[Position]:
    gross = round(qty * price, 2)
    fee, breakdown = _sell_fee(item.asset_type, gross)
    data = _base_data(
        family_id=family_id,
        item=item,
        ledger_id=position.ledger_id,
        portfolio_id=position.portfolio_id or 0,
        name=position.name,
        op_type='sell',
    )
    data.update(
        position_id=position.id,
        quantity=qty,
        avg_price=price,
        trade_date=_dt(trade),
        confirm_date=_confirm_date(trade, item.asset_type),
        price_basis='market' if item.asset_type in ('stock', 'etf', 'bond') else 'nav',
        fee=fee,
        notes=notes or None,
        **breakdown,
    )
    return PositionService.dispatch_position_op(db, data, 'sell')


def _do_dividend(
    db: Session,
    *,
    family_id: int,
    position: Position,
    trade: date,
    amount: float,
    notes: str,
) -> None:
    PositionService.process_dividend(
        db,
        {
            'family_id': family_id,
            'position_id': position.id,
            'symbol': position.symbol,
            'asset_type': position.asset_type,
            'trade_date': _dt(trade),
            'confirm_date': trade,
            'dividend_amount': amount,
            'notes': notes,
        },
    )


def _do_reinvest(
    db: Session,
    *,
    family_id: int,
    item: spec.Instrument,
    position: Position,
    trade: date,
    amount: float,
    nav: float,
) -> None:
    PositionService.process_dividend_reinvest(
        db,
        {
            'family_id': family_id,
            'position_id': position.id,
            'symbol': position.symbol,
            'asset_type': position.asset_type,
            'trade_date': _dt(trade),
            'confirm_date': _confirm_date(trade, item.asset_type),
            'dividend_amount': amount,
            'nav': nav,
            'quantity': round(amount / nav, 4) if nav else 0,
            'notes': '红利再投资（演示）',
        },
    )


def _plan_quantities(item: spec.Instrument, current_price: float) -> List[Tuple[date, float]]:
    """把目标市值摊到各期买入：先算「卖出前需要持有多少」，再按权重拆分。"""
    target_qty = item.target_value / current_price
    pre_qty = target_qty
    if item.sell:
        fraction = item.sell[1]
        pre_qty = target_qty / (1 - fraction)
    if item.conversion:
        pre_qty /= 1 - item.conversion['out_fraction']
    pre_qty = _round_qty(pre_qty, item.asset_type)
    if pre_qty <= 0:
        raise ValueError(f'{item.symbol} 目标市值 {item.target_value} 元买不到一个最小单位')

    quantities: List[Tuple[date, float]] = []
    remaining = pre_qty
    buys = list(item.buys)
    for index, (raw_date, weight) in enumerate(buys):
        if index == len(buys) - 1:
            qty = _round_qty(remaining, item.asset_type)
        else:
            qty = _round_qty(pre_qty * weight, item.asset_type)
            remaining -= qty
        quantities.append((_trade_date(raw_date), qty))
    return quantities


def _seed_instrument(
    db: Session,
    *,
    family_id: int,
    item: spec.Instrument,
    ledgers: Dict[str, Ledger],
    portfolios: Dict[str, Portfolio],
) -> Dict[str, object]:
    ledger = ledgers[item.account]
    portfolio_id = ledger.portfolio_id or 0
    name = store.resolve_name(db, item.symbol, item.asset_type)

    if item.mode == 'balance':
        for raw_date, weight in item.buys:
            amount = round(item.target_value * weight, 2)
            _do_buy(
                db,
                family_id=family_id,
                item=item,
                ledger=ledger,
                portfolio_id=portfolio_id,
                name=name,
                trade=_trade_date(raw_date),
                price=0.0,
                amount=amount,
            )
        db.flush()
        return {'symbol': item.symbol, 'name': name, 'legs': len(item.buys)}

    if not item.buys:
        # 转换转入腿的持仓由 ConversionService 建，本函数不建（否则会多出一条无流水持仓）
        return {'symbol': item.symbol, 'name': name, 'legs': 0}

    price_now = store.resolve_price(db, item.symbol, item.asset_type)
    if not price_now:
        raise LookupError(f'{name}({item.symbol}) 取不到最新价格，无法按目标市值建仓')
    legs = 0
    position: Optional[Position] = None
    for trade, qty in _plan_quantities(item, price_now):
        buy_price = store.resolve_price_at(db, item.symbol, item.asset_type, trade)
        if not buy_price:
            raise LookupError(f'{name}({item.symbol}) 在 {trade} 取不到价格')
        position = _do_buy(
            db,
            family_id=family_id,
            item=item,
            ledger=ledger,
            portfolio_id=portfolio_id,
            name=name,
            trade=trade,
            price=buy_price,
            qty=qty,
        )
        legs += 1
    if position is None:
        raise ValueError(f'{name}({item.symbol}) 没有任何买入计划')

    if item.reinvest:
        raw_date, amount = item.reinvest
        nav = store.resolve_price_at(db, item.symbol, item.asset_type, _trade_date(raw_date))
        _do_reinvest(
            db,
            family_id=family_id,
            item=item,
            position=position,
            trade=_trade_date(raw_date),
            amount=float(amount),
            nav=nav or price_now,
        )
        legs += 1

    if item.dividend:
        raw_date, amount = item.dividend
        _do_dividend(
            db,
            family_id=family_id,
            position=position,
            trade=_trade_date(raw_date),
            amount=float(amount),
            notes='现金分红（演示）',
        )
        legs += 1

    if item.dividend_tax:
        raw_date, amount = item.dividend_tax
        record_tax(
            db,
            family_id,
            symbol=item.symbol,
            amount_cents=Money.yuan_to_cents(amount),
            tax_on=_trade_date(raw_date),
            account_name=ledger.name,
        )
        legs += 1

    if item.sell:
        raw_date, fraction = item.sell
        db.flush()
        db.refresh(position)
        sell_qty = _round_sell_qty(position.quantity / 10000.0 * fraction, item.asset_type)
        sell_price = store.resolve_price_at(db, item.symbol, item.asset_type, _trade_date(raw_date))
        if sell_qty <= 0:
            raise ValueError(f'{name}({item.symbol}) 卖出份额算成 0，检查目标市值与比例')
        _do_sell(
            db,
            family_id=family_id,
            item=item,
            position=position,
            trade=_trade_date(raw_date),
            price=sell_price or price_now,
            qty=sell_qty,
            notes='部分卖出（演示）',
        )
        legs += 1

    if item.conversion:
        db.flush()
        db.refresh(position)
        conv = item.conversion
        conv_date = _trade_date(conv['date'])
        # 转出份额必须是**整数**：转换层只校验「≤2 位小数」，但转出腿最终走
        # process_sell_or_withdraw → validate_sell（fund 是 1 份起、步长 1），
        # 小数份额会被判「步长不符」。两处口径不一致，这里按更严的一方取整。
        out_qty = float(int(position.quantity / 10000.0 * conv['out_fraction']))
        from app.services.conversion_service import ConversionService  # noqa: PLC0415

        ConversionService.submit_conversion(
            db,
            out_position_id=position.id,
            in_symbol=conv['to_symbol'],
            idempotency_key=f'demo-conv-{item.symbol}-{conv["date"]}',
            family_id=family_id,
            ledger_id=ledger.id,
            out_quantity=out_qty,
            # 不传 in_amount：转出腿要扣赎回费，自己算出来的金额必然比净额大一点点
            # （实测超 257.58 元被拒），交给服务按净额推导才是唯一正确口径
            trade_date=conv_date,
        )
        legs += 1

    db.flush()
    return {'symbol': item.symbol, 'name': name, 'legs': legs}


def _seed_recurring(db: Session, family_id: int, ledgers: Dict[str, Ledger]) -> int:
    count = 0
    for plan in spec.RECURRING_PLANS:
        ledger = ledgers[plan['account']]
        db.add(
            RecurringPlan(
                family_id=family_id,
                ledger_id=ledger.id,
                account_name=ledger.name,
                symbol=plan['symbol'],
                position_name=store.resolve_name(db, plan['symbol'], plan['asset_type']),
                asset_type=plan['asset_type'],
                amount=Money.yuan_to_cents(plan['amount']),
                frequency='monthly',
                day_of_period=plan['day'],
                start_date=_trade_date(plan['start']),
                status='active',
                note='演示定投计划',
            )
        )
        count += 1
    db.flush()
    return count


def _seed_targets(db: Session, family_id: int) -> int:
    for symbol, weight, note in spec.TARGET_ALLOCATIONS:
        db.add(
            TargetAllocation(
                family_id=family_id,
                symbol=symbol,
                target_weight=weight,
                notes=note,
                portfolio_id=0,  # 0 = 家庭默认档（不是 portfolios 的行）
            )
        )
    db.flush()
    return len(spec.TARGET_ALLOCATIONS)


def _seed_watchlist(db: Session, family_id: int) -> int:
    """自选：**先查后改**，因为买入路径已经静默建过一行（`_silent_ensure_watchlist`）。

    这里如果直接 INSERT，会在 (family_id, symbol, market, venue) 唯一键上撞车——
    实测报错原文：`UNIQUE constraint failed: watchlist.family_id, watchlist.symbol...`。
    """
    for row in spec.WATCHLIST:
        existing = (
            db.query(WatchlistItem)
            .filter(
                WatchlistItem.family_id == family_id,
                WatchlistItem.symbol == row['symbol'],
                WatchlistItem.market == 'CN_A',
                WatchlistItem.venue == row['venue'],
            )
            .first()
        )
        if existing is None:
            existing = WatchlistItem(
                family_id=family_id,
                symbol=row['symbol'],
                market='CN_A',
                asset_type=row['asset_type'],
                venue=row['venue'],
            )
            db.add(existing)
        existing.name = existing.name or store.resolve_name(db, row['symbol'], row['asset_type'])
        existing.status = row['status']
        existing.favorite = bool(row.get('favorite'))
        existing.favorite_at = _trade_date('2026-03-01') if row.get('favorite') else None
        existing.add_reason = row.get('reason')
    db.flush()
    return len(spec.WATCHLIST)


def _seed_recon_sample(db: Session, family_id: int, ledgers: Dict[str, Ledger]) -> int:
    """一条孤儿买入流水 + 一次真实对账 run（演示「待处理差异」）。"""
    ledger = ledgers[spec.RECON_ORPHAN['account']]
    trade = _trade_date(spec.RECON_ORPHAN['date'])
    TransactionService.create(
        db,
        family_id=family_id,
        position_id=None,
        symbol=spec.RECON_ORPHAN['symbol'],
        txn_type='buy',
        asset_type=spec.RECON_ORPHAN['asset_type'],
        trade_date=_dt(trade),
        confirm_date=trade,
        quantity=spec.RECON_ORPHAN['quantity'] * 10000,
        price=Money.yuan_to_price_units(spec.RECON_ORPHAN['price']),
        fee=0,
        amount=Money.yuan_to_cents(spec.RECON_ORPHAN['quantity'] * spec.RECON_ORPHAN['price']),
        status='success',
        entry_status='orphan',
        position_name=store.resolve_name(db, spec.RECON_ORPHAN['symbol'], 'stock'),
        account_name=ledger.name,
        ledger_id=ledger.id,
        notes=spec.RECON_ORPHAN['notes'],
    )
    db.flush()
    _, created = run_reconciliation(db, family_id)
    return 1 if created else 0


def preflight(db: Session) -> List[str]:
    """写库之前的预检：缺行情/缺名录直接列出来，由调用方决定是否中止。"""
    problems: List[str] = []
    for item in spec.INSTRUMENTS:
        try:
            reason = store.check_market_data(db, item.symbol, item.asset_type)
        except LookupError as exc:
            reason = str(exc)
        if reason:
            problems.append(reason)
    return problems


def seed(db: Session, *, keep_existing: bool = False) -> Dict[str, object]:
    """播种演示账户。默认先清空同名家庭（幂等）。"""
    problems = preflight(db)
    if problems:
        raise SystemExit('[demo] 行情/名录预检未通过，未写入任何数据：\n  - ' + '\n  - '.join(problems))

    if not keep_existing:
        reset.reset(db)

    family, user = _create_identity(db)
    portfolios = _create_portfolios(db, family.id)
    ledgers = _create_ledgers(db, family.id, portfolios)

    rows = []
    for item in spec.INSTRUMENTS:
        rows.append(_seed_instrument(db, family_id=family.id, item=item, ledgers=ledgers, portfolios=portfolios))

    plans = _seed_recurring(db, family.id, ledgers)
    targets = _seed_targets(db, family.id)
    watch = _seed_watchlist(db, family.id)
    recon = _seed_recon_sample(db, family.id, ledgers)

    # 资产快照：只记「现在」这一条（历史序列由 pnl_daily_snapshots as-of 现算，禁止回填）
    write_asset_snapshot(db, family.id)

    db.commit()

    summary = {
        'family_id': family.id,
        'user_id': user.id,
        'username': user.username,
        'positions': len(rows),
        'transactions': db.query(Transaction).filter_by(family_id=family.id).count(),
        'ledgers': len(ledgers),
        'portfolios': len(portfolios),
        'recurring_plans': plans,
        'targets': targets,
        'watchlist': watch,
        'recon_runs': recon,
        'rows': rows,
    }
    logger.info('[demo] 播种完成：{}', summary)
    return summary
