# -*- coding: utf-8 -*-
"""#4139 验收判据：IMA 接入既有「数据连接」页（不新建连接页、不重写连接器）。

覆盖：目录上架、静态令牌双字段与 #4133 凭据同形、白名单受控校验、
跨用户隔离与断开不级联删除档案记录。
"""

from datetime import datetime

import pytest
from cryptography.fernet import Fernet

from app.domains.users.models import User
from app.models.research_material import ResearchMaterial
from app.models.research_snapshot import ResearchSnapshot
from app.models.user_mcp_credential import UserMcpCredential
from app.services.mcp.provider_catalog import list_provider_catalog, seed_provider_catalog
from app.services.research import ima_client


@pytest.fixture(autouse=True)
def _ima_env(monkeypatch):
    monkeypatch.setenv('MCP_CREDENTIAL_KEY', Fernet.generate_key().decode('ascii'))
    monkeypatch.setenv('MCP_CREDENTIAL_KEY_VERSION', '1')
    monkeypatch.delenv('IMA_ALLOWED_KNOWLEDGE_BASE_IDS', raising=False)
    yield


class _FakeIma:
    """注入 ima_client._default_post，记录出域请求体。"""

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
        return {'code': 0, 'data': {}}


def _headers(user_id):
    return {'X-User-Id': str(user_id)}


def test_catalog_lists_ima_static_token_only(app):
    """验收 1：seed 后连接页目录含 ima，单通道 static_token、无对账入口。"""
    seed_provider_catalog()
    resp = app.test_client().get('/api/mcp/providers/')
    assert resp.status_code == 200
    card = next(item for item in resp.get_json()['data'] if item['provider'] == 'ima')
    assert card['auth_types'] == ['static_token']
    assert card['preferred_auth_type'] == 'static_token'
    assert card['supports_sync'] is False
    assert '账号级' in card['description']
    assert {'白名单库原文读取', '显式镜像到我的 IMA'} == {action['name'] for action in card['actions']}
    assert all(not action['tool_name'] for action in card['actions'])
    assert list_provider_catalog()[-1]['provider'] == 'ima'


def test_connect_via_mcp_static_endpoint_shares_ima_credential(client, db):
    """验收 2：连接页静态表单与 /api/research/ima/connection/ 共用同一加密凭据行。"""
    resp = client.post(
        '/api/mcp/connections/static/',
        json={'provider': 'ima', 'client_id': 'fake-ima-client-aaaa', 'api_key': 'fake-ima-secret-bbbb'},
        headers=_headers(1),
    )
    assert resp.status_code == 200
    assert resp.get_json()['data'] == {'provider': 'ima', 'auth_type': 'static_token'}

    status = client.get('/api/research/ima/connection/', headers=_headers(1))
    assert status.status_code == 200
    assert status.get_json()['data']['connected'] is True
    assert 'fake-ima-secret-bbbb' not in status.get_data(as_text=True)
    assert ima_client.load_credentials(1) == {
        'client_id': 'fake-ima-client-aaaa',
        'api_key': 'fake-ima-secret-bbbb',
    }

    rows = db.query(UserMcpCredential).filter(UserMcpCredential.provider == 'ima').all()
    assert len(rows) == 1
    assert rows[0].auth_type == 'static_token'
    assert 'fake-ima-secret-bbbb' not in rows[0].cipher_text

    if db.query(User).filter(User.id == 2).first() is None:
        db.add(User(id=2, family_id=1, username='ima_ui_user_2'))
    db.commit()
    assert client.get('/api/research/ima/connection/', headers=_headers(2)).get_json()['data']['connected'] is False
    with pytest.raises(ima_client.ImaNotConnected):
        ima_client.load_credentials(2)


def test_missing_client_id_rejected_and_other_provider_unchanged(client, db):
    """验收 3：IMA 缺 Client ID 被拒；其余 provider 单字段 api_key 行为不变。"""
    missing = client.post(
        '/api/mcp/connections/static/',
        json={'provider': 'ima', 'api_key': 'fake-ima-secret-bbbb'},
        headers=_headers(1),
    )
    assert missing.status_code == 422
    assert db.query(UserMcpCredential).filter(UserMcpCredential.provider == 'ima').count() == 0

    other = client.post(
        '/api/mcp/connections/static/',
        json={'provider': 'wind', 'api_key': 'wind-fake-token'},
        headers=_headers(1),
    )
    assert other.status_code == 200
    row = db.query(UserMcpCredential).filter(UserMcpCredential.provider == 'wind').one()
    assert ima_client.user_credentials.decrypt_payload(row.cipher_text, row.key_version)['token'] == 'wind-fake-token'


def _connect_via_mcp(client, user_id=1):
    return client.post(
        '/api/mcp/connections/static/',
        json={'provider': 'ima', 'client_id': 'c1', 'api_key': 'k1'},
        headers=_headers(user_id),
    )


