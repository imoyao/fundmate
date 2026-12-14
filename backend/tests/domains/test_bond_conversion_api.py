# -*- coding: utf-8 -*-
"""转股候选端点（#3644）的契约回归：列表 / 确认 / 忽略 / 撤销。

与 `tests/services/test_bond_conversion_candidates.py` 的分工：那边钉判据与读写副作用，
这边只钉**路由契约**——路径能命中、信封统一（`error_code`）、不适用时 400 而不是 500。
"""

from datetime import datetime

from app.core.money import Money
from app.domains.ledgers.models import Ledger
from app.domains.positions.models import Position
from app.domains.reconciliation.models import AdjustmentLog
from app.domains.transactions.models import Transaction

_FAMILY = 1
_DAY = datetime(2026, 1, 26, 9, 0, 0)


def _position(db, ledger_id, symbol, *, name, asset_type, avg_yuan):
    pos = Position(
        family_id=_FAMILY,
        ledger_id=ledger_id,
        symbol=symbol,
        name=name,
        asset_type=asset_type,
        quantity=0,
        avg_price=Money.yuan_to_price_units(avg_yuan),
        current_price=Money.yuan_to_price_units(avg_yuan),
    )
    db.add(pos)
    db.flush()
    return pos


def _txn(db, ledger_id, position_id, *, txn_type, symbol, price_yuan, amount_cents, shares):
    t = Transaction(
        family_id=_FAMILY,
        position_id=position_id,
        ledger_id=ledger_id,
        symbol=symbol,
        asset_type='bond' if txn_type == 'withdraw' else 'stock',
        txn_type=txn_type,
        quantity=Money.shares_to_min_unit(shares),
        price=Money.yuan_to_price_units(price_yuan),
        amount=amount_cents,
        realized_pnl=0,
        status='success',
        trade_date=_DAY,
        confirm_date=_DAY,
        created_at=_DAY,
    )
    db.add(t)
    db.flush()
    return t


def _pair(db, *, bond_amount_cents, stock_amount_cents, bond_shares, stock_shares, bond_price, stock_price):
    lg = Ledger(name='转股账本', ledger_type='bank', family_id=_FAMILY)
    db.add(lg)
    db.flush()
    bond_pos = _position(db, lg.id, 'SH113672', name='福蓉转债', asset_type='bond', avg_yuan=145.8772)
    stock_pos = _position(db, lg.id, 'SH603327', name='福蓉科技', asset_type='stock', avg_yuan=8.17)
    bond = _txn(
        db,
        lg.id,
        bond_pos.id,
        txn_type='withdraw',
        symbol='SH113672',
        price_yuan=bond_price,
        amount_cents=bond_amount_cents,
        shares=bond_shares,
    )
    stock = _txn(
        db,
        lg.id,
        stock_pos.id,
        txn_type='deposit',
        symbol='SH603327',
        price_yuan=stock_price,
        amount_cents=stock_amount_cents,
        shares=stock_shares,
    )
    db.commit()
    return bond, stock


def _furong(db):
    """真库实测形态（面值守恒通过）。"""
    return _pair(
        db,
        bond_amount_cents=1775202,
        stock_amount_cents=1299847,
        bond_shares=130,
        stock_shares=1591,
        bond_price=136.554,
        stock_price=8.17,
    )


def _jingneng(db):
    """双向套利（面值差 27%，判据排除）。"""
    lg = Ledger(name='套利账本', ledger_type='bank', family_id=_FAMILY)
    db.add(lg)
    db.flush()
    bond_pos = _position(db, lg.id, 'SH118034', name='晶能转债', asset_type='bond', avg_yuan=123.95)
    stock_pos = _position(db, lg.id, 'SH688223', name='晶科能源', asset_type='stock', avg_yuan=6.35)
    bond = _txn(
        db,
        lg.id,
        bond_pos.id,
        txn_type='withdraw',
        symbol='SH118034',
        price_yuan=125.0,
        amount_cents=625000,
        shares=50,
    )
    stock = _txn(
        db,
        lg.id,
        stock_pos.id,
        txn_type='deposit',
        symbol='SH688223',
        price_yuan=6.35,
        amount_cents=635000,
        shares=1000,
    )
    db.commit()
    return bond, stock


