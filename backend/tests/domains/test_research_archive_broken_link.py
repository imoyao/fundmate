# -*- coding: utf-8 -*-
"""#4084 断链预期态验收判据：档案前后对比、状态派生、按原 key 恢复。

不触网、不触真库；与 #4083 的 BYO 单目标写入夹具共用 FakeS3Client。
"""

import io

import pytest
from cryptography.fernet import Fernet

from app.domains.users.models import User
from app.models.research_material import ResearchMaterial
from app.models.research_snapshot import ResearchSnapshot
from app.services.ai_recognizer import llm_user_config
from app.services.storage import blob_registry, byo_storage, research_archive, research_materials
from app.services.storage.r2_blob_store import R2BlobStore
from tests.services.storage.test_byo_storage import (
    ACCESS_KEY,
    BUCKET,
    ENDPOINT,
    SECRET_KEY,
    FakeS3Client,
)

HINT = '原件不可见，重新授权后可恢复'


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
    db.add(User(id=2, username='u2-archive'))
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


def _seed_archive(client, db, fake_client):
    """建一条 BYO 原件 + AI 摘要 + 备注 + 两条判断快照。"""
    assert _configure(client, 1).status_code == 200
    created = client.post(
        '/api/research/materials/',
        data={
            'file': (io.BytesIO(b'2023 interview pdf'), 'interview.pdf'),
            'subject_key': 'manager:110011',
            'title': '2023 年访谈',
            'visibility': 'private',
            'storage_backend': 'byo',
            'mime': 'application/pdf',
        },
        content_type='multipart/form-data',
        headers={'X-User-Id': '1'},
    )
    assert created.status_code == 200
    material = created.get_json()['data']
    row = db.query(ResearchMaterial).filter_by(id=material['id']).one()
    row.ai_summary = 'AI 摘要：自述长期持有，未注明统计截止日'
    row.note = '我当时的判断依据：波动是价格而非风险'
    db.commit()
    assert (
        client.post(
            '/api/research/snapshots/',
            json={
                'subject_key': 'manager:110011',
                'occurred_at': '2023-06-20',
                'direction': 'bull',
                'title': '消费护城河仍在',
                'body': '当时依据：高 ROE 集中、换手率低',
                'linked_material_ids': [material['id']],
            },
            headers={'X-User-Id': '1'},
        ).status_code
        == 200
    )
    assert (
        client.post(
            '/api/research/snapshots/',
            json={
                'subject_key': 'manager:110011',
                'occurred_at': '2025-09-18',
                'direction': 'watch',
                'title': '改为观察规模与风格约束',
                'body': '规模上行后选股自由度被压缩',
                'linked_material_ids': [material['id']],
            },
            headers={'X-User-Id': '1'},
        ).status_code
        == 200
    )
    return material


def test_revoke_keeps_archive_counts_and_derived_hint(client, db, users, _env, fake_client):
    """验收 1：撤销授权前后记录/AI 摘要/备注/快照条数完全不变。"""
    material = _seed_archive(client, db, fake_client)
    before = client.get('/api/research/archive/?subject_key=manager:110011', headers={'X-User-Id': '1'})
    assert before.status_code == 200
    before_data = before.get_json()['data']
    assert before_data['counts'] == {
        'materials': 1,
        'snapshots': 2,
        'ai_summaries': 1,
        'notes': 1,
        'unavailable_originals': 0,
    }
    assert before_data['materials'][0]['original_status'] == 'available'

    assert client.delete('/api/storage/byo/', headers={'X-User-Id': '1'}).status_code == 200
    after = client.get('/api/research/archive/?subject_key=manager:110011', headers={'X-User-Id': '1'})
    assert after.status_code == 200
    after_data = after.get_json()['data']
    assert after_data['counts'] == {
        'materials': 1,
        'snapshots': 2,
        'ai_summaries': 1,
        'notes': 1,
        'unavailable_originals': 1,
    }
    assert before_data['snapshots'] == after_data['snapshots']
    assert before_data['materials'][0]['ai_summary'] == after_data['materials'][0]['ai_summary']
    assert before_data['materials'][0]['note'] == after_data['materials'][0]['note']
    assert after_data['materials'][0]['original_hint'] == HINT
    assert after_data['materials'][0]['download_url'] is None
    assert '记录已删除' not in str(after_data)

    # 快照表结构本身没有任何存储状态列，响应也不含派生态
    columns = {c.name for c in ResearchSnapshot.__table__.columns}
    assert not (research_archive.SNAPSHOT_STORAGE_FIELDS & columns)
    for snap in after_data['snapshots']:
        assert not (research_archive.SNAPSHOT_STORAGE_FIELDS & snap.keys())

    # 跨用户不可见
    assert client.get('/api/research/archive/', headers={'X-User-Id': '2'}).get_json()['data']['counts'] == {
        'materials': 0,
        'snapshots': 0,
        'ai_summaries': 0,
        'notes': 0,
        'unavailable_originals': 0,
    }
    assert material['storage_backend'] == 'byo'


def test_byo_availability_derived_by_auth_state(client, db, users, _env, fake_client):
    """验收 2：storage_backend=byo × 授权/未授权两态状态派生，远端失败也为预期断链。"""
    material = _seed_archive(client, db, fake_client)
    row = db.query(ResearchMaterial).filter_by(id=material['id']).one()
    assert row.storage_backend == 'byo'

    # 授权态：详情实时 head + presign；列表态只读授权态不发远端 head
    detail = research_materials.material_availability(db, row, check_remote=True, byo_client=fake_client)
    assert detail['status'] == 'available'
    assert detail['download_url'].startswith('byo://')
    listed = research_materials.material_availability(db, row, check_remote=False)
    assert listed['status'] == 'available'

    # 未授权态：不抛异常，直接派生断链态
    assert client.delete('/api/storage/byo/', headers={'X-User-Id': '1'}).status_code == 200
    for check_remote in (True, False):
        state = research_materials.material_availability(db, row, check_remote=check_remote, byo_client=fake_client)
        assert state == {'status': 'unavailable', 'hint': HINT, 'download_url': None}

    # 重新授权但远端对象已删（删库）：head 404 也归预期断链，不回落我方池
    assert _configure(client, 1).status_code == 200
    fake_client.objects.clear()
    state = research_materials.material_availability(db, row, check_remote=True, byo_client=fake_client)
    assert state == {'status': 'unavailable', 'hint': HINT, 'download_url': None}
    assert _env == []


def test_reauthorize_recovers_by_original_key_without_new_object(client, db, users, _env, fake_client):
    """验收 3：重新授权后按原 object_key 读到原件且无新增对象。"""
    material = _seed_archive(client, db, fake_client)
    original_key = material['object_key']
    put_calls = list(fake_client.put_calls)
    assert len(put_calls) == 1

    assert client.delete('/api/storage/byo/', headers={'X-User-Id': '1'}).status_code == 200
    assert _configure(client, 1).status_code == 200
    recovered = client.get(f'/api/research/materials/{material["id"]}/', headers={'X-User-Id': '1'})
    assert recovered.status_code == 200
    data = recovered.get_json()['data']
    assert data['original_status'] == 'available'
    assert data['object_key'] == original_key
    assert data['download_url'].startswith('byo://')
    assert fake_client.put_calls == put_calls  # 零新增对象
    assert _env == []
