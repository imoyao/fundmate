# -*- coding: utf-8 -*-
"""转托管成组生命周期测试（2026-12-23）。

钉住四件事：
- 删除转托管任一条腿 = 整组删除，并重算两端持仓（不能留半组）；
- 历史孤立腿（只有单腿）删除时标记 `orphan_leg`；
- 转托管腿禁止单腿编辑；
- 历史回填到已清仓目标：锚点放在本笔前一日，卖出流水也参与重算。
"""

from datetime import date, datetime

import pytest

from app.core.money import Money
from app.domains.positions.models import Position
from app.domains.transactions.models import Transaction
from app.services.ledger.ledger_write_service import LedgerWriteError, update_ledger_transaction
from app.services.position.venue_transfer_service import VenueTransferService
from app.services.transaction.transfer_group_service import (
    delete_position_transactions,
    delete_transaction_with_group,
    transfer_edit_block_message,
)

SYMBOL_OTC = '161715'
SYMBOL_EX = 'SZ161715'


def test_delete_transfer_leg_removes_whole_group_and_recomputes(db, make_position, make_transaction):
    pos = make_position(
        symbol=SYMBOL_OTC,
        name='转托管测试LOF',
        asset_type='fund',
        account_name='银河证券',
        quantity=390,
        avg_price=2.5,
        current_price=2.5,
    )
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='buy',
        quantity=390,
        price=2.5,
        confirm_date=date(2026, 1, 30),
        trade_date=date(2026, 1, 29),
        symbol=SYMBOL_OTC,
    )
    key = 'd' * 32
    VenueTransferService.submit_transfer(
        db,
        position_id=pos.id,
        to_venue='EXCHANGE',
        idempotency_key=key,
        family_id=1,
        trade_date=date(2026, 2, 2),
    )
    legs = db.query(Transaction).filter_by(link_group_id=key).order_by(Transaction.id).all()
    assert len(legs) == 2
    ex_pos = db.query(Position).filter_by(symbol=SYMBOL_EX).first()
    assert ex_pos is not None

    result = delete_transaction_with_group(db, legs[1])
    db.flush()

    assert result.deleted_count == 2
    assert result.is_transfer_group is True
    assert result.orphan_leg is False
    assert db.query(Transaction).filter_by(link_group_id=key).count() == 0
    db.refresh(pos)
    # 转出腿删掉后场外恢复 390 份；场内只剩空壳行（无流水无锚点）被重算删除
    assert pos.quantity == Money.shares_to_min_unit(390)
    assert pos.ownership_status == 'active'
    assert db.query(Position).filter_by(symbol=SYMBOL_EX).first() is None


def test_delete_orphan_transfer_leg_marks_residual(db, make_position, make_transaction):
    pos = make_position(
        symbol='162719',
        name='石油LOF',
        asset_type='fund',
        account_name='银河证券',
        quantity=68,
        avg_price=1.4,
        current_price=1.4,
    )
    txn = make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='buy',
        quantity=68,
        price=1.4,
        confirm_date=date(2026, 2, 2),
        trade_date=date(2026, 2, 2),
        symbol='162719',
        link_group_id='orphan-group',
        extra='{"transfer":{"role":"in","group_no":"T20260202AAAAAA"}}',
    )

    result = delete_transaction_with_group(db, txn)
    db.flush()

    assert result.deleted_count == 1
    assert result.is_transfer_group is True
    assert result.orphan_leg is True
    assert result.group_no == 'T20260202AAAAAA'
    assert db.get(Transaction, txn.id) is None


def test_transfer_leg_edit_is_blocked(db, make_position, make_transaction):
    pos = make_position(
        symbol=SYMBOL_OTC,
        name='转托管测试LOF',
        asset_type='fund',
        account_name='银河证券',
        quantity=390,
        avg_price=2.5,
        current_price=2.5,
    )
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='buy',
        quantity=390,
        price=2.5,
        confirm_date=date(2026, 1, 30),
        trade_date=date(2026, 1, 29),
        symbol=SYMBOL_OTC,
    )
    key = 'e' * 32
    VenueTransferService.submit_transfer(
        db,
        position_id=pos.id,
        to_venue='EXCHANGE',
        idempotency_key=key,
        family_id=1,
        trade_date=date(2026, 2, 2),
    )
    leg = db.query(Transaction).filter_by(import_hash=f'{key}#transfer-out').first()
    assert '转出' in transfer_edit_block_message(leg)
    with pytest.raises(LedgerWriteError) as exc:
        update_ledger_transaction(db, None, leg, {'quantity': 100})
    assert '不能单独修改' in exc.value.message


