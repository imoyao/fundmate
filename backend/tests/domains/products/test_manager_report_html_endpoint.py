# -*- coding: utf-8 -*-
"""`GET /api/products/manager-report-html/` 端点契约测试（#4154）。"""

from __future__ import annotations

from datetime import datetime

from app.domains.entitlements.models import Entitlement
from app.domains.products import manager_report_html_views as views

URL = '/api/products/manager-report-html/'
MGR_CODE = 'abcdef123456'


def _grant(db, granted: bool = True):
    db.add(
        Entitlement(
            family_id=1,
            feature='manager-deep-analysis',
            granted=granted,
            granted_at=datetime.utcnow(),
            source='test',
        )
    )
    db.commit()


def test_export_returns_single_file_html(client, db, monkeypatch):
    _grant(db)
    monkeypatch.setattr(
        views,
        'build_manager_report_html_document',
        lambda *args, **kwargs: '<!doctype html><html><body>报告</body></html>',
    )
    resp = client.get(URL, query_string={'mgr_code': MGR_CODE})
    assert resp.status_code == 200
    assert resp.mimetype == 'text/html'
    assert f'manager-report-{MGR_CODE}.html' in resp.headers['Content-Disposition']
    assert 'attachment' in resp.headers['Content-Disposition']
    assert '报告' in resp.get_data(as_text=True)


def test_inline_for_print_preview(client, db, monkeypatch):
    _grant(db)
    monkeypatch.setattr(views, 'build_manager_report_html_document', lambda *a, **k: '<html></html>')
    resp = client.get(URL, query_string={'mgr_code': MGR_CODE, 'inline': 'true'})
    assert resp.status_code == 200
    assert resp.headers['Content-Disposition'] == 'inline'


def test_missing_entitlement_still_403(client, db):
    _grant(db, granted=False)
    resp = client.get(URL, query_string={'mgr_code': MGR_CODE})
    assert resp.status_code == 403
    assert resp.get_json()['error_code'] == 1007


def test_private_audience_rejected(client, db):
    _grant(db)
    resp = client.get(URL, query_string={'mgr_code': MGR_CODE, 'audience': 'private'})
    assert resp.status_code == 403


def test_unknown_manager_404_and_safe_filename(client, db, monkeypatch):
    _grant(db)
    monkeypatch.setattr(views, 'build_manager_report_html_document', lambda *a, **k: None)
    resp = client.get(URL, query_string={'mgr_code': MGR_CODE})
    assert resp.status_code == 404

    monkeypatch.setattr(views, 'build_manager_report_html_document', lambda *a, **k: '<html></html>')
    resp = client.get(URL, query_string={'mgr_code': '../evil'})
    assert resp.status_code == 200
    assert '../' not in resp.headers['Content-Disposition']