def test_candidate_endpoints_flow(client, db):
    """端点闭环：列表 → 忽略 → 列表空 → 已忽略清单 → 撤销 → 列表恢复。"""
    bond, stock = _furong(db)

    body = client.get('/api/reconciliation/bond-conversions/').get_json()
    assert body['message'] == 'ok'
    assert [c['pair_key'] for c in body['data']['candidates']] == [f'{bond.id}:{stock.id}']
    assert body['data']['ignored_count'] == 0
    cand = body['data']['candidates'][0]
    assert cand['bond_name'] == '福蓉转债' and cand['stock_name'] == '福蓉科技'
    assert cand['bond_book_cost_cents'] == 1896404

    resp = client.post(
        f'/api/reconciliation/bond-conversions/{bond.id}/{stock.id}/ignore/', json={'reason': '不是转股'}
    )
    assert resp.status_code == 200
    assert resp.get_json()['data']['created'] is True

    body = client.get('/api/reconciliation/bond-conversions/').get_json()
    assert body['data']['candidates'] == []
    assert body['data']['ignored_count'] == 1

    ignored = client.get('/api/reconciliation/bond-conversions/ignored/').get_json()['data']
    assert len(ignored) == 1
    assert ignored[0]['bond_symbol'] == 'SH113672'
    assert ignored[0]['reason'] == '不是转股'

    resp = client.delete(f'/api/reconciliation/bond-conversions/ignored/{ignored[0]["id"]}/')
    assert resp.status_code == 200
    assert resp.get_json()['data']['deleted'] is True

    body = client.get('/api/reconciliation/bond-conversions/').get_json()
    assert len(body['data']['candidates']) == 1


def test_apply_endpoint_writes_once(client, db):
    bond, stock = _furong(db)

    resp = client.post(
        '/api/reconciliation/bond-conversions/apply/',
        json={'bond_transaction_id': bond.id, 'stock_transaction_id': stock.id},
    )
    assert resp.status_code == 200
    data = resp.get_json()['data']
    assert data['bond_book_cost_cents'] == 1896404
    assert data['fractional_cash_cents'] == 153
    assert db.query(AdjustmentLog).count() == 1
    assert client.get('/api/reconciliation/bond-conversions/').get_json()['data']['candidates'] == []

    # 重复确认：成组后判据拒绝（400，不是 500）
    resp = client.post(
        '/api/reconciliation/bond-conversions/apply/',
        json={'bond_transaction_id': bond.id, 'stock_transaction_id': stock.id},
    )
    assert resp.status_code == 400
    assert '成组标记' in resp.get_json()['message']


def test_apply_rejects_non_conversion_pair(client, db):
    bond, stock = _jingneng(db)
    resp = client.post(
        '/api/reconciliation/bond-conversions/apply/',
        json={'bond_transaction_id': bond.id, 'stock_transaction_id': stock.id},
    )
    assert resp.status_code == 400
    assert '面值守恒不过' in resp.get_json()['message']
    assert db.query(AdjustmentLog).count() == 0


def test_endpoints_reject_bad_payload(client, db):
    """非对象请求体 / 缺字段 / 非整数 id 一律 400 且带 error_code（#1610 契约）。"""
    for payload in (['x'], {'bond_transaction_id': 'a', 'stock_transaction_id': 1}, {}):
        resp = client.post('/api/reconciliation/bond-conversions/apply/', json=payload)
        assert resp.status_code == 400, payload
        assert 'error_code' in resp.get_json()

    resp = client.post('/api/reconciliation/bond-conversions/1/2/ignore/', json=['x'])
    assert resp.status_code == 400
    assert 'error_code' in resp.get_json()


def test_undo_missing_ignore_is_idempotent(client, db):
    resp = client.delete('/api/reconciliation/bond-conversions/ignored/99999/')
    assert resp.status_code == 200
    assert resp.get_json()['data']['deleted'] is False