def test_idempotency_detects_transfer_in_only_residual(db, make_position, make_transaction):
    pos = make_position(
        symbol=SYMBOL_OTC,
        name='转托管测试LOF',
        asset_type='fund',
        account_name='银河证券',
        quantity=390,
        avg_price=2.5,
        current_price=2.5,
    )
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='buy',
        quantity=390,
        price=2.5,
        confirm_date=date(2026, 1, 30),
        trade_date=date(2026, 1, 29),
        symbol=SYMBOL_OTC,
    )
    key = 'f' * 32
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='buy',
        quantity=390,
        price=2.5,
        symbol=SYMBOL_OTC,
        import_hash=f'{key}#transfer-in',
        link_group_id=key,
    )
    from app.core.exceptions import SBException

    with pytest.raises(SBException) as exc:
        VenueTransferService.submit_transfer(
            db,
            position_id=pos.id,
            to_venue='EXCHANGE',
            idempotency_key=key,
            family_id=1,
            trade_date=date(2026, 2, 2),
        )
    assert exc.value.status_code == 409


def test_backfill_into_cleared_target_keeps_historical_flows(db, make_position, make_transaction):
    src = make_position(
        symbol=SYMBOL_OTC,
        name='转托管测试LOF',
        asset_type='fund',
        account_name='银河证券',
        quantity=390,
        avg_price=2.5,
        current_price=2.5,
    )
    make_transaction(
        position_id=src.id,
        ledger_id=src.ledger_id,
        txn_type='buy',
        quantity=390,
        price=2.5,
        confirm_date=date(2026, 1, 30),
        trade_date=date(2026, 1, 29),
        symbol=SYMBOL_OTC,
    )
    target = make_position(
        symbol=SYMBOL_EX,
        name='转托管测试LOF',
        asset_type='etf',
        account_name='银河证券',
        quantity=0,
        avg_price=2.5,
        current_price=2.5,
        ownership_status='cleared',
        cleared_at=datetime(2026, 2, 6),
        snapshot_quantity=0,
        snapshot_avg_price=0,
        snapshot_date=date(2026, 2, 6),
    )
    make_transaction(
        position_id=target.id,
        ledger_id=target.ledger_id,
        txn_type='sell',
        quantity=300,
        price=2.5,
        confirm_date=date(2026, 2, 6),
        trade_date=date(2026, 2, 6),
        symbol=SYMBOL_EX,
    )

    result = VenueTransferService.submit_transfer(
        db,
        position_id=src.id,
        to_venue='EXCHANGE',
        idempotency_key='g' * 32,
        family_id=1,
        trade_date=date(2026, 2, 3),
    )
    db.flush()

    assert result['backfill_cleared'] is True
    db.refresh(target)
    assert target.quantity == Money.shares_to_min_unit(90)
    assert target.ownership_status == 'active'


def test_delete_position_transactions_removes_whole_transfer_group(db, make_position, make_transaction):
    pos = make_position(
        symbol=SYMBOL_OTC,
        name='转托管测试LOF',
        asset_type='fund',
        account_name='银河证券',
        quantity=390,
        avg_price=2.5,
        current_price=2.5,
    )
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='buy',
        quantity=390,
        price=2.5,
        confirm_date=date(2026, 1, 30),
        trade_date=date(2026, 1, 29),
        symbol=SYMBOL_OTC,
    )
    key = 'h' * 32
    VenueTransferService.submit_transfer(
        db,
        position_id=pos.id,
        to_venue='EXCHANGE',
        idempotency_key=key,
        family_id=1,
        trade_date=date(2026, 2, 2),
    )
    ex_pos = db.query(Position).filter_by(symbol=SYMBOL_EX).first()
    assert ex_pos is not None

    deleted = delete_position_transactions(db, pos)
    db.flush()

    assert deleted == 3
    assert db.query(Transaction).filter_by(link_group_id=key).count() == 0
    assert db.query(Transaction).filter_by(position_id=pos.id).count() == 0
    assert db.query(Position).filter_by(id=ex_pos.id).first() is None
