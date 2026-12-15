# -*- coding: utf-8 -*-
"""天天基金连接器回归：扫码登录落库 / 跨用户隔离 / 只读门禁 / 校验。"""

import json

import pytest
from cryptography.fernet import Fernet

from app.core.database import user_session
from app.domains.users.models import User
from app.models.connector_login_session import ConnectorLoginSession
from app.models.user_mcp_credential import UserMcpCredential
from app.services.connectors import (
    ConnectorAuthError,
    ConnectorError,
    LoginSessionNotFound,
    get_connector,
    login_sessions,
    ttskill,
)
from app.services.mcp import user_credentials


@pytest.fixture
def keys(monkeypatch):
    monkeypatch.setenv('MCP_CREDENTIAL_KEY', Fernet.generate_key().decode('ascii'))
    monkeypatch.setenv('MCP_CREDENTIAL_KEY_VERSION', '1')


@pytest.fixture
def users(db):
    rows = []
    for name in ('tt-a', 'tt-b', 'tt-c'):
        user = User(username=name, family_id=1)
        db.add(user)
        db.flush()
        rows.append(user.id)
    db.commit()
    return rows


@pytest.fixture
def fake_gateway(monkeypatch):
    state = {
        'start_payload': None,
        'detail': {'status': 'pending'},
        'token': {
            'access_token': 'access-' + 'token-xxx',
            'refresh_token': 'refresh-' + 'token-yyy',
            'expires_in': 2592000,
            'scope': 'skill.invoke',
            'account_summary': {'customer_no_masked': '******4091'},
        },
        'calls': [],
        'seq': 0,
    }

    def fake_start(payload):
        state['seq'] += 1
        state['start_payload'] = payload
        session_id = f'ses_test_{state["seq"]}'
        return {
            'session_id': session_id,
            'device_code': f'dev_test_{state["seq"]}',
            'verification_uri_complete': f'https://skills.tiantianfunds.com/ttfund-skills/cli-approve?session_id={session_id}',
            'qr_code_url': f'https://skills.tiantianfunds.com/ttfund-skills/cli-approve?session_id={session_id}',
            'expires_in': 600,
            'interval': 3,
        }

    def fake_detail(session_id, device_code):
        return dict(state['detail'])

    def fake_exchange(session_id, device_code, private_key_pem):
        assert private_key_pem.startswith('-----BEGIN PRIVATE KEY-----')
        return dict(state['token'])

    monkeypatch.setattr(ttskill, 'session_start', fake_start)
    monkeypatch.setattr(ttskill, 'session_detail', fake_detail)
    monkeypatch.setattr(ttskill, 'exchange_token', fake_exchange)
    return state


def test_start_login_returns_qr_and_encrypts_pending_session(keys, users, fake_gateway):
    user_id = users[0]
    connector = get_connector('ttfund')
    result = connector.start_login(user_id, callback_url='https://fm.example.com/api/mcp/connectors/cli-callback/')

    assert result['status'] == 'pending'
    assert result['session_id'] == 'ses_test_1'
    assert 'ttfund-skills/cli-approve' in result['verification_uri_complete']
    assert 'BEGIN PRIVATE KEY' not in json.dumps(result)
    payload = fake_gateway['start_payload']
    assert payload['callback_url'] == 'https://fm.example.com/api/mcp/connectors/cli-callback/'
    assert payload['sign_algorithm'] == 'ed25519'
    assert payload['device_public_key']
    assert payload['token_exchange'] == 'cli_signed'

    with user_session() as db:
        row = db.query(ConnectorLoginSession).filter_by(user_id=user_id, session_id='ses_test_1').one()
        assert row.status == 'pending'
        assert 'BEGIN PRIVATE KEY' not in row.cipher_text
        assert 'dev_test_1' not in row.cipher_text
    session = login_sessions.load_login_session(user_id, 'ttfund', 'ses_test_1')
    assert session['state']['device_code'] == 'dev_test_1'
    assert session['state']['device_private_key_pem'].startswith('-----BEGIN PRIVATE KEY-----')


