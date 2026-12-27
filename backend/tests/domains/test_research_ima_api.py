# -*- coding: utf-8 -*-
"""#4133 / #4126 / #4144 验收判据：IMA 静态令牌连接、用户自选目标库 fail-closed、单向镜像与断链保留。"""

from datetime import datetime

import pytest
from cryptography.fernet import Fernet

from app.domains.users.models import User
from app.models.research_material import ResearchMaterial
from app.models.research_snapshot import ResearchSnapshot
from app.models.user_mcp_credential import UserMcpCredential
from app.services.research import ima_client


@pytest.fixture(autouse=True)
def _ima_env(monkeypatch):
    monkeypatch.setenv('MCP_CREDENTIAL_KEY', Fernet.generate_key().decode('ascii'))
    monkeypatch.setenv('MCP_CREDENTIAL_KEY_VERSION', '1')
    monkeypatch.delenv('IMA_ALLOWED_KNOWLEDGE_BASE_IDS', raising=False)
    yield


class _FakeIma:
    """注入 ima_client._default_post / _default_get；记录所有出域请求体。"""

    def __init__(self):
        self.calls = []

    def post(self, url, body, headers, timeout):
        self.calls.append({'url': url, 'body': dict(body), 'headers': dict(headers)})
        path = url.rsplit('/', 1)[-1]
        if path == 'get_addable_knowledge_base_list':
            return {
                'code': 0,
                'data': {
                    'addable_knowledge_base_list': [
                        {'id': 'kb_allow_1', 'name': '多多贝'},
                        {'id': 'kb_second', 'name': '备选库'},
                        {'id': 'kb_other', 'name': '其他库'},
                    ],
                    'is_end': True,
                },
            }
        if path == 'get_knowledge_list':
            return {
                'code': 0,
                'data': {
                    'knowledge_list': [{'media_id': 'm1', 'title': '张坤访谈纪要', 'media_type': 9}],
                    'is_end': True,
                    'next_cursor': '',
                },
            }
        if path == 'get_media_info':
            return {
                'code': 0,
                'data': {
                    'media_type': 9,
                    'url_info': {
                        'url': 'https://bucket.cos.example.myqcloud.com/note.md',
                        'headers': {'x-cos-token': 'tmp'},
                    },
                },
            }
        if path == 'import_urls':
            url0 = body['urls'][0]
            return {'code': 0, 'data': {'results': {url0: {'ret_code': 0, 'media_id': 'm_new'}}}}
        return {'code': 0, 'data': {}}

    def get(self, url, headers, timeout, max_bytes):
        return ('# 张坤访谈\n\n长期持有优质公司'.encode('utf-8'), 'text/markdown')


def _headers(user_id):
    return {'X-User-Id': str(user_id)}


def _connect(client, user_id=1, client_id='fake-ima-client-aaaa', api_key='fake-ima-secret-bbbb'):
    return client.post(
        '/api/research/ima/connection/',
        json={'client_id': client_id, 'api_key': api_key},
        headers=_headers(user_id),
    )


def test_connection_scope_notice_and_user_isolation(client, db):
    """验收 1：账号级 static_token 加密落 user_mcp_credentials，按 user_id 隔离，明示 scope。"""
    resp = _connect(client)
    assert resp.status_code == 200
    data = resp.get_json()['data']
    assert data['connected'] is True
    assert '账号级' in data['scope_notice'] and '没有按知识库或文件夹收窄' in data['scope_notice']
    assert '权威副本' in data['authority_notice']
    assert 'fake-ima-secret-bbbb' not in resp.get_data(as_text=True)
    assert 'fake-ima-client-aaaa' not in resp.get_data(as_text=True)

    rows = db.query(UserMcpCredential).filter(UserMcpCredential.provider == 'ima').all()
    assert len(rows) == 1
    assert rows[0].auth_type == 'static_token'
    assert 'fake-ima-secret-bbbb' not in rows[0].cipher_text
    if db.query(User).filter(User.id == 2).first() is None:
        db.add(User(id=2, family_id=1, username='ima_test_user_2'))
    db.commit()

    assert client.get('/api/research/ima/connection/', headers=_headers(1)).get_json()['data']['connected'] is True
    assert client.get('/api/research/ima/connection/', headers=_headers(2)).get_json()['data']['connected'] is False


def _select_target(client, kb_id='kb_allow_1', user_id=1):
    return client.put(
        '/api/research/ima/target/',
        json={'knowledge_base_id': kb_id},
        headers=_headers(user_id),
    )


