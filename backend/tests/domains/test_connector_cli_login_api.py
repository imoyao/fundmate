# -*- coding: utf-8 -*-
"""连接器扫码登录 / 回调 API 回归。"""

import pytest
from cryptography.fernet import Fernet

from app.core.auth import _is_public
from app.services.connectors import ttskill


@pytest.fixture(autouse=True)
def credential_key(monkeypatch):
    monkeypatch.setenv('MCP_CREDENTIAL_KEY', Fernet.generate_key().decode('ascii'))
    monkeypatch.setenv('MCP_CREDENTIAL_KEY_VERSION', '1')


@pytest.fixture
def fake_gateway(monkeypatch):
    state = {'detail': {'status': 'pending'}}

    def fake_start(payload):
        return {
            'session_id': 'ses_api_1',
            'device_code': 'dev_api_1',
            'verification_uri_complete': 'https://skills.tiantianfunds.com/ttfund-skills/cli-approve?session_id=ses_api_1',
            'qr_code_url': 'https://skills.tiantianfunds.com/ttfund-skills/cli-approve?session_id=ses_api_1',
            'expires_in': 600,
            'interval': 3,
        }

    monkeypatch.setattr(ttskill, 'session_start', fake_start)
    monkeypatch.setattr(ttskill, 'session_detail', lambda sid, code: dict(state['detail']))
    monkeypatch.setattr(
        ttskill,
        'exchange_token',
        lambda sid, code, pem: {'access_token': 'access-' + 'api', 'refresh_token': 'r', 'expires_in': 3600},
    )
    monkeypatch.setattr(
        ttskill,
        'invoke_skill',
        lambda *args, **kwargs: {
            'raw_result': {'status_code': 200, 'body': {'success': True, 'holding_total_result': {'total': '9.99'}}}
        },
    )
    return state


def test_cli_callback_is_public_and_returns_cors(client):
    assert _is_public('/api/mcp/connectors/cli-callback/', 'POST') is True
    resp = client.post('/api/mcp/connectors/cli-callback/', json={'session_id': 'ses_api_1'})
    assert resp.status_code == 200
    assert resp.get_json() == {'ok': True}
    assert resp.headers.get('Access-Control-Allow-Origin') == '*'


def test_cli_login_api_start_poll_verify_roundtrip(client, db, fake_gateway, monkeypatch):
    monkeypatch.setenv('CONNECTOR_CLI_CALLBACK_URL', 'https://fm.example.com/api/mcp/connectors/cli-callback/')
    resp = client.post('/api/mcp/connections/ttfund/cli-login/')
    assert resp.status_code == 200
    data = resp.get_json()['data']
    assert data['status'] == 'pending'
    assert data['session_id'] == 'ses_api_1'

    resp = client.get('/api/mcp/connections/ttfund/cli-login/ses_api_1/')
    assert resp.status_code == 200
    assert resp.get_json()['data']['status'] == 'pending'

    fake_gateway['detail'] = {'status': 'approved'}
    resp = client.get('/api/mcp/connections/ttfund/cli-login/ses_api_1/')
    assert resp.status_code == 200
    assert resp.get_json()['data']['status'] == 'connected'

    resp = client.get('/api/mcp/connections/')
    listing = resp.get_json()['data']
    assert listing and listing[0]['provider'] == 'ttfund'
    assert listing[0]['auth_type'] == 'cli_login'

    resp = client.post('/api/mcp/connections/ttfund/verify/')
    assert resp.status_code == 200
    body = resp.get_json()['data']
    assert body['tool_count'] == 3
    assert body['account']['total'] == '9.99'

    resp = client.delete('/api/mcp/connections/ttfund/')
    assert resp.status_code == 200
    assert client.get('/api/mcp/connections/').get_json()['data'] == []


def test_cli_login_rejects_unknown_provider_and_session(client):
    assert client.post('/api/mcp/connections/nope/cli-login/').status_code == 422
    assert client.get('/api/mcp/connections/ttfund/cli-login/missing/').status_code == 404
