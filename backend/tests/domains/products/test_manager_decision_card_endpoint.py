# -*- coding: utf-8 -*-
"""私人决策卡授权与审核端点契约（#4157，设计稿 §7）。"""

from __future__ import annotations

from app.domains.entitlements.models import Entitlement
from app.domains.users.models import User
from app.services.manager import manager_decision_card_access as access

ACCESS_URL = '/api/products/manager-decision-card/access/'
REVIEW_URL = '/api/products/manager-decision-card/review/'
HTML_URL = '/api/products/manager-report-html/'


def _user(db, username: str) -> User:
    user = User(username=username, family_id=1)
    db.add(user)
    db.flush()
    db.commit()
    return user


def _grant(db):
    db.add(Entitlement(family_id=1, feature='manager-deep-analysis', granted=True, source='test'))
    db.commit()


def test_access_request_and_review_flow(client, db, monkeypatch):
    reviewer = _user(db, 'dc-reviewer')
    applicant = _user(db, 'dc-applicant')
    monkeypatch.setenv(access.ENV_REVIEWER_IDS, str(reviewer.id))

    r = client.get(ACCESS_URL, headers={'X-User-Id': str(applicant.id)})
    assert r.status_code == 200
    assert r.get_json()['data']['granted'] is False
    assert r.get_json()['data']['status'] == 'none'

    r = client.post(
        ACCESS_URL, json={'basis': 'high_weight_review', 'note': '申请'}, headers={'X-User-Id': str(applicant.id)}
    )
    assert r.status_code == 200
    assert r.get_json()['data']['status'] == 'pending'

    # 非审核人调用审核端点 → 403
    r = client.post(
        REVIEW_URL,
        json={'user_id': applicant.id, 'decision': 'approve'},
        headers={'X-User-Id': str(applicant.id)},
    )
    assert r.status_code == 403

    r = client.post(
        REVIEW_URL,
        json={'user_id': applicant.id, 'decision': 'approve', 'basis': 'high_weight_review', 'note': '通过'},
        headers={'X-User-Id': str(reviewer.id)},
    )
    assert r.status_code == 200
    assert r.get_json()['data']['granted'] is True

    r = client.get(ACCESS_URL, headers={'X-User-Id': str(applicant.id)})
    assert r.get_json()['data']['granted'] is True


def test_private_html_export_denied_without_db_grant_and_allowed_after(client, db, monkeypatch):
    applicant = _user(db, 'dc-html-user')
    reviewer = _user(db, 'dc-html-reviewer')
    monkeypatch.setenv(access.ENV_REVIEWER_IDS, str(reviewer.id))
    _grant(db)
    monkeypatch.setattr(
        'app.domains.products.manager_report_html_views.build_manager_report_html_parts',
        lambda *a, **k: {
            'html': '<html>private</html>',
            'fact': {'mgr_code': 'abcdef123456', 'fact_fingerprint': 'fp-test', 'conclusion': {'summary': '结论'}},
            'series': {},
            'narrative': None,
        },
    )

    headers = {'X-User-Id': str(applicant.id)}
    r = client.get(HTML_URL, query_string={'mgr_code': 'abcdef123456', 'audience': 'private'}, headers=headers)
    assert r.status_code == 403

    client.post(
        REVIEW_URL,
        json={'user_id': applicant.id, 'decision': 'approve'},
        headers={'X-User-Id': str(reviewer.id)},
    )
    r = client.get(HTML_URL, query_string={'mgr_code': 'abcdef123456', 'audience': 'private'}, headers=headers)
    assert r.status_code == 200
    assert 'private' in r.get_data(as_text=True)
