# -*- coding: utf-8 -*-
"""银行理财结清 / 市值更新回归网（#3407）。"""

import pytest

from app.core.money import Money
from app.domains.ledgers.models import Ledger
from app.domains.positions.models import Position
from app.domains.transactions.models import Transaction


def _buy_bank_wealth(
    client,
    db,
    *,
    symbol='Z7001234ABCD',
    amount=100000,
    trade_date='2026-01-02',
    ledger_id=None,
):
    payload = {
        'op_type': 'buy',
        'symbol': symbol,
        'name': '招银理财某产品',
        'type': 'bank_wealth',
        'market': '',
        'amount': amount,
        'valuation_mode': 'balance',
        'trade_date': trade_date,
        'ledger_id': ledger_id,
    }
    resp = client.post('/api/positions/', json=payload)
    assert resp.status_code == 200, resp.get_json()
    return db.query(Position).filter_by(symbol=symbol).one()


def _settle(client, pos_id, **body):
    payload = {'settle_date': '2026-06-01'}
    payload.update(body)
    return client.post(f'/api/positions/{pos_id}/settle/', json=payload)


class TestBankWealthSettle:
    def test_positive_gain_writes_two_flows_and_clears_position(self, client, db):
        pos = _buy_bank_wealth(client, db)
        resp = _settle(client, pos.id, principal=100000, gain=3000)
        assert resp.status_code == 200, resp.get_json()
        data = resp.get_json()['data']
        assert data['settled_amount'] == pytest.approx(100000)
        assert data['gain_amount'] == pytest.approx(3000)
        assert len(data['transaction_ids']) == 2

        db.expire_all()
        pos = db.query(Position).filter_by(id=pos.id).one()
        assert pos.market_value_override == 0
        assert pos.ownership_status == 'cleared'
        assert pos.quantity == 0

        txns = db.query(Transaction).filter_by(position_id=pos.id).order_by(Transaction.id).all()
        assert [t.txn_type for t in txns] == ['buy', 'sell', 'dividend']
        sell = txns[1]
        gain = txns[2]
        assert sell.amount == Money.yuan_to_cents(100000)
        assert gain.amount == Money.yuan_to_cents(3000)
        assert gain.is_income is True

        # 结清后不再出现在持仓列表（总资产口径自然退出）
        listed = client.get('/api/positions/').get_json()['data']
        assert all(p['id'] != pos.id for p in listed)

    def test_negative_gain_is_recorded_with_negative_sign(self, client, db):
        pos = _buy_bank_wealth(client, db)
        resp = _settle(client, pos.id, principal=100000, gain=-2000)
        assert resp.status_code == 200, resp.get_json()
        assert resp.get_json()['data']['gain_amount'] == pytest.approx(-2000)

        txns = db.query(Transaction).filter_by(position_id=pos.id).order_by(Transaction.id).all()
        gain = [t for t in txns if t.txn_type == 'dividend'][0]
        assert gain.amount == -Money.yuan_to_cents(2000)
        assert gain.is_income is True

    def test_duplicate_settle_is_rejected(self, client, db):
        pos = _buy_bank_wealth(client, db)
        assert _settle(client, pos.id, principal=100000, gain=3000).status_code == 200
        count_before = db.query(Transaction).filter_by(position_id=pos.id).count()

        again = _settle(client, pos.id, principal=100000, gain=3000)
        assert again.status_code == 400
        assert '已结清' in again.get_json()['message']
        assert db.query(Transaction).filter_by(position_id=pos.id).count() == count_before

    def test_principal_defaults_to_current_market_value(self, client, db):
        pos = _buy_bank_wealth(client, db, amount=100000)
        resp = _settle(client, pos.id, gain=1000)
        assert resp.status_code == 200, resp.get_json()
        assert resp.get_json()['data']['settled_amount'] == pytest.approx(100000)

    def test_zero_gain_writes_only_principal_flow(self, client, db):
        pos = _buy_bank_wealth(client, db)
        resp = _settle(client, pos.id, principal=100000, gain=0)
        assert resp.status_code == 200, resp.get_json()
        assert len(resp.get_json()['data']['transaction_ids']) == 1
        txns = db.query(Transaction).filter_by(position_id=pos.id).all()
        assert [t.txn_type for t in txns] == ['buy', 'sell']

    def test_settle_date_before_buy_is_rejected(self, client, db):
        pos = _buy_bank_wealth(client, db, trade_date='2026-03-10')
        resp = _settle(client, pos.id, settle_date='2026-01-01', principal=100000)
        assert resp.status_code == 400
        assert '不能早于' in resp.get_json()['message']

    def test_non_positive_principal_is_rejected(self, client, db):
        pos = _buy_bank_wealth(client, db)
        for bad in (0, -1):
            resp = _settle(client, pos.id, principal=bad)
            assert resp.status_code == 400
        assert db.query(Position).filter_by(id=pos.id).one().ownership_status == 'active'

    def test_non_bank_wealth_position_is_rejected(self, client, db):
        resp = client.post(
            '/api/positions/',
            json={
                'op_type': 'buy',
                'symbol': 'SH600519',
                'name': '贵州茅台',
                'type': 'stock',
                'market': 'CN_A',
                'quantity': 100,
                'avg_price': 1500,
                'trade_date': '2026-01-02',
            },
        )
        assert resp.status_code == 200, resp.get_json()
        pos = db.query(Position).filter_by(symbol='SH600519').one()
        r = _settle(client, pos.id, principal=100000)
        assert r.status_code == 400
        assert '银行理财' in r.get_json()['message']

    def test_settled_position_xirr_reflects_real_gain(self, client, db):
        """验收：结清后该持仓 XIRR 反映真实收益，不显示为 None / no_solution。"""
        pos = _buy_bank_wealth(client, db, amount=100000, trade_date='2026-01-02')
        assert _settle(client, pos.id, settle_date='2026-07-01', principal=100000, gain=3000).status_code == 200
        resp = client.get(f'/api/performance/xirr/?scope=position&position_id={pos.id}')
        assert resp.status_code == 200, resp.get_json()
        data = resp.get_json()['data']
        assert data['xirr'] is not None, data
        assert data['xirr'] > 0
        assert data.get('xirr_reason') is None

    def test_cross_family_position_is_404(self, client, db):
        pos = _buy_bank_wealth(client, db)
        pos.family_id = 2
        db.commit()
        assert _settle(client, pos.id, principal=100000).status_code == 404


