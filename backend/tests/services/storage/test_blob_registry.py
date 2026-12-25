# -*- coding: utf-8 -*-
"""#4082 全局内容池的可见性视图与 ACL 鉴权判据（不触网、不触真库）。"""

import hashlib
import io

import pytest

from app.core.exceptions import SBException
from app.models.content_blob import BlobAcl, ContentBlob
from app.services.storage import blob_registry
from app.services.storage.local_blob_store import LocalBlobStore


@pytest.fixture
def store(tmp_path):
    return LocalBlobStore(tmp_path / 'blobs')


def _physical_count(store) -> int:
    return len([p for p in store.root.glob('blobs/*') if p.suffix == ''])


def test_public_then_private_reuses_single_object(db, store):
    payload = b'shared public research material'
    sha = hashlib.sha256(payload).hexdigest()

    first = blob_registry.ingest_stream(db, 1, io.BytesIO(payload), visibility='public', store=store)
    second = blob_registry.ingest_stream(db, 2, io.BytesIO(payload), visibility='private', store=store)
    db.commit()

    assert first.sha256 == second.sha256 == sha
    assert second.public_hit is True
    assert second.visibility == 'public'  # 公有内容不因勾选私有而误标「仅自己可见」
    assert second.visibility_hint == '所有人可见'
    assert db.query(ContentBlob).count() == 1
    assert db.query(BlobAcl).count() == 0  # 公有可见性覆盖全部用户，无需私有 ACL
    assert _physical_count(store) == 1
    assert blob_registry.authorize_read(db, 3, sha) is not None


def test_private_hit_shares_object_without_receipt(db, store):
    payload = b'private research notes shared by two users'
    sha = hashlib.sha256(payload).hexdigest()

    first = blob_registry.ingest_stream(db, 1, io.BytesIO(payload), visibility='private', store=store)
    second = blob_registry.ingest_stream(db, 2, io.BytesIO(payload), visibility='private', store=store)
    db.commit()

    assert first.public_hit is False
    assert second.public_hit is False  # 命中他人私有不给明文回执
    assert 'owner' not in repr(second).lower()
    assert db.query(ContentBlob).count() == 1
    assert db.query(BlobAcl).count() == 2
    assert _physical_count(store) == 1
    assert blob_registry.authorize_read(db, 1, sha) is not None
    assert blob_registry.authorize_read(db, 2, sha) is not None
    assert blob_registry.authorize_read(db, 3, sha) is None


def test_private_promoted_to_public_zero_copy(db, store):
    payload = b'later published material'
    sha = hashlib.sha256(payload).hexdigest()

    blob_registry.ingest_stream(db, 1, io.BytesIO(payload), visibility='private', store=store)
    promoted = blob_registry.ingest_stream(db, 2, io.BytesIO(payload), visibility='public', store=store)
    db.commit()

    assert promoted.visibility == 'public'
    assert promoted.public_hit is False  # 投喂前是私有，不报「公有命中」
    assert db.query(ContentBlob).count() == 1
    assert _physical_count(store) == 1
    assert blob_registry.authorize_read(db, 3, sha) is not None


def test_presign_read_denies_unauthorized_and_invalid_sha(db, store):
    payload = b'byo-free private file'
    sha = hashlib.sha256(payload).hexdigest()
    blob_registry.ingest_stream(db, 1, io.BytesIO(payload), visibility='private', store=store)
    db.commit()

    assert blob_registry.presign_read(db, 1, sha, store=store) is not None
    assert blob_registry.presign_read(db, 2, sha, store=store) is None
    assert blob_registry.authorize_read(db, 2, 'not-a-sha256') is None
    assert blob_registry.authorize_read(db, 2, '0' * 64) is None


def test_default_private_copy_is_honest(db, store):
    access = blob_registry.ingest_stream(db, 1, io.BytesIO(b'default private'), store=store)
    assert access.visibility == 'private'
    assert access.visibility_hint == '仅自己可见的隔离'
    assert '我们看不到' not in access.visibility_hint
    assert blob_registry.VISIBILITY_COPY['public'] == '所有人可见'


def test_invalid_visibility_rejected(db, store):
    with pytest.raises(SBException) as exc:
        blob_registry.ingest_stream(db, 1, io.BytesIO(b'x'), visibility='secret', store=store)
    assert exc.value.status_code == 400