def test_whitelist_fail_closed(client, db, monkeypatch):
    """验收 2/4：未选目标库或指定非目标库一律 403 且零正文 HTTP 请求。"""
    fake = _FakeIma()
    monkeypatch.setattr(ima_client, '_default_post', fake.post)
    assert _connect(client).status_code == 200

    resp = client.get('/api/research/ima/knowledge/', headers=_headers(1))
    assert resp.status_code == 403
    assert '尚未选择' in resp.get_json()['message']
    assert fake.calls == []

    selected = _select_target(client)
    assert selected.status_code == 200
    assert selected.get_json()['data']['target_knowledge_base_id'] == 'kb_allow_1'
    assert selected.get_json()['data']['target_knowledge_base_name'] == '多多贝'
    assert len(fake.calls) == 1  # 仅选库时的账号元数据列举

    bad = client.get('/api/research/ima/knowledge/?knowledge_base_id=kb_other', headers=_headers(1))
    assert bad.status_code == 403
    assert len(fake.calls) == 1  # 未新增出域请求

    ok = client.get('/api/research/ima/knowledge/', headers=_headers(1))
    assert ok.status_code == 200
    assert ok.get_json()['data'][0]['media_id'] == 'm1'
    assert len(fake.calls) == 2
    assert fake.calls[-1]['body']['knowledge_base_id'] == 'kb_allow_1'

    # 目标库按 user_id 隔离：另一用户即便连了 IMA，也不能沿用本用户的目标库
    if db.query(User).filter(User.id == 2).first() is None:
        db.add(User(id=2, family_id=1, username='ima_target_user_2'))
    db.commit()
    assert _connect(client, user_id=2).status_code == 200
    resp2 = client.get('/api/research/ima/knowledge/', headers=_headers(2))
    assert resp2.status_code == 403
    assert '尚未选择' in resp2.get_json()['message']
    assert len(fake.calls) == 2  # 未为 user 2 新增任何 IMA 请求


def test_target_selection_change_and_env_ceiling(client, monkeypatch):
    """验收 2/3/5：用户自选 / 改选 / 伪造拒绝 / 移除后 fail-closed / ENV 仅作上限。"""
    fake = _FakeIma()
    monkeypatch.setattr(ima_client, '_default_post', fake.post)
    assert _connect(client).status_code == 200

    candidates = client.get('/api/research/ima/knowledge-bases/', headers=_headers(1))
    assert candidates.status_code == 200
    assert {item['knowledge_base_id']: item['name'] for item in candidates.get_json()['data']} == {
        'kb_allow_1': '多多贝',
        'kb_second': '备选库',
        'kb_other': '其他库',
    }
    assert not any(item['selected'] for item in candidates.get_json()['data'])

    forged = _select_target(client, 'kb_forged')
    assert forged.status_code == 403
    assert '不在你的 IMA 账号下' in forged.get_json()['message']

    assert _select_target(client, 'kb_second').status_code == 200
    status = client.get('/api/research/ima/connection/', headers=_headers(1)).get_json()['data']
    assert status['target_knowledge_base_id'] == 'kb_second'
    assert status['default_knowledge_base_id'] == 'kb_second'
    assert status['allowed_knowledge_base_ids'] == ['kb_second']
    assert (
        client.get('/api/research/ima/knowledge-bases/', headers=_headers(1)).get_json()['data'][1]['selected'] is True
    )

    # 改选立即生效，旧库不再被允许
    assert _select_target(client, 'kb_allow_1').status_code == 200
    assert (
        client.get('/api/research/ima/knowledge/?knowledge_base_id=kb_second', headers=_headers(1)).status_code == 403
    )

    # ENV 配了上限：用户目标库须落在交集内
    monkeypatch.setenv('IMA_ALLOWED_KNOWLEDGE_BASE_IDS', 'kb_allow_1')
    assert client.get('/api/research/ima/knowledge/', headers=_headers(1)).status_code == 200
    assert _select_target(client, 'kb_other').status_code == 403
    monkeypatch.setenv('IMA_ALLOWED_KNOWLEDGE_BASE_IDS', 'kb_second')
    assert client.get('/api/research/ima/knowledge/', headers=_headers(1)).status_code == 403
    assert '不在允许范围内' in client.get('/api/research/ima/knowledge/', headers=_headers(1)).get_json()['message']
    monkeypatch.delenv('IMA_ALLOWED_KNOWLEDGE_BASE_IDS')

    removed = client.delete('/api/research/ima/target/', headers=_headers(1))
    assert removed.status_code == 200
    assert removed.get_json()['data']['target_knowledge_base_id'] == ''
    assert client.get('/api/research/ima/knowledge/', headers=_headers(1)).status_code == 403


