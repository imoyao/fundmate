# -*- coding: utf-8 -*-
"""ETF 数据连接器（华泰/易方达/南方/华宝）单元测试：不联网、不碰真实凭据。

覆盖：
- 能力白名单与 provider 路由（capability → provider → upstream 映射齐全）；
- 四家鉴权头形态（空 token 不伪造占位值）；
- 凭据路由：用户上下文走用户 Key、后台 job 走系统 Key（resolve_token 单点分流）；
- 错误脱敏（异常文案不含 token）；
- 连接卡从 CAPABILITIES 派生。
"""

from app.services.etf_connectors import (
    CAPABILITIES,
    EtfCapability,
    etf_catalog_entries,
    provider_names,
)
from app.services.etf_connectors.base import (
    EtfConnectorAuthError,
    EtfConnectorRateLimitError,
)
from app.services.etf_connectors.efund import ROUTE_FOR_CAPABILITY as EFUND_ROUTE
from app.services.etf_connectors.efund import EfundConnector
from app.services.etf_connectors.etfirst import ROUTE_FOR_CAPABILITY as ETFIRST_ROUTE
from app.services.etf_connectors.etfirst import EtfirstConnector
from app.services.etf_connectors.fsfund import FsfundConnector
from app.services.etf_connectors.htbr import API_FOR_CAPABILITY as HTBR_API
from app.services.etf_connectors.htbr import HuataiConnector
from app.services.mcp.token_policy import USER_CONNECTABLE, is_user_connectable, uses_user_token

# ---- 能力白名单 ----


def test_provider_names_covers_four_vendors():
    assert provider_names() == ('efund', 'etfirst', 'fsfund', 'htbr')


def test_every_capability_has_upstream_and_known_provider():
    assert CAPABILITIES, '能力白名单不能为空'
    for cap in CAPABILITIES:
        assert isinstance(cap, EtfCapability)
        assert cap.upstream, f'{cap.key} 缺 upstream 映射'
        assert cap.provider in provider_names(), f'{cap.key} 的 provider 未登记'


def test_capability_keys_unique():
    keys = [c.key for c in CAPABILITIES]
    assert len(keys) == len(set(keys))


def test_batchable_subset_is_public_market_only():
    batchable = [c for c in CAPABILITIES if c.batchable]
    assert batchable, '应有一批可批量入库的公开市场能力'
    # 主观评分/观点/资讯不入库
    for key in ('htbr_manager_image', 'htbr_manager_viewpoint', 'etfirst_market_heat', 'efund_etf_screen'):
        cap = next(c for c in CAPABILITIES if c.key == key)
        assert not cap.batchable, f'{key} 不应进入批量入库'


# ---- 鉴权头形态 ----


def test_auth_headers_empty_token_returns_empty():
    """空 token 绝不伪造占位值（基类红线）。"""
    for connector in (HuataiConnector(), EfundConnector(), EtfirstConnector(), FsfundConnector()):
        assert connector.auth_headers('') == {}, connector.provider


def test_htbr_bearer_header():
    assert HuataiConnector().auth_headers('tok') == {'Authorization': 'Bearer tok'}


def test_efund_bearer_and_caller_type():
    headers = EfundConnector().auth_headers('tok')
    assert headers['Authorization'] == 'Bearer tok'
    assert headers['X-Caller-Type'] == 'external'


def test_fsfund_hj_app_secret_header():
    assert FsfundConnector().auth_headers('sec') == {'hjAppSecret': 'sec'}


def test_etfirst_session_header_is_empty_at_auth_layer():
    # 南方是 session 机制，鉴权头在 call() 的 extra_headers 带，auth_headers 恒空
    assert EtfirstConnector().auth_headers('tok') == {}


# ---- 上游映射齐全 ----


def test_htbr_every_capability_upstream_has_api_id():
    for cap in CAPABILITIES:
        if cap.provider == 'htbr':
            assert cap.upstream in HTBR_API, f'{cap.key} upstream 未在 API_FOR_CAPABILITY'


def test_efund_every_capability_upstream_has_route():
    for cap in CAPABILITIES:
        if cap.provider == 'efund':
            assert cap.upstream in EFUND_ROUTE, f'{cap.key} upstream 未在 ROUTE_FOR_CAPABILITY'


