# -*- coding: utf-8 -*-
"""ttskill 协议层回归：设备签名 / 请求形状 / 脱敏。"""

import base64
import hashlib
import json

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app.services.connectors import ttskill


@pytest.fixture(autouse=True)
def _no_request_throttle(monkeypatch):
    """单测不测节流本身（另有用例），全局关掉最小间隔避免每用例 sleep 0.6s。"""
    monkeypatch.setattr(ttskill, '_MIN_REQUEST_INTERVAL', 0)


class _FakeResponse:
    def __init__(self, status_code, payload):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        return self._payload


def test_sign_path_strips_gateway_prefix():
    url = 'https://skills-api.tiantianfunds.com/ai-smart-skill-service/openapi/skill/invoke?x=1'
    assert ttskill.sign_path(url) == '/openapi/skill/invoke'
    other = 'https://example.com/openapi/foo'
    assert ttskill.sign_path(other) == '/openapi/foo'


def test_generate_device_key_is_valid_ed25519_pair():
    key = ttskill.generate_device_key()
    assert len(base64.urlsafe_b64decode(key['device_public_key'] + '==')) == 32
    private = serialization.load_pem_private_key(key['device_private_key_pem'].encode('utf-8'), password=None)
    assert isinstance(private, Ed25519PrivateKey)


def test_signed_headers_match_protocol_message():
    key = ttskill.generate_device_key()
    url = 'https://skills-api.tiantianfunds.com/ai-smart-skill-service/openapi/skill/invoke'
    body = b'{"a":1}'
    headers = ttskill.build_signed_headers('POST', url, body, 'ses_1', key['device_private_key_pem'])
    expected_sha = hashlib.sha256(body).hexdigest()
    assert headers['X-Body-SHA256'] == expected_sha
    assert headers['X-Session-Id'] == 'ses_1'
    message = '\n'.join(
        ['POST', ttskill.sign_path(url), expected_sha, headers['X-Timestamp'], headers['X-Nonce'], 'ses_1']
    ).encode('utf-8')
    signature = base64.urlsafe_b64decode(headers['X-Signature'] + '==')
    private = serialization.load_pem_private_key(key['device_private_key_pem'].encode('utf-8'), password=None)
    private.public_key().verify(signature, message)  # 验签失败会抛 InvalidSignature


def test_invoke_skill_sends_nested_payload_and_signature(monkeypatch):
    captured = {}

    def fake_request(method, url, data=None, headers=None, timeout=None):
        captured.update({'method': method, 'url': url, 'data': data, 'headers': headers})
        return _FakeResponse(
            200,
            {'code': 0, 'message': 'success', 'data': {'raw_result': {'status_code': 200, 'body': {'success': True}}}},
        )

    monkeypatch.setattr(ttskill, '_request_session', lambda: _FakeSession(fake_request))
    key = ttskill.generate_device_key()
    data = ttskill.invoke_skill(
        'access-token',
        'ses_1',
        key['device_private_key_pem'],
        skill_id='TRADE_QUERY',
        skill_version='1.1.0',
        action='trade_list',
        fields={'body': {'tradeType': 'all'}},
    )
    payload = json.loads(captured['data'].decode('utf-8'))
    assert payload == {
        'body': {'tradeType': 'all'},
        'skill_id': 'TRADE_QUERY',
        '_skill_version': '1.1.0',
        'action': 'trade_list',
    }
    assert captured['headers']['Authorization'] == 'Bearer access-token'
    assert captured['headers']['X-TTSkill-Env'] == 'prod'
    assert captured['headers']['X-Signature']
    assert data['raw_result']['body']['success'] is True


def test_error_message_never_leaks_token(monkeypatch):
    token = 'secret-' + 'token-value'

    def fake_request(method, url, data=None, headers=None, timeout=None):
        return _FakeResponse(401, {'detail': 'token_expired'})

    monkeypatch.setattr(ttskill, '_request_session', lambda: _FakeSession(fake_request))
    try:
        ttskill.invoke_skill(
            token,
            'ses_1',
            ttskill.generate_device_key()['device_private_key_pem'],
            skill_id='ACCOUNT_HOLDING',
            skill_version='1.2.7',
            action='holding_total',
        )
    except Exception as exc:  # noqa: BLE001
        assert token not in str(exc)
        assert '重新扫码' in str(exc)
    else:
        raise AssertionError('应抛 ConnectorAuthError')


