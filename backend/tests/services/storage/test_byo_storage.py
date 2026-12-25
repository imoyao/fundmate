# -*- coding: utf-8 -*-
"""#4083 BYO 单目标写入、encrypted token 与断链预期态判据（不触网、不触真库）。"""

import hashlib
import io
import json

import pytest
from cryptography.fernet import Fernet

from app.core.exceptions import SBException
from app.models.content_blob import BlobAcl, ContentBlob
from app.models.research_material import ResearchMaterial
from app.models.user_storage_config import UserStorageConfig
from app.services.ai_recognizer import llm_user_config
from app.services.storage import blob_registry, byo_storage, research_materials

ENDPOINT = 'https://acct123.r2.cloudflarestorage.com'
BUCKET = 'my-private-research'
ACCESS_KEY = 'AKIA_BYO_ACCESS_KEY'
SECRET_KEY = 'super-secret-byo-token-9876'


class _S3Error(Exception):
    """模拟 botocore ClientError 的 .response 结构。"""

    def __init__(self, code: str, status: int):
        super().__init__(code)
        self.response = {'Error': {'Code': code}, 'ResponseMetadata': {'HTTPStatusCode': status}}


class FakeS3Client:
    """记录 put/head 调用并能注入 403 失败，断言我方池零写入。"""

    def __init__(self, *, fail_put: bool = False, missing: bool = False):
        self.put_calls = []
        self.head_calls = []
        self.objects = {}
        self.fail_put = fail_put
        self.missing = missing

    def put_object(self, Bucket, Key, Body, ContentType='application/octet-stream'):
        self.put_calls.append((Bucket, Key))
        if self.fail_put:
            raise _S3Error('AccessDenied', 403)
        self.objects[(Bucket, Key)] = Body.read()

    def head_object(self, Bucket, Key):
        self.head_calls.append((Bucket, Key))
        data = self.objects.get((Bucket, Key))
        if self.missing or data is None:
            raise _S3Error('NoSuchKey', 404)
        return {'ContentLength': len(data), 'ContentType': 'application/octet-stream'}

    def generate_presigned_url(self, op, Params, ExpiresIn):
        return f'byo://{Params["Bucket"]}/{Params["Key"]}'


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv('LLM_CREDENTIAL_KEY', Fernet.generate_key().decode('ascii'))
    monkeypatch.delenv('LLM_CREDENTIAL_KEY_VERSION', raising=False)
    monkeypatch.setattr(
        llm_user_config.socket,
        'getaddrinfo',
        lambda *a, **k: [(2, 1, 6, '', ('93.184.216.34', 0))],
    )


@pytest.fixture
def our_store_spy(monkeypatch):
    """盯死我方后端存储 put_stream：BYO 路径必须为 0 次。"""
    calls = []

    class _Spy:
        def put_stream(self, stream, *, content_type='application/octet-stream'):
            calls.append('put')
            raise AssertionError('BYO 路径不得调用我方后端存储 put')

    monkeypatch.setattr(blob_registry, 'get_blob_store', lambda: _Spy())
    return calls


def _configure(db, user_id=1):
    return byo_storage.configure_byo(
        db,
        user_id,
        endpoint_url=ENDPOINT,
        bucket=BUCKET,
        access_key_id=ACCESS_KEY,
        secret_access_key=SECRET_KEY,
    )


def test_private_byo_writes_only_user_bucket(db, our_store_spy):
    """验收 1：private && byo 只调用用户 bucket 的 put，我方 put = 0、零元数据行。"""
    _configure(db)
    client = FakeS3Client()
    payload = b'2023 original essay pdf bytes'
    sha = hashlib.sha256(payload).hexdigest()

    row = research_materials.ingest_material(
        db,
        1,
        io.BytesIO(payload),
        subject_key='manager:110011',
        title='2023 年的一次访谈',
        visibility='private',
        storage_backend='byo',
        mime='application/pdf',
        byo_client=client,
    )
    db.commit()

    assert our_store_spy == []
    assert client.put_calls == [(BUCKET, f'blobs/{sha}')]
    assert db.query(ContentBlob).count() == 0
    assert db.query(BlobAcl).count() == 0
    assert row.storage_backend == 'byo'
    assert row.blob_sha256 == sha
    assert row.object_key == f'blobs/{sha}'
    assert row.visibility == 'private'


