# -*- coding: utf-8 -*-
"""账外类现金流水逐笔管理（#4261）的接口契约测试。"""

from datetime import date

from app.domains.ledgers.models import Ledger
from app.domains.transactions.models import Transaction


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


class TestCashLikeFlowsApi:
    def test_list_create_update_delete_roundtrip(self, client, db):
        ledger = _ledger(db)
        _orphan(db, ledger)
        db.commit()

        resp = client.get(f'/api/summary/cash-like/flows/?ledger_id={ledger.id}')
        assert resp.status_code == 200
        data = resp.get_json()['data']
        assert data['total'] == 1
        item = data['items'][0]
        assert item['position_name'] == 'GC001'
        assert item['amount'] == 100.0

        created = client.post(
            '/api/summary/cash-like/flows/',
            json={
                'ledger_id': ledger.id,
                'asset_type': 'money_fund',
                'kind': 'buy',
                'position_name': '余额宝',
                'symbol': '000198',
                'amount': 55.5,
                'confirm_date': '2026-11-13',
            },
        )
        assert created.status_code == 200
        new_id = created.get_json()['data']['ids'][0]
        db.commit()

        patched = client.patch(f'/api/summary/cash-like/flows/{new_id}/', json={'amount': 66.6, 'notes': '修正'})
        assert patched.status_code == 200
        assert patched.get_json()['data']['amount'] == 66.6
        assert patched.get_json()['data']['notes'] == '修正'

        deleted = client.delete(f'/api/summary/cash-like/flows/{new_id}/')
        assert deleted.status_code == 200
        db.commit()
        assert client.get(f'/api/summary/cash-like/flows/?ledger_id={ledger.id}').get_json()['data']['total'] == 1

    def test_bad_payload_returns_400_envelope(self, client, db):
        ledger = _ledger(db)
        db.commit()
        resp = client.post(
            '/api/summary/cash-like/flows/',
            json={'ledger_id': ledger.id, 'asset_type': 'money_fund', 'amount': 10, 'confirm_date': 'bad'},
        )
        assert resp.status_code == 400
        body = resp.get_json()
        assert body['message']
        assert 'error_code' in body

    def test_covered_flow_patch_returns_400(self, client, db):
        ledger = _ledger(db)
        txn = _orphan(db, ledger, covered_position_id=7)
        db.commit()
        resp = client.patch(f'/api/summary/cash-like/flows/{txn.id}/', json={'amount': 12})
        assert resp.status_code == 400