def test_unwrap_result_rejects_business_failure():
    try:
        ttskill.unwrap_result({'raw_result': {'status_code': 200, 'body': {'success': False, 'firstError': 'bad'}}})
    except Exception as exc:  # noqa: BLE001
        assert '上游业务失败' in str(exc)
    else:
        raise AssertionError('应抛 ConnectorError')


def test_safe_error_code_redacts_tokens():
    assert ttskill._safe_error_code('Bearer abcd1234secret') == 'Bearer [redacted]'
    assert ttskill._safe_error_code('eyJhbGciOiJIUzI1NiJ9.abc.def') == '[redacted]'
    assert ttskill._safe_error_code('invalid_session') == 'invalid_session'
    assert ttskill._safe_error_code('x' * 200) == 'x' * 120


def test_upstream_error_log_records_fields_without_leaking_token(monkeypatch):
    captured = []
    monkeypatch.setattr(ttskill.logger, 'warning', lambda fmt, *args: captured.append((fmt, args)))
    # 上游把错误码放在 code/message（非 detail/msg）→ 日志应记录键名与码值
    ttskill._log_upstream_error(401, {'code': 10001, 'message': 'Bearer leaked-token', 'traceId': 'abc'})
    assert captured, '应记录一条上游错误日志'
    fmt, args = captured[-1]
    assert args[0] == 401
    assert 'code' in args[1] and 'message' in args[1] and 'traceId' in args[1]
    assert 'leaked-token' not in str(args)
    assert '[redacted]' in str(args)


def test_generic_401_still_raises_connector_error(monkeypatch):
    """非白名单错误码的 401 保持原行为（通用文案），不误判成授权过期。"""

    def fake_request(method, url, data=None, headers=None, timeout=None):
        return _FakeResponse(401, {'code': 10001, 'message': 'signature invalid'})

    monkeypatch.setattr(ttskill, '_request_session', lambda: _FakeSession(fake_request))
    monkeypatch.setattr(ttskill.logger, 'warning', lambda *a, **k: None)
    try:
        ttskill.invoke_skill(
            'token',
            'ses_1',
            ttskill.generate_device_key()['device_private_key_pem'],
            skill_id='TRADE_QUERY',
            skill_version='1.1.0',
            action='trade_detail',
        )
    except ttskill.ConnectorAuthError:
        raise AssertionError('非白名单 401 不应误判为授权过期')
    except ttskill.ConnectorError as exc:
        assert 'HTTP 401' in str(exc)
    else:
        raise AssertionError('应抛 ConnectorError')


def _ok_skill_response():
    return _FakeResponse(
        200,
        {
            'code': 0,
            'data': {'raw_result': {'status_code': 200, 'body': {'success': True}}},
        },
    )


def test_429_raises_rate_limited_signal_not_generic_error(monkeypatch):
    """429 抛专用 _RateLimited（含友好文案），非白名单 401 行为不变。"""
    monkeypatch.setattr(
        ttskill,
        '_request_session',
        lambda: _FakeSession(lambda *a, **k: _FakeResponse(429, {'detail': 'too many requests'})),
    )
    monkeypatch.setattr(ttskill.logger, 'warning', lambda *a, **k: None)
    try:
        ttskill._request_json('POST', 'https://x/openapi/skill/invoke', payload={'a': 1}, headers={})
    except ttskill._RateLimited as exc:
        assert '频繁' in str(exc)
        assert 'HTTP 401' not in str(exc)
    else:
        raise AssertionError('429 应抛 _RateLimited')