def test_verify_via_mcp_endpoint_lists_account_kbs_without_env_whitelist(client, monkeypatch):
    """验收 4/6：verify 只列账号下可选库，不发 MCP tools/list，也不因未配 ENV 失败。"""
    fake = _FakeIma()
    monkeypatch.setattr(ima_client, '_default_post', fake.post)
    assert _connect_via_mcp(client).status_code == 200

    ok = client.post('/api/mcp/connections/ima/verify/', headers=_headers(1))
    assert ok.status_code == 200
    data = ok.get_json()['data']
    assert data['kind'] == 'ima_knowledge'
    assert data['tool_count'] == 2
    assert {tool['name'] for tool in data['tools']} == {'kb_allow_1', 'kb_second'}
    assert data['target_knowledge_base_id'] == ''
    assert len(fake.calls) == 1
    assert fake.calls[0]['url'].endswith('/openapi/wiki/v1/get_addable_knowledge_base_list')
    assert all('get_knowledge_list' not in call['url'] for call in fake.calls)


def test_select_and_change_target_from_connection_ui(client, db, monkeypatch):
    """验收 2/3/6：在既有连接页选库 / 改选，服务端按 user_id 持久化，改选即刻生效。"""
    fake = _FakeIma()
    monkeypatch.setattr(ima_client, '_default_post', fake.post)
    assert _connect_via_mcp(client).status_code == 200

    candidates = client.get('/api/research/ima/knowledge-bases/', headers=_headers(1))
    assert candidates.status_code == 200
    assert [item['name'] for item in candidates.get_json()['data']] == ['多多贝', '备选库']

    selected = client.put(
        '/api/research/ima/target/',
        json={'knowledge_base_id': 'kb_allow_1'},
        headers=_headers(1),
    )
    assert selected.status_code == 200
    assert selected.get_json()['data']['target_knowledge_base_id'] == 'kb_allow_1'
    assert selected.get_json()['data']['target_knowledge_base_name'] == '多多贝'

    verify = client.post('/api/mcp/connections/ima/verify/', headers=_headers(1)).get_json()['data']
    assert verify['target_knowledge_base_id'] == 'kb_allow_1'
    assert client.get('/api/research/ima/knowledge/', headers=_headers(1)).status_code == 200

    changed = client.put(
        '/api/research/ima/target/',
        json={'knowledge_base_id': 'kb_second'},
        headers=_headers(1),
    )
    assert changed.status_code == 200
    assert changed.get_json()['data']['target_knowledge_base_id'] == 'kb_second'
    assert (
        client.get('/api/research/ima/knowledge/?knowledge_base_id=kb_allow_1', headers=_headers(1)).status_code == 403
    )
    assert client.get('/api/research/ima/knowledge/', headers=_headers(1)).status_code == 200
    assert fake.calls[-1]['body']['knowledge_base_id'] == 'kb_second'

    # 另一用户不共享目标库
    if db.query(User).filter(User.id == 2).first() is None:
        db.add(User(id=2, family_id=1, username='ima_ui_target_user_2'))
    db.commit()
    assert _connect_via_mcp(client, user_id=2).status_code == 200
    assert (
        client.get('/api/research/ima/connection/', headers=_headers(2)).get_json()['data']['target_knowledge_base_id']
        == ''
    )
    assert client.get('/api/research/ima/knowledge/', headers=_headers(2)).status_code == 403


def test_disconnect_via_mcp_endpoint_preserves_archive(client, db):
    """验收 5：连接页断开与 IMA 专属入口共用凭据，档案记录/摘要/快照全保留。"""
    assert (
        client.post(
            '/api/mcp/connections/static/',
            json={'provider': 'ima', 'client_id': 'c1', 'api_key': 'k1'},
            headers=_headers(1),
        ).status_code
        == 200
    )
    row = ResearchMaterial(
        user_id=1,
        subject_key='manager:110011',
        title='访谈原文',
        url='https://example.com/zhangkun-interview',
        site='IMA',
        content='正文',
        ai_summary='AI 摘要：倾向长期持有',
        visibility='private',
        storage_backend='default',
        source_type='url',
    )
    db.add(row)
    db.add(
        ResearchSnapshot(
            user_id=1,
            subject_key='manager:110011',
            title='当时判断',
            body='2023 年的想法',
            direction='open',
            kind='judgment',
            is_current=True,
            occurred_at=datetime(2023, 1, 1),
        )
    )
    db.commit()

    disc = client.delete('/api/mcp/connections/ima/', headers=_headers(1))
    assert disc.status_code == 200
    assert disc.get_json()['data']['connected'] is False
    assert client.get('/api/research/ima/connection/', headers=_headers(1)).get_json()['data']['connected'] is False
    assert db.query(ResearchMaterial).count() == 1
    assert db.query(ResearchMaterial).first().ai_summary == 'AI 摘要：倾向长期持有'
    assert db.query(ResearchSnapshot).count() == 1