def test_import_and_disconnect_keeps_archive(client, db, monkeypatch):
    """验收 2/4：白名单原文入库，断连不级联删除记录、AI 摘要与判断快照。"""
    fake = _FakeIma()
    monkeypatch.setattr(ima_client, '_default_post', fake.post)
    monkeypatch.setattr(ima_client, '_default_get', fake.get)
    assert _connect(client).status_code == 200
    assert _select_target(client).status_code == 200

    resp = client.post(
        '/api/research/ima/import/',
        json={
            'media_id': 'm1',
            'knowledge_base_id': 'kb_allow_1',
            'subject_key': 'manager:110011',
            'title': '张坤访谈纪要',
            'visibility': 'private',
            'storage_backend': 'default',
        },
        headers=_headers(1),
    )
    assert resp.status_code == 200
    assert '长期持有' in resp.get_json()['data']['content']
    assert db.query(ResearchMaterial).count() == 1
    row = db.query(ResearchMaterial).first()
    row.ai_summary = 'AI 摘要：倾向长期持有'
    db.commit()

    snapshot = ResearchSnapshot(
        user_id=1,
        subject_key='manager:110011',
        title='当时判断',
        body='2023 年的想法',
        direction='open',
        kind='judgment',
        is_current=True,
        occurred_at=datetime(2023, 1, 1),
    )
    db.add(snapshot)
    db.commit()

    disc = client.delete('/api/research/ima/connection/', headers=_headers(1))
    assert disc.status_code == 200
    assert disc.get_json()['data']['connected'] is False
    assert db.query(ResearchMaterial).count() == 1
    assert db.query(ResearchMaterial).first().ai_summary == 'AI 摘要：倾向长期持有'
    assert db.query(ResearchSnapshot).count() == 1

    # 断连后再读必须 fail-closed
    assert client.get('/api/research/ima/knowledge/', headers=_headers(1)).status_code == 400


def test_mirror_opt_in_and_no_snapshot_exfiltration(client, db, monkeypatch):
    """验收 3/5：未勾选零写调用；勾选后只发原始 URL，绝不携带摘要/备注/快照。"""
    fake = _FakeIma()
    monkeypatch.setattr(ima_client, '_default_post', fake.post)
    assert _connect(client).status_code == 200
    assert _select_target(client).status_code == 200
    fake.calls.clear()  # 选库元数据列举已完成，以下断言只针对镜像写调用

    row = ResearchMaterial(
        user_id=1,
        subject_key='manager:110011',
        title='访谈原文',
        url='https://example.com/zhangkun-interview',
        site='外部',
        content='正文',
        ai_summary='机密 AI 摘要',
        note='我的私密备注',
        visibility='private',
        storage_backend='default',
        source_type='url',
    )
    db.add(row)
    db.add(
        ResearchSnapshot(
            user_id=1,
            subject_key='manager:110011',
            title='判断快照',
            body='不可出域的判断',
            direction='open',
            kind='judgment',
            is_current=True,
            occurred_at=datetime(2023, 1, 1),
        )
    )
    db.commit()

    no_opt = client.post(
        '/api/research/ima/mirror/',
        json={'material_id': row.id, 'knowledge_base_id': 'kb_allow_1', 'sync_opt_in': False},
        headers=_headers(1),
    )
    assert no_opt.status_code == 403
    assert fake.calls == []

    yes = client.post(
        '/api/research/ima/mirror/',
        json={'material_id': row.id, 'knowledge_base_id': 'kb_allow_1', 'sync_opt_in': True},
        headers=_headers(1),
    )
    assert yes.status_code == 200
    assert yes.get_json()['data']['mirrored'] is True
    assert len(fake.calls) == 1
    call = fake.calls[0]
    assert call['url'].endswith('/openapi/wiki/v1/import_urls')
    assert set(call['body']) == {'knowledge_base_id', 'folder_id', 'urls'}
    assert call['body']['folder_id'] == 'kb_allow_1'
    assert call['body']['urls'] == ['https://example.com/zhangkun-interview']
    serialized = str(call['body'])
    for banned in ('ai_summary', 'research_snapshot', '机密 AI 摘要', '我的私密备注', '不可出域的判断'):
        assert banned not in serialized


def test_download_blob_blocks_non_official_host():
    """IMA 原文下载链接只允许官方 COS / IMA 域名（SSRF 边界）。"""
    with pytest.raises(ima_client.ImaApiError, match='域名不在允许范围内'):
        ima_client.download_blob('https://evil.example.com/secret.pdf')
