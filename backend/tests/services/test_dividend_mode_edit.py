# -*- coding: utf-8 -*-
"""编辑交易：分红方式（现金 ↔ 红利再投资）与份额重算。

判据（与 `services/dividend/dividend_pair.py` 的 docstring 同源）：

- 现金分红 = `dividend` 行无所属组，或同组无 `buy`；
- 红利再投资 = 同组存在 `buy`（分红行 + 申购行两笔）；
- 改方式只建 / 删配对 `buy`，不动 `txn_type`；改完按流水重算持仓份额。

本文件锁住四件事：
1. 现金 → 再投：新增一笔 `buy`、分红行归零、份额与成本按流水增加；
2. 再投 → 现金：删除配对 `buy`、组清空、份额回落；
3. 再投条款修改：配对行同步、份额重算；
4. 错误边界：非分红 / 非 `dividend` / 无持仓 / 组内有其它流水都拒绝。
"""

import json
from datetime import date, datetime

import pytest

from app.core.money import Money
from app.domains.ledgers.models import Ledger
from app.domains.reconciliation.models import AdjustmentLog
from app.domains.transactions.models import Transaction
from app.services.ledger.ledger_write_service import LedgerWriteError, update_ledger_transaction
from app.services.transaction.transaction_service import transaction_edit_payload


def _ledger(db) -> Ledger:
    return db.query(Ledger).filter(Ledger.family_id == 1).first()


def _buy(db, position, *, quantity=4376.37, price=2.285, amount=10000.01, confirm=date(2023, 5, 29)):
    txn = Transaction(
        family_id=1,
        ledger_id=position.ledger_id,
        position_id=position.id,
        symbol=position.symbol,
        txn_type='buy',
        trade_date=datetime.combine(confirm, datetime.min.time()),
        confirm_date=confirm,
        quantity=Money.shares_to_min_unit(quantity),
        price=Money.yuan_to_price_units(price),
        amount=Money.yuan_to_cents(amount),
        status='success',
        asset_type='fund',
        position_name=position.name,
        account_name=position.account_name,
        notes='初始买入',
    )
    db.add(txn)
    db.flush()
    return txn


def _dividend(db, position, *, amount=1188.38, confirm=date(2023, 12, 20), **overrides):
    txn = Transaction(
        family_id=1,
        ledger_id=position.ledger_id,
        position_id=position.id,
        symbol=position.symbol,
        txn_type='dividend',
        trade_date=datetime.combine(confirm, datetime.min.time()),
        confirm_date=confirm,
        quantity=0,
        price=0,
        amount=Money.yuan_to_cents(amount),
        realized_pnl=0,
        status='success',
        asset_type='fund',
        position_name=position.name,
        account_name=position.account_name,
        notes='现金分红',
        source='manual',
    )
    for key, value in overrides.items():
        setattr(txn, key, value)
    db.add(txn)
    db.flush()
    return txn


def _pair_rows(db, dividend):
    return (
        db.query(Transaction).filter(Transaction.link_group_id == dividend.link_group_id).order_by(Transaction.id).all()
    )


def _audit_logs(db):
    return db.query(AdjustmentLog).filter(AdjustmentLog.action == 'transaction_edit').all()