def test_token_encrypted_and_never_echoed(db):
    """验收 2：token 只以 Fernet 密文落库，接口状态不回显明文。"""
    status = _configure(db)
    db.commit()

    config = db.query(UserStorageConfig).filter_by(user_id=1).one()
    assert config.access_key_cipher != ACCESS_KEY
    assert SECRET_KEY not in config.access_key_cipher
    assert ACCESS_KEY not in config.access_key_cipher
    assert byo_storage.decrypt_credentials(config) == {
        'access_key_id': ACCESS_KEY,
        'secret_access_key': SECRET_KEY,
    }
    dumped = json.dumps(status, ensure_ascii=False)
    assert SECRET_KEY not in dumped
    assert ACCESS_KEY not in dumped
    assert status['access_key_masked'] == '****9876'
    assert status['bucket'] == BUCKET


def test_byo_put_failure_is_loud_and_never_falls_back(db, our_store_spy):
    """验收 3：无权访问用户 bucket 显性失败，不静默改写到我方存储。"""
    _configure(db)
    client = FakeS3Client(fail_put=True)

    with pytest.raises(SBException) as exc:
        research_materials.ingest_material(
            db,
            1,
            io.BytesIO(b'private material'),
            subject_key='manager:110011',
            visibility='private',
            storage_backend='byo',
            byo_client=client,
        )
    assert exc.value.status_code == 502
    assert 'BYO' in exc.value.message and '未写入我方存储' in exc.value.message
    assert client.put_calls == [(BUCKET, 'blobs/' + hashlib.sha256(b'private material').hexdigest())]
    assert our_store_spy == []
    assert db.query(ContentBlob).count() == 0
    assert db.query(ResearchMaterial).count() == 0


def test_revocation_is_expected_broken_link_and_reauth_recovers(db, our_store_spy):
    """撤销授权=断链预期态：记录/摘要/备注全保留，重新授权按原 object_key 恢复。"""
    _configure(db)
    client = FakeS3Client()
    payload = b'original attachment before revocation'
    row = research_materials.ingest_material(
        db,
        1,
        io.BytesIO(payload),
        subject_key='manager:110011',
        title='原文',
        visibility='private',
        storage_backend='byo',
        byo_client=client,
    )
    row.ai_summary = 'AI 摘要 · 待核对'
    row.note = '我当时的判断依据'
    db.commit()
    original_key = row.object_key

    byo_storage.revoke_byo(db, 1)
    db.commit()

    detail = research_materials.get_material(db, 1, row.id, byo_client=client)
    assert detail['original_status'] == 'unavailable'
    assert detail['original_hint'] == '原件不可见，重新授权后可恢复'
    assert detail['download_url'] is None
    assert detail['ai_summary'] == 'AI 摘要 · 待核对'
    assert detail['note'] == '我当时的判断依据'
    assert detail['content'] == ''
    assert detail['object_key'] == original_key
    assert db.query(ResearchMaterial).count() == 1
    assert our_store_spy == []

    _configure(db)
    db.commit()
    recovered = research_materials.get_material(db, 1, row.id, byo_client=client)
    assert recovered['original_status'] == 'available'
    assert recovered['download_url'].startswith('byo://')
    assert recovered['object_key'] == original_key
    assert our_store_spy == []


def test_deleted_user_bucket_is_broken_link_without_fallback(db, our_store_spy):
    """用户删库：可达性实时派生为不可用，不回落我方池。"""
    _configure(db)
    client = FakeS3Client(missing=True)
    row = research_materials.ingest_material(
        db,
        1,
        io.BytesIO(b'deleted bucket material'),
        subject_key='manager:110011',
        visibility='private',
        storage_backend='byo',
        byo_client=FakeS3Client(),
    )
    db.commit()

    detail = research_materials.get_material(db, 1, row.id, byo_client=client)
    assert detail['original_status'] == 'unavailable'
    assert detail['original_hint'] == '原件不可见，重新授权后可恢复'
    assert our_store_spy == []
    assert db.query(ContentBlob).count() == 0


def test_byo_scope_constraints(db, our_store_spy):
    """BYO 不进我方公有库；无授权时 fail-loud。"""
    with pytest.raises(SBException) as exc:
        research_materials.ingest_material(
            db,
            1,
            io.BytesIO(b'x'),
            subject_key='manager:110011',
            visibility='private',
            storage_backend='byo',
            byo_client=FakeS3Client(),
        )
    assert exc.value.status_code == 400

    _configure(db)
    with pytest.raises(SBException) as exc:
        research_materials.ingest_material(
            db,
            1,
            io.BytesIO(b'x'),
            subject_key='manager:110011',
            visibility='public',
            storage_backend='byo',
            byo_client=FakeS3Client(),
        )
    assert exc.value.status_code == 400
    assert our_store_spy == []