def test_invoke_skill_resigns_on_429_retry(monkeypatch):
    """429 后重新签名重试：第二次请求的签名头与第一次不同（nonce/ts 重签），且成功返回。"""
    seen_headers = []
    responses = [_FakeResponse(429, {'detail': 'slow down'}), _ok_skill_response()]

    def fake_request(method, url, data=None, headers=None, timeout=None):
        seen_headers.append(dict(headers or {}))
        return responses.pop(0)

    monkeypatch.setattr(ttskill, '_request_session', lambda: _FakeSession(fake_request))
    monkeypatch.setattr(ttskill, '_RATE_LIMIT_BACKOFF_SECONDS', 0)  # 测试不等退避
    monkeypatch.setattr(ttskill.logger, 'warning', lambda *a, **k: None)
    key = ttskill.generate_device_key()
    data = ttskill.invoke_skill(
        'tok',
        'ses_1',
        key['device_private_key_pem'],
        skill_id='TRADE_QUERY',
        skill_version='1.1.0',
        action='trade_detail',
    )
    assert data['raw_result']['body']['success'] is True
    assert len(seen_headers) == 2, '应请求两次（429 + 重签重试）'
    h1, h2 = seen_headers
    assert h1['X-Nonce'] != h2['X-Nonce'], '重试必须重新签名（nonce 不同）'
    assert h1['Authorization'] == h2['Authorization'] == 'Bearer tok'


class _FakeSession:
    def __init__(self, request_fn):
        self._request_fn = request_fn

    def request(self, method, url, data=None, headers=None, timeout=None):
        return self._request_fn(method, url, data=data, headers=headers, timeout=timeout)


def test_invoke_skill_429_exhausts_retries(monkeypatch):
    """持续 429 耗尽重试后抛 _RateLimited，不伪装成 401。"""
    calls = []

    def fake_request(method, url, data=None, headers=None, timeout=None):
        calls.append(1)
        return _FakeResponse(429, {'detail': 'slow down'})

    monkeypatch.setattr(ttskill, '_request_session', lambda: _FakeSession(fake_request))
    monkeypatch.setattr(ttskill, '_RATE_LIMIT_BACKOFF_SECONDS', 0)
    monkeypatch.setattr(ttskill.logger, 'warning', lambda *a, **k: None)
    try:
        ttskill.invoke_skill(
            'tok',
            'ses_1',
            ttskill.generate_device_key()['device_private_key_pem'],
            skill_id='TRADE_QUERY',
            skill_version='1.1.0',
            action='trade_detail',
        )
    except ttskill._RateLimited:
        assert len(calls) == ttskill._RATE_LIMIT_MAX_RETRIES
    else:
        raise AssertionError('持续 429 应抛 _RateLimited')


def test_throttle_enforces_min_interval(monkeypatch):
    """主动限速：连续两次 _throttle 至少间隔 _MIN_REQUEST_INTERVAL（用假时钟，不等真实时间）。"""
    clock = {'now': 100.0}
    sleeps = []
    monkeypatch.setattr(ttskill.time, 'monotonic', lambda: clock['now'])
    monkeypatch.setattr(ttskill.time, 'sleep', lambda d: (sleeps.append(d), clock.__setitem__('now', clock['now'] + d)))
    monkeypatch.setattr(ttskill, '_MIN_REQUEST_INTERVAL', 2.1)
    # 重置全局状态，隔离其它用例
    monkeypatch.setattr(ttskill, '_last_request_at', 0.0)
    ttskill._throttle()
    clock['now'] += 0.1
    ttskill._throttle()
    assert sleeps and sleeps[-1] >= 1.9, sleeps  # 约 2.0s 补齐到 2.1s 间隔


def test_default_throttle_below_upstream_minute_quota():
    """默认节流速率必须低于上游分钟配额（30 次/分钟，日志实测硬阈值）。

    回归 2026-12-16「异步后仍有 429/假 401」：旧值 0.6s ≈ 100 次/分钟，
    超配额 3 倍，秒级突发摊平后仍撞分钟墙。把配额约束固化成断言，防止再被调小。
    注意 autouse fixture 会把运行期常量改成 0（测试不等节流），故从源码 AST 读默认值。
    """
    import ast
    from pathlib import Path

    source = Path(ttskill.__file__).read_text(encoding='utf-8')
    tree = ast.parse(source)
    interval = None
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == '_MIN_REQUEST_INTERVAL' for t in node.targets
        ):
            interval = ast.literal_eval(node.value)
            break
    assert interval is not None, '源码中未找到 _MIN_REQUEST_INTERVAL'
    assert 60.0 / interval < 30, f'默认节流速率 {60.0 / interval:.1f} 次/分钟达到/超过上游 30/分钟配额'