class TestBankWealthMarketValueEdit:
    def _ledger(self, db) -> Ledger:
        ledger = Ledger(name='银行账户A', ledger_type='bank', family_id=1)
        db.add(ledger)
        db.flush()
        return ledger

    def test_update_market_value_writes_cents_and_timestamp(self, client, db):
        ledger = self._ledger(db)
        db.commit()
        pos = _buy_bank_wealth(client, db, ledger_id=ledger.id)
        before = pos.value_override_at
        resp = client.patch(
            f'/api/ledgers/{ledger.id}/positions/{pos.id}/',
            json={'market_value_override': 103000},
        )
        assert resp.status_code == 200, resp.get_json()
        db.expire_all()
        pos = db.query(Position).filter_by(id=pos.id).one()
        assert pos.market_value_override == Money.yuan_to_cents(103000)
        assert pos.value_override_at is not None
        assert before is None or pos.value_override_at >= before

    def test_ledger_positions_expose_override_and_use_it_as_market_value(self, client, db):
        """账户详情持仓行：balance 持仓市值取 override（此前按份额 0 显示为 0），并带更新时间。"""
        ledger = self._ledger(db)
        db.commit()
        pos = _buy_bank_wealth(client, db, ledger_id=ledger.id)
        resp = client.patch(
            f'/api/ledgers/{ledger.id}/positions/{pos.id}/',
            json={'market_value_override': 103000},
        )
        assert resp.status_code == 200, resp.get_json()

        listed = client.get(f'/api/ledgers/{ledger.id}/positions/').get_json()['data']
        row = next(item for item in listed['items'] if item['id'] == pos.id)
        assert row['market_value'] == pytest.approx(103000)
        assert row['market_value_override'] == pytest.approx(103000)
        assert row['value_override_at'] is not None

    def test_negative_market_value_is_rejected(self, client, db):
        ledger = self._ledger(db)
        db.commit()
        pos = _buy_bank_wealth(client, db, ledger_id=ledger.id)
        resp = client.patch(
            f'/api/ledgers/{ledger.id}/positions/{pos.id}/',
            json={'market_value_override': -1},
        )
        assert resp.status_code == 400
        assert '不能为负' in resp.get_json()['message']


class TestBankWealthNavRejected:
    def test_bank_wealth_nav_mode_is_rejected(self, client, db):
        """一期遗留（#3407 PR5）：valuation_mode='nav' 的银行理财被拒分支补单测。"""
        resp = client.post(
            '/api/positions/',
            json={
                'op_type': 'buy',
                'symbol': 'Z7001234ABCD',
                'name': '朝朝宝',
                'type': 'bank_wealth',
                'market': '',
                'amount': 50000,
                'valuation_mode': 'nav',
                'trade_date': '2026-11-19',
            },
        )
        assert resp.status_code == 400
        body = resp.get_json()
        assert '银行理财' in body['message']
        assert 'balance' in body['message']
        assert db.query(Position).filter_by(symbol='Z7001234ABCD').count() == 0

    def test_bank_wealth_default_nav_mode_is_rejected(self, client, db):
        resp = client.post(
            '/api/positions/',
            json={
                'op_type': 'buy',
                'symbol': 'Z7001234ABCD',
                'name': '朝朝宝',
                'type': 'bank_wealth',
                'market': '',
                'amount': 50000,
                'trade_date': '2026-11-19',
            },
        )
        assert resp.status_code == 400