def test_cash_to_reinvest_creates_pair_and_recomputes_shares(db, make_position):
    position = make_position(
        symbol='013142',
        name='华商乐享互联灵活配置混合C',
        asset_type='fund',
        account_name='支付宝',
        quantity=4376.37,
        avg_price=2.285,
        current_price=2.69,
    )
    _buy(db, position)
    dividend = _dividend(db, position)

    update_ledger_transaction(
        db,
        _ledger(db),
        dividend,
        {
            'amount': 1188.38,
            'dividend_mode': 'reinvest',
            'reinvest_nav': 1.679,
            'reinvest_shares': 707.79,
        },
    )
    db.flush()

    rows = _pair_rows(db, dividend)
    assert len(rows) == 2
    buy = next(row for row in rows if row.txn_type == 'buy')
    assert buy.link_group_id == dividend.link_group_id
    assert Money.min_unit_to_shares(buy.quantity) == 707.79
    assert round(Money.price_units_to_yuan(buy.price), 4) == 1.679
    assert Money.cents_to_yuan(buy.amount) == Money.cents_to_yuan(dividend.amount)

    # 分红行归零，已实现盈亏按分红金额补齐
    assert dividend.quantity == 0
    assert dividend.price == 0
    assert dividend.realized_pnl == Money.yuan_to_cents(1188.38)

    # 份额 / 成本按流水重算：4376.37 + 707.79
    db.refresh(position)
    assert Money.min_unit_to_shares(position.quantity) == 5084.16
    assert position.avg_price > 0

    payload = transaction_edit_payload(dividend, db)
    assert payload['dividend_mode'] == 'reinvest'
    assert round(payload['reinvest_nav'], 4) == 1.679
    assert payload['reinvest_shares'] == 707.79

    # 持仓抽屉的列表行同样要带分红方式（编辑弹窗从行上回显）
    from app.services.position.position_txn_read import serialize_position_transactions

    rows = serialize_position_transactions(db, position)
    dividend_row = next(row for row in rows if row['id'] == dividend.id)
    assert dividend_row['dividend_mode'] == 'reinvest'
    assert dividend_row['reinvest_shares'] == 707.79

    # 分红行字段变化 + 配对行增删各留一条痕
    logs = _audit_logs(db)
    assert any(json.loads(log.after_json).get('dividend_pair', {}).get('mode') == 'reinvest' for log in logs)


def test_reinvest_back_to_cash_deletes_pair_and_shares_drop(db, make_position):
    position = make_position(
        symbol='013142',
        name='华商乐享互联灵活配置混合C',
        asset_type='fund',
        account_name='支付宝',
        quantity=5084.16,
        avg_price=2.2,
        current_price=2.69,
    )
    _buy(db, position)
    dividend = _dividend(db, position, link_group_id='g-cash-1')
    pair_buy = _buy(db, position, quantity=707.79, price=1.679, amount=1188.38, confirm=date(2023, 12, 20))
    pair_buy.link_group_id = 'g-cash-1'
    db.flush()

    update_ledger_transaction(db, _ledger(db), dividend, {'dividend_mode': 'cash'})
    db.flush()

    assert db.get(Transaction, pair_buy.id) is None
    assert dividend.link_group_id is None
    assert dividend.quantity == 0
    assert dividend.price == 0
    db.refresh(position)
    assert Money.min_unit_to_shares(position.quantity) == 4376.37

    payload = transaction_edit_payload(dividend, db)
    assert payload['dividend_mode'] == 'cash'
    assert payload['reinvest_nav'] is None


def test_reinvest_terms_update_syncs_pair(db, make_position):
    position = make_position(
        symbol='013142',
        name='华商乐享互联灵活配置混合C',
        asset_type='fund',
        account_name='支付宝',
        quantity=5084.16,
        avg_price=2.2,
        current_price=2.69,
    )
    _buy(db, position)
    dividend = _dividend(db, position, link_group_id='g-sync-1')
    pair_buy = _buy(db, position, quantity=707.79, price=1.679, amount=1188.38, confirm=date(2023, 12, 20))
    pair_buy.link_group_id = 'g-sync-1'
    db.flush()

    update_ledger_transaction(
        db,
        _ledger(db),
        dividend,
        {'dividend_mode': 'reinvest', 'reinvest_nav': 2.0, 'reinvest_shares': 600},
    )
    db.flush()

    assert db.query(Transaction).filter(Transaction.link_group_id == 'g-sync-1').count() == 2
    assert Money.min_unit_to_shares(pair_buy.quantity) == 600
    assert round(Money.price_units_to_yuan(pair_buy.price), 4) == 2.0
    assert Money.cents_to_yuan(pair_buy.amount) == 1200.0
    db.refresh(position)
    assert Money.min_unit_to_shares(position.quantity) == 4976.37