def test_poll_pending_then_connected_and_credential_isolation(keys, users, fake_gateway):
    user_a, user_b, _ = users
    connector = get_connector('ttfund')
    connector.start_login(user_a, callback_url='https://fm.example.com/cb')

    pending = connector.poll_login(user_a, 'ses_test_1')
    assert pending['status'] == 'pending'

    # 别的用户拿同一个 session_id 也查不到（按 user_id 归属隔离）
    with pytest.raises(LoginSessionNotFound):
        connector.poll_login(user_b, 'ses_test_1')

    fake_gateway['detail'] = {'status': 'approved'}
    connected = connector.poll_login(user_a, 'ses_test_1')
    assert connected['status'] == 'connected'
    assert connected['account_summary'] == {'customer_no_masked': '******4091'}

    cred = user_credentials.load_credential(user_a, 'ttfund')
    assert cred.auth_type == 'cli_login'
    assert cred.token == 'access-token-xxx'
    assert cred.refresh_token == 'refresh-token-yyy'
    assert cred.extra['device_private_key_pem'].startswith('-----BEGIN PRIVATE KEY-----')
    assert cred.extra['session_id'] == 'ses_test_1'
    assert cred.extra['account_summary'] == {'customer_no_masked': '******4091'}
    assert user_credentials.load_credential(user_b, 'ttfund') is None
    assert 'access-token-xxx' not in repr(cred)

    with user_session() as db:
        row = db.query(UserMcpCredential).filter_by(user_id=user_a, provider='ttfund').one()
        assert 'access-token-xxx' not in row.cipher_text
        session_row = db.query(ConnectorLoginSession).filter_by(session_id='ses_test_1').one()
        assert session_row.status == 'consumed'


def test_poll_rejected_and_expired_sessions_do_not_save_credential(keys, users, fake_gateway, monkeypatch):
    _, _, user_c = users
    connector = get_connector('ttfund')
    connector.start_login(user_c, callback_url='https://fm.example.com/cb')
    fake_gateway['detail'] = {'status': 'rejected'}
    assert connector.poll_login(user_c, 'ses_test_1')['status'] == 'rejected'
    assert user_credentials.load_credential(user_c, 'ttfund') is None

    second = connector.start_login(user_c, callback_url='https://fm.example.com/cb')
    second_id = second['session_id']
    monkeypatch.setattr(login_sessions, 'is_expired', lambda session: True)
    assert connector.poll_login(user_c, second_id)['status'] == 'expired'
    assert login_sessions.load_login_session(user_c, 'ttfund', second_id)['status'] == 'expired'


def _save_credential(user_id):
    user_credentials.save_cli_login_credential(
        user_id,
        'ttfund',
        access_token='access-' + 'saved',
        refresh_token='refresh-' + 'saved',
        device_private_key_pem=ttskill.generate_device_key()['device_private_key_pem'],
        device_public_key='pub',
        session_id='ses_saved',
        expires_in=3600,
    )


def test_verify_returns_enabled_capabilities_and_account(keys, users, monkeypatch):
    user_id = users[0]
    _save_credential(user_id)
    captured = {}

    def fake_invoke(access_token, session_id, private_key_pem, **kwargs):
        captured.update(kwargs)
        return {
            'raw_result': {
                'status_code': 200,
                'body': {'success': True, 'holding_total_result': {'total': '123.45', 'fund': '100.00'}},
            }
        }

    monkeypatch.setattr(ttskill, 'invoke_skill', fake_invoke)
    result = get_connector('ttfund').verify(user_id)
    names = [tool['name'] for tool in result['tools']]
    assert names == ['ACCOUNT_HOLDING', 'TRADE_QUERY', 'TTFUND_FAVOR_ZX']
    assert result['tool_count'] == 3
    assert result['account'] == {'total': '123.45', 'fund': '100.00'}
    assert captured['skill_id'] == 'ACCOUNT_HOLDING'
    assert captured['action'] == 'holding_total'
    assert captured['skill_version'] == '1.2.7'


def test_invoke_blocks_write_and_unenabled_skills(keys, users):
    user_id = users[0]
    _save_credential(user_id)
    connector = get_connector('ttfund')
    with pytest.raises(ConnectorError) as write_exc:
        connector.invoke(user_id, 'FUND_TRADE_ENTRY', 'order')
    assert write_exc.value.code == 'forbidden'

    with pytest.raises(ConnectorError) as eval_exc:
        connector.invoke(user_id, 'TTFUND_NAV_INFO', 'nav')
    assert eval_exc.value.code == 'forbidden'

    with pytest.raises(ConnectorError):
        connector.invoke(user_id, 'NOT_A_SKILL', 'x')


def test_verify_without_connection_raises_auth_error(keys, users):
    with pytest.raises(ConnectorAuthError):
        get_connector('ttfund').verify(users[1])
