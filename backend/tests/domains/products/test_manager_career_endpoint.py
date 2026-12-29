# -*- coding: utf-8 -*-
"""职业生涯收益链与身份裁决端点契约（#4197 PR-2）。"""

from contextlib import closing

from app.core.db_factory import market_session_factory
from app.domains.funds.models import Manager, ManagerIdentityAudit, ManagerIdentityCandidate
from app.domains.users.models import User

CAREER_URL = '/api/products/manager-career/'
CANDIDATES_URL = '/api/products/manager-career/candidates/'
CONFIRM_URL = '/api/products/manager-career/confirm/'
REJECT_URL = '/api/products/manager-career/reject/'


def _seed_market():
    with closing(market_session_factory()()) as mdb:
        a = Manager(mgr_code='ep7a00000001', name='端点同名')
        b = Manager(mgr_code='ep7b00000001', name='端点同名')
        mdb.add_all([a, b])
        mdb.flush()
        cand = ManagerIdentityCandidate(
            group_key='端点同名|ep7a00000001,ep7b00000001',
            name='端点同名',
            mgr_codes=['ep7a00000001', 'ep7b00000001'],
            status='pending',
            score=0.5,
        )
        mdb.add(cand)
        mdb.commit()
        return cand.id


def test_career_read_and_validation(client, db):
    _seed_market()
    r = client.get(CAREER_URL)
    assert r.status_code == 400
    assert r.get_json()['error_code']

    r = client.get(CAREER_URL, query_string={'mgr_code': 'ep7a00000001', 'window': '10y'})
    assert r.status_code == 400

    r = client.get(CAREER_URL, query_string={'mgr_code': 'ep7a00000001', 'window': '3y'})
    assert r.status_code == 200
    data = r.get_json()['data']
    assert data['window'] == '3y'
    assert data['benchmark_code'] == '885001.WI'
    assert data['coverage'] == 'unavailable'
    assert data['reason'] is not None

    r = client.get(CANDIDATES_URL, query_string={'name': '端点同名'})
    assert r.status_code == 200
    assert len(r.get_json()['data']) == 1


def test_decision_uses_login_actor_and_records_audit(client, db):
    cand_id = _seed_market()
    user = User(username='career-owner', family_id=1)
    db.add(user)
    db.commit()
    headers = {'X-User-Id': str(user.id)}
    r = client.post(CONFIRM_URL, json={'candidate_id': cand_id, 'note': '履历核对'}, headers=headers)
    assert r.status_code == 200
    assert r.get_json()['data']['status'] == 'confirmed'

    with closing(market_session_factory()()) as mdb:
        audit = (
            mdb.query(ManagerIdentityAudit)
            .filter(ManagerIdentityAudit.candidate_id == cand_id, ManagerIdentityAudit.action == 'confirm')
            .first()
        )
        assert audit is not None
        assert audit.actor == str(user.id)
        assert audit.note == '履历核对'

    r = client.post(REJECT_URL, json={'candidate_id': cand_id, 'note': '实为不同人'}, headers=headers)
    assert r.status_code == 200
    assert r.get_json()['data']['status'] == 'rejected'
