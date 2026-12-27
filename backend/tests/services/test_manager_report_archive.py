# -*- coding: utf-8 -*-
"""按需归档报告快照到用户自选 IMA 目标库（#4168 / P3）。"""

from __future__ import annotations

import pytest
from cryptography.fernet import Fernet

from app.models.user_ima_target_kb import UserImaTargetKb
from app.services.manager import manager_report_archive as archive
from app.services.manager import manager_report_snapshot as snaps
from app.services.research import ima_client
from tests.services.test_manager_report_snapshot import _save

USER_ID = 42
KB_ID = 'kb-target-001'
CREDENTIAL = {
    'token': 'tmp-security-token',
    'secret_id': 'AKIDEXAMPLE',
    'secret_key': 'SECRETEXAMPLE',
    'appid': '1250000000',
    'bucket_name': 'ima-upload',
    'region': 'ap-guangzhou',
    'cos_key': 'report/abcdef123456.md',
}


@pytest.fixture(autouse=True)
def _credential_key(monkeypatch):
    monkeypatch.setenv('MCP_CREDENTIAL_KEY', Fernet.generate_key().decode('ascii'))
    monkeypatch.setenv('MCP_CREDENTIAL_KEY_VERSION', '1')


def _connect(db, *, target_kb: bool = True):
    from app.services.research import ima_bridge

    ima_bridge.save_connection(USER_ID, 'client-id', 'api-key')
    if target_kb:
        db.add(UserImaTargetKb(user_id=USER_ID, knowledge_base_id=KB_ID, knowledge_base_name='目标平铺库'))
        db.commit()


def _make_snapshot(db):
    return _save(db)


def _post_fn(calls):
    def invoke(url, body, headers, timeout):
        calls.append((url, body, headers))
        if url.endswith('/create_media'):
            return {'code': 0, 'data': {'media_id': 'media-001', 'cos_credential': dict(CREDENTIAL)}}
        return {'code': 0, 'data': {'media_id': 'media-001'}}

    return invoke


def test_opt_in_required_and_no_http_without_it(db):
    row = _make_snapshot(db)
    calls = []
    with pytest.raises(ima_client.ImaSyncNotOptedIn):
        archive.archive_snapshot_to_ima(
            db, USER_ID, row['id'], sync_opt_in=False, post_fn=_post_fn(calls), put_fn=lambda *a: calls.append(a)
        )
    assert calls == []


def test_fail_closed_without_target_kb(db):
    _connect(db, target_kb=False)
    row = _make_snapshot(db)
    calls = []
    with pytest.raises(ima_client.ImaWhitelistError):
        archive.archive_snapshot_to_ima(
            db, USER_ID, row['id'], sync_opt_in=True, post_fn=_post_fn(calls), put_fn=lambda *a: calls.append(a)
        )
    assert calls == []


def test_full_archive_chain_and_idempotency(db):
    _connect(db)
    row = _make_snapshot(db)
    calls, puts = [], []
    result = archive.archive_snapshot_to_ima(
        db, USER_ID, row['id'], sync_opt_in=True, post_fn=_post_fn(calls), put_fn=lambda *a: puts.append(a)
    )
    assert result['archived'] is True
    assert result['reused'] is False
    assert result['knowledge_base_id'] == KB_ID
    assert result['media_id'] == 'media-001'
    assert len(calls) == 2
    assert calls[0][0] == 'https://ima.qq.com/openapi/wiki/v1/create_media'
    assert calls[0][1]['file_ext'] == 'md'
    assert calls[0][1]['content_type'] == 'text/markdown'
    assert calls[1][0] == 'https://ima.qq.com/openapi/wiki/v1/add_knowledge'
    assert calls[1][1]['media_type'] == 7
    assert calls[1][1]['knowledge_base_id'] == KB_ID
    assert calls[1][1]['file_info']['cos_key'] == CREDENTIAL['cos_key']
    assert len(puts) == 1
    url, headers, body, timeout = puts[0]
    assert url == 'https://ima-upload-1250000000.cos.ap-guangzhou.myqcloud.com/report/abcdef123456.md'
    assert headers['x-cos-security-token'] == 'tmp-security-token'
    assert headers['Authorization'].startswith('AWS4-HMAC-SHA256 Credential=AKIDEXAMPLE/')
    assert 'x-cos-security-token' in headers['Authorization']
    assert '# 梁辰 · 基金经理深度报告' in body.decode('utf-8')
    assert 'ai_summary' not in body.decode('utf-8')
    assert 'research_snapshot' not in body.decode('utf-8')

    again = archive.archive_snapshot_to_ima(db, USER_ID, row['id'], sync_opt_in=True, post_fn=_post_fn(calls))
    assert again['reused'] is True
    assert len(calls) == 2


def test_rejects_non_official_upload_host(db):
    bad = dict(CREDENTIAL, custom_domain='evil.example.com')
    with pytest.raises(ima_client.ImaApiError):
        ima_client.cos_upload_url(bad)
    with pytest.raises(ima_client.ImaApiError):
        ima_client.cos_upload_url(dict(CREDENTIAL, cos_key='../escape.md'))


def test_cross_user_snapshot_denied(db):
    _connect(db)
    row = _make_snapshot(db)
    with pytest.raises(ima_client.ImaError) as exc:
        archive.archive_snapshot_to_ima(db, USER_ID + 1, row['id'], sync_opt_in=True)
    assert exc.value.status_code == 404


def test_markdown_hides_private_representatives(db):
    row = _make_snapshot(db)
    orm = snaps.get_snapshot(db, USER_ID, row['id'])
    text = archive.render_report_markdown(orm)
    assert '## 总判断' in text
    assert '## 关键数字' in text
    assert '## 判据核对' in text
    assert 'representative_products' not in text
