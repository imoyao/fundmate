# -*- coding: utf-8 -*-
"""账外类现金流水逐笔管理（#4261）的服务层判据。"""

from datetime import date, datetime

import pytest

from app.domains.ledgers.models import Ledger
from app.domains.transactions.models import Transaction
from app.services.cash import cash_like_flows as svc
from app.services.summary_service import orphan_cash_like_breakdown_all


def _ledger(db, name='券商账户') -> Ledger:
    ledger = Ledger(name=name, ledger_type='stock', family_id=1)
    db.add(ledger)
    db.flush()
    return ledger


def _orphan(db, ledger, **kwargs) -> Transaction:
    data = {
        'family_id': 1,
        'ledger_id': ledger.id,
        'txn_type': 'buy',
        'asset_type': 'reverse_repo',
        'symbol': 'SH204001',
        'position_name': 'GC001',
        'amount': 10000,
        'confirm_date': date(2026, 11, 12),
        'status': 'success',
        'entry_status': 'orphan',
    }
    data.update(kwargs)
    txn = Transaction(**data)
    db.add(txn)
    db.flush()
    return txn


class TestListFlows:
    def test_only_cash_like_orphan_and_filters(self, db):
        ledger = _ledger(db)
        other = _ledger(db, '另一账户')
        keep = _orphan(db, ledger)
        _orphan(db, other, position_name='余额宝', symbol='000198', asset_type='money_fund')
        _orphan(db, ledger, asset_type='stock')  # 非类现金类型不纳入
        db.flush()

        result = svc.list_flows(db, 1, ledger_id=ledger.id)
        assert result['total'] == 1
        assert result['items'][0]['id'] == keep.id
        assert result['items'][0]['bucket'] == 'net'
        assert result['items'][0]['amount'] == 100.0

        searched = svc.list_flows(db, 1, q='余额')
        assert searched['total'] == 1
        assert searched['items'][0]['position_name'] == '余额宝'

    def test_covered_excluded_by_default(self, db):
        ledger = _ledger(db)
        covered = _orphan(db, ledger, covered_position_id=99)
        _orphan(db, ledger)

        assert svc.list_flows(db, 1)['total'] == 1
        with_covered = svc.list_flows(db, 1, include_covered=True)
        assert with_covered['total'] == 2
        assert any(it['id'] == covered.id and it['covered'] for it in with_covered['items'])

    def test_invalid_asset_type_rejected(self, db):
        with pytest.raises(ValueError):
            svc.list_flows(db, 1, asset_type='stock')


class TestCreateFlow:
    def test_create_orphan_and_summary_reflects(self, db):
        ledger = _ledger(db)
        result = svc.create_flow(
            db,
            1,
            {
                'ledger_id': ledger.id,
                'asset_type': 'money_fund',
                'kind': 'buy',
                'position_name': '余额宝',
                'symbol': '000198',
                'amount': 123.45,
                'confirm_date': '2026-11-12',
            },
        )
        db.flush()
        assert result['created'] == 1
        txn = db.get(Transaction, result['ids'][0])
        assert txn.position_id is None
        assert txn.entry_status == 'orphan'
        assert txn.amount == 12345
        assert txn.trade_date is None  # D99：未显式填交易日就不派生
        assert txn.source == 'manual'

        items, net_cents, _ = orphan_cash_like_breakdown_all(db, 1)
        assert net_cents == 12345
        assert items[0]['name'] == '余额宝'

    def test_client_token_is_idempotent(self, db):
        ledger = _ledger(db)
        payload = {
            'ledger_id': ledger.id,
            'asset_type': 'reverse_repo',
            'kind': 'buy',
            'position_name': 'GC001',
            'amount': 100,
            'confirm_date': '2026-11-12',
            'client_token': 'fixed-token',
        }
        first = svc.create_flow(db, 1, payload)
        second = svc.create_flow(db, 1, payload)
        assert first['created'] == 1
        assert second['reused'] == 1
        assert second['ids'] == first['ids']
        assert db.query(Transaction).filter(Transaction.import_hash.like('cash_like|manual|fixed-token%')).count() == 1

    @pytest.mark.parametrize(
        'payload',
        [
            {'ledger_id': 99999, 'asset_type': 'money_fund', 'amount': 10, 'confirm_date': '2026-11-12'},
            {'ledger_id': 1, 'asset_type': 'stock', 'amount': 10, 'confirm_date': '2026-11-12'},
            {'ledger_id': 1, 'asset_type': 'money_fund', 'amount': 0, 'confirm_date': '2026-11-12'},
            {'ledger_id': 1, 'asset_type': 'money_fund', 'amount': 10, 'confirm_date': 'bad-date'},
            {
                'ledger_id': 1,
                'asset_type': 'money_fund',
                'amount': 10,
                'confirm_date': '2026-11-12',
                'kind': 'repayment',
            },
        ],
    )
    def test_invalid_payload_rejected(self, db, payload):
        _ledger(db)
        with pytest.raises(ValueError):
            svc.create_flow(db, 1, payload)


class TestUpdateAndDelete:
    def test_update_fields(self, db):
        ledger = _ledger(db)
        txn = _orphan(db, ledger)
        out = svc.update_flow(
            db,
            1,
            txn.id,
            {
                'amount': 88.8,
                'confirm_date': '2026-12-01',
                'trade_date': '2026-11-30',
                'position_name': 'GC002',
                'symbol': 'SH204002',
                'txn_type': 'sell',
                'notes': '更正',
            },
        )
        assert out['amount'] == 88.8
        assert out['confirm_date'] == '2026-12-01'
        assert out['trade_date'] == '2026-11-30'
        assert out['position_name'] == 'GC002'
        assert out['symbol'] == 'SH204002'
        assert out['txn_type'] == 'sell'
        assert out['notes'] == '更正'

    def test_trade_date_blank_keeps_original(self, db):
        ledger = _ledger(db)
        original = datetime(2026, 11, 1)
        txn = _orphan(db, ledger, trade_date=original)
        out = svc.update_flow(db, 1, txn.id, {'amount': 100, 'trade_date': ''})
        assert out['trade_date'] == '2026-11-01'
        assert txn.trade_date == original

    def test_forbidden_field_rejected(self, db):
        ledger = _ledger(db)
        txn = _orphan(db, ledger)
        with pytest.raises(ValueError):
            svc.update_flow(db, 1, txn.id, {'covered_position_id': 1})

    def test_covered_flow_not_editable_or_deletable(self, db):
        ledger = _ledger(db)
        txn = _orphan(db, ledger, covered_position_id=5)
        with pytest.raises(ValueError):
            svc.update_flow(db, 1, txn.id, {'amount': 1})
        with pytest.raises(ValueError):
            svc.delete_flow(db, 1, txn.id)

    def test_delete_flow(self, db):
        ledger = _ledger(db)
        txn = _orphan(db, ledger)
        txn_id = txn.id
        svc.delete_flow(db, 1, txn_id)
        assert db.get(Transaction, txn_id) is None

    def test_empty_update_rejected(self, db):
        ledger = _ledger(db)
        txn = _orphan(db, ledger)
        with pytest.raises(ValueError):
            svc.update_flow(db, 1, txn.id, {})
