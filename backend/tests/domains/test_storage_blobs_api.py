# -*- coding: utf-8 -*-
"""#4082 内容池 API 验收判据：可见性两态、跨用户私有读 404 不可区分。"""

import io

import pytest

from app.domains.users.models import User
from app.models.content_blob import BlobAcl, ContentBlob
from app.services.storage import blob_registry
from app.services.storage.local_blob_store import LocalBlobStore


@pytest.fixture(autouse=True)
def _local_store(monkeypatch, tmp_path):
    monkeypatch.setattr(blob_registry, 'get_blob_store', lambda: LocalBlobStore(tmp_path / 'blobs'))


@pytest.fixture
def users(db):
    db.add_all([User(id=2, username='u2-storage'), User(id=3, username='u3-storage')])
    db.commit()


def _upload(client, user_id: int, payload: bytes, visibility: str = 'private', name: str = 'note.txt'):
    return client.post(
        '/api/storage/blobs/',
        data={'file': (io.BytesIO(payload), name), 'visibility': visibility},
        content_type='multipart/form-data',
        headers={'X-User-Id': str(user_id)},
    )


def _read(client, user_id: int, sha256: str):
    return client.get(f'/api/storage/blobs/{sha256}/', headers={'X-User-Id': str(user_id)})


def test_public_content_reused_by_private_upload(client, db, users):
    payload = b'public article excerpt'
    first = _upload(client, 1, payload, visibility='public')
    assert first.status_code == 200
    assert first.get_json()['data']['visibility_hint'] == '所有人可见'

    second = _upload(client, 2, payload, visibility='private')
    assert second.status_code == 200
    data = second.get_json()['data']
    assert data['sha256'] == first.get_json()['data']['sha256']
    assert data['public_hit'] is True
    # 公有已有 ⇒ 复用同一对象且如实告知「所有人可见」，不误承诺「仅自己可见」
    assert data['visibility'] == 'public'
    assert data['visibility_hint'] == '所有人可见'
    assert db.query(ContentBlob).count() == 1
    assert db.query(BlobAcl).count() == 0
    assert _read(client, 3, data['sha256']).status_code == 200


def test_cross_user_private_read_is_indistinguishable_from_missing(client, db, users):
    resp = _upload(client, 1, b'private judgment 2023 vs 2025', visibility='private')
    assert resp.status_code == 200
    sha = resp.get_json()['data']['sha256']
    assert resp.get_json()['data']['visibility_hint'] == '仅自己可见的隔离'

    denied = _read(client, 2, sha)
    missing = _read(client, 2, 'f' * 64)
    assert denied.status_code == 404
    assert missing.status_code == 404
    assert denied.get_json() == missing.get_json()
    assert 'owner' not in denied.get_data(as_text=True).lower()
    assert '无权' not in denied.get_data(as_text=True)

    allowed = _read(client, 1, sha)
    assert allowed.status_code == 200
    assert allowed.get_json()['data']['url'].startswith('local://')


def test_private_hit_grants_acl_without_owner_receipt(client, db, users):
    payload = b'two users private copy'
    first = _upload(client, 1, payload, visibility='private')
    second = _upload(client, 2, payload, visibility='private')
    assert first.status_code == 200
    assert second.status_code == 200
    data = second.get_json()['data']
    assert data['public_hit'] is False
    assert db.query(ContentBlob).count() == 1
    assert db.query(BlobAcl).count() == 2
    assert _read(client, 2, data['sha256']).status_code == 200
    assert _read(client, 3, data['sha256']).status_code == 404


def test_invalid_visibility_rejected(client, users):
    resp = _upload(client, 1, b'x', visibility='secret')
    assert resp.status_code == 400