def test_non_dividend_rejects_dividend_mode(db, make_position):
    position = make_position(
        symbol='013142',
        name='测试基金',
        asset_type='fund',
        account_name='支付宝',
        quantity=100,
        avg_price=1.0,
        current_price=1.0,
    )
    buy = _buy(db, position, quantity=100, price=1.0, amount=100)

    with pytest.raises(LedgerWriteError) as exc:
        update_ledger_transaction(db, _ledger(db), buy, {'dividend_mode': 'reinvest'})
    assert '只有分红流水' in exc.value.message


def test_dividend_cash_rejects_mode_switch(db, make_position):
    position = make_position(
        symbol='013142',
        name='测试基金',
        asset_type='fund',
        account_name='支付宝',
        quantity=100,
        avg_price=1.0,
        current_price=1.0,
    )
    dividend = _dividend(db, position, txn_type='dividend_cash')

    with pytest.raises(LedgerWriteError) as exc:
        update_ledger_transaction(db, _ledger(db), dividend, {'dividend_mode': 'reinvest'})
    assert '只有分红流水' in exc.value.message


def test_reinvest_requires_position(db, make_position):
    position = make_position(
        symbol='013142',
        name='测试基金',
        asset_type='fund',
        account_name='支付宝',
        quantity=100,
        avg_price=1.0,
        current_price=1.0,
    )
    dividend = _dividend(db, position)
    dividend.position_id = None
    db.flush()

    with pytest.raises(LedgerWriteError) as exc:
        update_ledger_transaction(
            db,
            _ledger(db),
            dividend,
            {'dividend_mode': 'reinvest', 'reinvest_nav': 1.6, 'reinvest_shares': 10},
        )
    assert '未关联持仓' in exc.value.message


def test_reinvest_rejects_group_with_other_rows(db, make_position):
    position = make_position(
        symbol='013142',
        name='测试基金',
        asset_type='fund',
        account_name='支付宝',
        quantity=100,
        avg_price=1.0,
        current_price=1.0,
    )
    dividend = _dividend(db, position, link_group_id='g-mixed-1')
    sell = _buy(db, position, quantity=1, price=1.0, amount=1)
    sell.txn_type = 'sell'
    sell.link_group_id = 'g-mixed-1'
    db.flush()

    with pytest.raises(LedgerWriteError) as exc:
        update_ledger_transaction(
            db,
            _ledger(db),
            dividend,
            {'dividend_mode': 'reinvest', 'reinvest_nav': 1.6, 'reinvest_shares': 10},
        )
    assert '与其他流水成组' in exc.value.message


def test_reinvest_rejects_missing_terms(db, make_position):
    position = make_position(
        symbol='013142',
        name='测试基金',
        asset_type='fund',
        account_name='支付宝',
        quantity=100,
        avg_price=1.0,
        current_price=1.0,
    )
    dividend = _dividend(db, position)

    with pytest.raises(LedgerWriteError) as exc:
        update_ledger_transaction(db, _ledger(db), dividend, {'dividend_mode': 'reinvest'})
    assert '再投净值' in exc.value.message


def test_anchor_before_dividend_keeps_shares(db, make_position):
    """分红日早于持仓快照日：快照已包含该期份额，重算不应再加一次。"""
    position = make_position(
        symbol='013142',
        name='测试基金',
        asset_type='fund',
        account_name='支付宝',
        quantity=1000,
        avg_price=1.0,
        current_price=1.0,
        snapshot_quantity=Money.shares_to_min_unit(1000),
        snapshot_avg_price=Money.yuan_to_price_units(1.0),
        snapshot_date=date(2024, 1, 1),
        anchor_kind='manual',
    )
    dividend = _dividend(db, position, confirm=date(2023, 12, 20))

    update_ledger_transaction(
        db,
        _ledger(db),
        dividend,
        {'dividend_mode': 'reinvest', 'reinvest_nav': 1.679, 'reinvest_shares': 100},
    )
    db.flush()
    db.refresh(position)

    # 快照日之前的分红再投不进派生：份额保持快照值
    assert Money.min_unit_to_shares(position.quantity) == 1000