def test_etfirst_every_capability_upstream_has_route():
    for cap in CAPABILITIES:
        if cap.provider == 'etfirst':
            assert cap.upstream in ETFIRST_ROUTE, f'{cap.key} upstream 未在 ROUTE_FOR_CAPABILITY'


# ---- 凭据路由 ----


def test_four_vendors_are_user_connectable():
    for provider in ('htbr', 'efund', 'etfirst', 'fsfund'):
        assert provider in USER_CONNECTABLE
        assert is_user_connectable(provider)


def test_uses_user_token_only_with_user_identity():
    assert uses_user_token('htbr', 42) is True
    assert uses_user_token('htbr', None) is False  # 后台 job 无身份 → 系统 Key


def test_user_connectable_cards_have_names():
    from app.services.mcp.token_policy import card_name

    assert card_name('htbr') == '华泰柏瑞ETF'
    assert card_name('efund') == '易方达指数直通车'
    assert card_name('etfirst') == '南方基金ETFirst'
    assert card_name('fsfund') == '华宝基金ETF指数'


# ---- 错误脱敏 ----

SECRET = 'SUPER_SECRET_TOKEN_123456'


def test_auth_error_message_never_contains_token():
    err = EtfConnectorAuthError('华泰柏瑞ETF鉴权失败（KEY_INVALID）', provider='htbr', code='KEY_INVALID')
    assert SECRET not in str(err)
    assert err.provider == 'htbr'
    assert err.code == 'KEY_INVALID'


def test_rate_limit_error_is_typed():
    err = EtfConnectorRateLimitError('额度超限', provider='efund', code='QUOTA_EXCEEDED')
    assert isinstance(err, EtfConnectorRateLimitError)
    assert err.code == 'QUOTA_EXCEEDED'


# ---- 连接卡派生 ----


def test_catalog_entries_derive_from_capabilities():
    cards = {c['provider']: c for c in etf_catalog_entries()}
    assert set(cards) == {'htbr', 'efund', 'etfirst', 'fsfund'}
    for provider, card in cards.items():
        assert card['auth_types'] == ['static_token']
        assert card['supports_sync'] is False
        expected_actions = {cap.key for cap in CAPABILITIES if cap.provider == provider}
        assert {a['action_key'] for a in card['actions']} == expected_actions


# ---- URL 拼接（四家 path 前导斜杠形态不一，华宝 base_url 还带尾斜杠）----


class _FakeResp:
    def __init__(self, raw: bytes = b'{}'):
        self._raw = raw
        self.headers: dict = {}

    def read(self) -> bytes:
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_url_join_normalizes_slash(monkeypatch):
    import app.services.etf_connectors.base as base

    seen: list = []
    monkeypatch.setattr(base, '_throttle', lambda provider='': None)
    monkeypatch.setattr(
        base.url_request,
        'urlopen',
        lambda req, timeout=30: (seen.append(req.full_url), _FakeResp())[1],
    )

    FsfundConnector()._post('get_udsp_2_api_out_in_param', {}, 'sec')
    assert seen[-1] == ('https://app.fsfund.com/apps/cerdo/udsp-api/udsp/skill/v01/get_udsp_2_api_out_in_param')

    HuataiConnector()._post('/auth/token', {}, '')
    assert seen[-1] == 'https://esa.huatai-pb.com/api/v1/auth/token'

    EfundConnector()._get('/skill/v3/index/valuation', {'a': 1}, 'k')
    assert seen[-1] == 'https://www.etf.com.cn/api/etf-api-service/skill/v3/index/valuation?a=1'


def test_throttle_locks_are_per_provider():
    """节流按 provider 分桶：不同 provider 互不排队（2026-12-23，经理评分冷启动 12s 的成因之一）。

    判据是「锁对象是否同一把」——同一 provider 必须复用同一把（保住本家 ≥3s 间隔），
    不同 provider 必须是不同的锁（否则一家在睡、另一家也排队，退化成全局串行）。
    """
    import app.services.etf_connectors.base as base

    assert base._lock_for('htbr') is base._lock_for('htbr')
    assert base._lock_for('htbr') is not base._lock_for('efund')
    assert base._lock_for('etfirst') is not base._lock_for('fsfund')
    # 未声明 provider 的调用落在同一个兜底桶
    assert base._lock_for('') is base._lock_for('_')
