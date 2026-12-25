# -*- coding: utf-8 -*-
"""#4083 BYO 配置与 research_material 投喂/断链 API 判据（不触网、不触真库）。"""

import hashlib
import io
import json

import pytest
from cryptography.fernet import Fernet

from app.domains.users.models import User
from app.models.content_blob import ContentBlob
from app.models.research_material import ResearchMaterial
from app.models.user_storage_config import UserStorageConfig
from app.services.ai_recognizer import llm_user_config
from app.services.storage import blob_registry, byo_storage
from app.services.storage.r2_blob_store import R2BlobStore
from tests.services.storage.test_byo_storage import (
    ACCESS_KEY,
    BUCKET,
    ENDPOINT,
    SECRET_KEY,
    FakeS3Client,
)


@pytest.fixture
def fake_client():
    return FakeS3Client()


@pytest.fixture(autouse=True)
def _env(monkeypatch, fake_client):
    monkeypatch.setenv('LLM_CREDENTIAL_KEY', Fernet.generate_key().decode('ascii'))
    monkeypatch.delenv('LLM_CREDENTIAL_KEY_VERSION', raising=False)
    monkeypatch.setattr(
        llm_user_config.socket,
        'getaddrinfo',
        lambda *a, **k: [(2, 1, 6, '', ('93.184.216.34', 0))],
    )
    our_puts = []

    class _Spy:
        def put_stream(self, stream, *, content_type='application/octet-stream'):
            our_puts.append('put')
            raise AssertionError('BYO 路径不得调用我方后端存储 put')

    monkeypatch.setattr(blob_registry, 'get_blob_store', lambda: _Spy())

    def _store_for(config, *, client=None):
        creds = byo_storage.decrypt_credentials(config)
        return R2BlobStore.from_credentials(
            endpoint_url=config.endpoint_url,
            bucket=config.bucket,
            access_key_id=creds['access_key_id'],
            secret_access_key=creds['secret_access_key'],
            region=config.region,
            client=fake_client,
        )

    monkeypatch.setattr(byo_storage, 'byo_store_for', _store_for)
    return our_puts


@pytest.fixture
def users(db):
    db.add(User(id=2, username='u2-research'))
    db.commit()


def _configure(client, user_id=1):
    return client.post(
        '/api/storage/byo/',
        json={
            'endpoint_url': ENDPOINT,
            'bucket': BUCKET,
            'access_key_id': ACCESS_KEY,
            'secret_access_key': SECRET_KEY,
        },
        headers={'X-User-Id': str(user_id)},
    )


def _feed(client, user_id=1, payload=b'original pdf', storage_backend='byo'):
    return client.post(
        '/api/research/materials/',
        data={
            'file': (io.BytesIO(payload), 'essay.pdf'),
            'subject_key': 'manager:110011',
            'title': '2023 访谈',
            'visibility': 'private',
            'storage_backend': storage_backend,
            'mime': 'application/pdf',
        },
        content_type='multipart/form-data',
        headers={'X-User-Id': str(user_id)},
    )


def test_configure_and_private_byo_ingest_api(client, db, users, _env, fake_client):
    cfg = _configure(client, 1)
    assert cfg.status_code == 200
    status = cfg.get_json()['data']
    assert status['configured'] is True
    assert status['access_key_masked'] == '****9876'
    assert SECRET_KEY not in json.dumps(status, ensure_ascii=False)
    assert ACCESS_KEY not in json.dumps(status, ensure_ascii=False)
    row = db.query(UserStorageConfig).filter_by(user_id=1).one()
    assert SECRET_KEY not in row.access_key_cipher

    payload = b'2023 research essay bytes'
    resp = _feed(client, 1, payload)
    assert resp.status_code == 200
    data = resp.get_json()['data']
    sha = hashlib.sha256(payload).hexdigest()
    assert data['storage_backend'] == 'byo'
    assert data['object_key'] == f'blobs/{sha}'
    assert data['original_status'] == 'available'
    assert data['download_url'].startswith('byo://')
    assert fake_client.put_calls == [(BUCKET, f'blobs/{sha}')]
    assert _env == []
    assert db.query(ContentBlob).count() == 0


def test_revoke_keeps_record_summary_and_material_is_derived(client, db, users, _env, fake_client):
    assert _configure(client, 1).status_code == 200
    created = _feed(client, 1)
    assert created.status_code == 200
    material_id = created.get_json()['data']['id']

    # AI 摘要与备注由各自写入方落库，撤销授权不得级联删除
    row = db.query(ResearchMaterial).filter_by(id=material_id).one()
    row.ai_summary = 'AI 摘要 · 待核对'
    row.note = '我当时的判断依据'
    db.commit()

    revoked = client.delete('/api/storage/byo/', headers={'X-User-Id': '1'})
    assert revoked.status_code == 200
    assert revoked.get_json()['data']['configured'] is False

    detail = client.get(f'/api/research/materials/{material_id}/', headers={'X-User-Id': '1'})
    assert detail.status_code == 200
    data = detail.get_json()['data']
    assert data['original_status'] == 'unavailable'
    assert data['original_hint'] == '原件不可见，重新授权后可恢复'
    assert data['download_url'] is None
    assert data['ai_summary'] == 'AI 摘要 · 待核对'
    assert data['note'] == '我当时的判断依据'
    assert data['title'] == '2023 访谈'

    listed = client.get('/api/research/materials/', headers={'X-User-Id': '1'})
    assert listed.status_code == 200
    assert listed.get_json()['data'][0]['original_status'] == 'unavailable'

    # 跨用户不可见
    assert client.get(f'/api/research/materials/{material_id}/', headers={'X-User-Id': '2'}).status_code == 404

    # 重新授权后按原 object_key 自动恢复
    assert _configure(client, 1).status_code == 200
    recovered = client.get(f'/api/research/materials/{material_id}/', headers={'X-User-Id': '1'})
    assert recovered.status_code == 200
    assert recovered.get_json()['data']['original_status'] == 'available'
    assert recovered.get_json()['data']['object_key'] == created.get_json()['data']['object_key']
    assert _env == []


def test_byo_failure_returns_explicit_error(client, db, users, _env, fake_client):
    assert _configure(client, 1).status_code == 200
    fake_client.fail_put = True
    resp = _feed(client, 1, b'denied payload')
    assert resp.status_code == 502
    assert 'BYO' in resp.get_json()['message']
    assert '未写入我方存储' in resp.get_json()['message']
    assert _env == []
    assert db.query(ContentBlob).count() == 0
    assert db.query(ResearchMaterial).count() == 0
