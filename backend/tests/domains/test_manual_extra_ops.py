# -*- coding: utf-8 -*-
"""M29/P3：手动记账新增操作（配股缴款 / 新股中签 / 红利税补扣）落库执行与标注。"""

import pytest

from app.domains.ledgers.models import Ledger
from app.domains.transactions.models import Transaction


@pytest.fixture(autouse=True)
def _no_live_price(monkeypatch):
    monkeypatch.setattr(
        'app.services.price.price_range_service.resolve_security_price_range',
        lambda *args, **kwargs: None,
    )


def _ledger(db):
    ledger = Ledger(name='证券账户', ledger_type='stock', family_id=1)
    db.add(ledger)
    db.commit()
    return ledger


def _buy_payload(ledger_id, **overrides):
    base = {
        'op_type': 'buy',
        'symbol': 'SH600519',
        'name': '贵州茅台',
        'type': 'stock',
        'market': 'CN_A',
        'quantity': 100,
        'avg_price': 10,
        'trade_date': '2026-05-01',
        'ledger_id': ledger_id,
    }
    base.update(overrides)
    return base


def test_stock_rights_manual_books_buy_with_operation_code(client, db):
    ledger = _ledger(db)
    resp = client.post('/api/positions/', json=_buy_payload(ledger.id, op_type='stock_rights'))
    assert resp.status_code == 200, resp.get_json()
    txn = db.query(Transaction).filter_by(operation_code='stock_rights').one()
    assert txn.txn_type == 'buy'
    assert txn.quantity > 0


def test_stock_ipo_allot_manual_books_buy_with_operation_code(client, db):
    ledger = _ledger(db)
    resp = client.post('/api/positions/', json=_buy_payload(ledger.id, op_type='stock_ipo_allot'))
    assert resp.status_code == 200, resp.get_json()
    assert db.query(Transaction).filter_by(operation_code='stock_ipo_allot').one().txn_type == 'buy'


def test_stock_rights_preview_is_valid_and_read_only(client, db):
    ledger = _ledger(db)
    resp = client.post('/api/positions/preview/', json=_buy_payload(ledger.id, op_type='stock_rights'))
    assert resp.status_code == 200, resp.get_json()
    assert resp.get_json()['data']['valid'] is True
    assert db.query(Transaction).count() == 0


def test_dividend_tax_manual_books_negative_tax_transaction(client, db):
    ledger = _ledger(db)
    created = client.post('/api/positions/', json=_buy_payload(ledger.id))
    assert created.status_code == 200, created.get_json()
    position_id = created.get_json()['data']['id']

    resp = client.post(
        '/api/positions/',
        json={
            'op_type': 'dividend_tax',
            'position_id': position_id,
            'symbol': 'SH600519',
            'name': '贵州茅台',
            'type': 'stock',
            'market': 'CN_A',
            'amount': 25,
            'trade_date': '2026-05-10',
            'ledger_id': ledger.id,
        },
    )
    assert resp.status_code == 200, resp.get_json()
    tax = db.query(Transaction).filter_by(operation_code='dividend_tax').one()
    assert tax.txn_type == 'dividend_tax'
    assert tax.amount == -2500
