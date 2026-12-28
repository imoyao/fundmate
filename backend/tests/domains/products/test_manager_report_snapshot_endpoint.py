# -*- coding: utf-8 -*-
"""报告快照回看、对比与按需归档端点契约（#4168 / P3）。"""

from __future__ import annotations

from datetime import datetime

from app.domains.entitlements.models import Entitlement
from app.domains.users.models import User
from app.services.manager import manager_report_archive
from app.services.research import ima_client
from tests.services.test_manager_report_snapshot import _save

BASE = '/api/products/manager-report-snapshots/'


def _grant(db, family_id: int = 1):
    db.add(
        Entitlement(
            family_id=family_id,
            feature='manager-deep-analysis',
            granted=True,
            granted_at=datetime.utcnow(),
            source='test',
        )
    )
    db.commit()


def _headers(user_id: int) -> dict:
    return {'X-User-Id': str(user_id)}


def test_snapshot_list_detail_compare_and_html(client, db):
    _grant(db)
    first = _save(db, user_id=1, family_id=1)
    second = _save(db, user_id=1, family_id=1, narrative={'prompt_version': 'lm-v3'})

    listed = client.get(BASE, headers=_headers(1))
    assert listed.status_code == 200
    assert len(listed.get_json()['data']) == 2

    detail = client.get(f'{BASE}{second["id"]}/', headers=_headers(1))
    assert detail.status_code == 200
    assert detail.get_json()['data']['snapshot']['id'] == second['id']
    assert detail.get_json()['data']['previous_comparison']['previous']['id'] == first['id']

    cmp = client.get(f'{BASE}{second["id"]}/compare/', headers=_headers(1))
    assert cmp.status_code == 200
    assert cmp.get_json()['data']['previous']['id'] == first['id']

    versions = client.get(f'{BASE}versions/', headers=_headers(1))
    assert versions.status_code == 200
    assert versions.get_json()['data']['total'] == 2

    pair = client.get(
        f'{BASE}compare/', query_string={'left_id': first['id'], 'right_id': second['id']}, headers=_headers(1)
    )
    assert pair.status_code == 200
    assert pair.get_json()['data']['same_mgr'] is True

    html = client.get(f'{BASE}{second["id"]}/html/', headers=_headers(1))
    assert html.status_code == 200
    assert html.mimetype == 'text/html'
    assert 'attachment' in html.headers['Content-Disposition']
    assert f'-{second["id"]}.html' in html.headers['Content-Disposition']


def test_user_isolation_and_entitlement(client, db):
    _grant(db, family_id=1)
    row = _save(db, user_id=1, family_id=1)
    db.add(User(username='snapshot-no-pro', family_id=3))
    db.add(User(username='snapshot-other', family_id=2))
    db.commit()
    other = db.query(User).filter(User.username == 'snapshot-other').one()
    no_pro = db.query(User).filter(User.username == 'snapshot-no-pro').one()
    assert client.get(BASE, headers=_headers(no_pro.id)).status_code == 403  # 无权益
    _grant(db, family_id=2)
    assert client.get(BASE, headers=_headers(other.id)).get_json()['data'] == []
    assert client.get(f'{BASE}{row["id"]}/', headers=_headers(other.id)).status_code == 404
    assert client.get(f'{BASE}{row["id"]}/html/', headers=_headers(other.id)).status_code == 404


def test_private_snapshot_requires_db_grant(client, db):
    _grant(db)
    row = _save(db, user_id=1, family_id=1, audience='private')
    assert client.get(f'{BASE}{row["id"]}/', headers=_headers(1)).status_code == 403
    assert client.get(f'{BASE}{row["id"]}/html/', headers=_headers(1)).status_code == 403


def test_archive_ima_requires_opt_in_and_honors_whitelist(client, db, monkeypatch):
    _grant(db)
    row = _save(db, user_id=1, family_id=1)
    url = f'{BASE}{row["id"]}/archive-ima/'
    assert client.post(url, json={'sync_opt_in': False}, headers=_headers(1)).status_code == 403

    called = []
    monkeypatch.setattr(
        manager_report_archive,
        'archive_snapshot_to_ima',
        lambda *a, **k: called.append(k) or {'archived': True, 'reused': False, 'media_id': 'm-1'},
    )
    ok = client.post(url, json={'sync_opt_in': True}, headers=_headers(1))
    assert ok.status_code == 200
    assert ok.get_json()['data']['archived'] is True
    assert called == [{'sync_opt_in': True}]

    def _deny(*a, **k):
        raise ima_client.ImaWhitelistError('尚未选择 IMA 目标知识库，请先在连接详情中选库')

    monkeypatch.setattr(manager_report_archive, 'archive_snapshot_to_ima', _deny)
    denied = client.post(url, json={'sync_opt_in': True}, headers=_headers(1))
    assert denied.status_code == 403
    assert '目标知识库' in denied.get_json()['message']


def test_archive_extra_fields_forbidden(client, db):
    _grant(db)
    row = _save(db, user_id=1, family_id=1)
    url = f'{BASE}{row["id"]}/archive-ima/'
    resp = client.post(url, json={'sync_opt_in': True, 'knowledge_base_id': 'hack'}, headers=_headers(1))
    assert resp.status_code == 422
