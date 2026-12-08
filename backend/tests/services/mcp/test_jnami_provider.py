# -*- coding: utf-8 -*-
"""金牛银行理财 provider（#3410）：注册、地址必填、公开市场归属、标准 JSON-RPC。

全部替身，不联网。真机端点与鉴权形态尚未采样（见 provider 模块 docstring），
故这里只钉「不猜」相关的判据：地址缺失必须响亮失败、鉴权头不许伪造占位值。
"""

import pytest

from app.services.mcp import get_provider, provider_names
from app.services.mcp.credentials import DataScope, token_env_name
from app.services.mcp.providers.jnami import JNAMI_MCP_URL_ENV, JnamiEndpointMissing


def test_provider_is_registered():
    """没注册 = 调用点拿不到 = 死代码（wind_fund 当年就是这么变成死代码的）。"""
    assert 'jnami' in provider_names()


def test_base_url_requires_env_instead_of_guessing(monkeypatch):
    """未配 ``JNAMI_MCP_URL`` 时当场抛错并**点名变量**。

    不许写「看起来像」的默认值（#2516）：猜错时上游回 DNS/WAF 报错，现场会去查网络与鉴权，
    而真正原因是「地址没配」。
    """
    monkeypatch.delenv(JNAMI_MCP_URL_ENV, raising=False)
    with pytest.raises(JnamiEndpointMissing, match=JNAMI_MCP_URL_ENV):
        get_provider('jnami').base_url()


def test_base_url_returns_configured_value(monkeypatch):
    monkeypatch.setenv(JNAMI_MCP_URL_ENV, 'https://open.jnami.cn/mcp/bank-product-query')
    assert get_provider('jnami').base_url() == 'https://open.jnami.cn/mcp/bank-product-query'


def test_auth_headers_never_fake_a_placeholder():
    """空 token 返回空字典：宁可少一个头让服务端明确拒绝，也不发假 key 把「没配」伪装成「配错」。"""
    provider = get_provider('jnami')
    assert provider.auth_headers('') == {}
    assert provider.auth_headers('sk-test') == {'Authorization': 'Bearer sk-test'}


def test_scope_is_public_market_for_registered_capabilities():
    """已登记能力一律公开市场（系统 Token）；未登记落到 USER_PRIVATE，不悄悄烧系统额度。"""
    provider = get_provider('jnami')
    for capability in ('product_search', 'product_detail', 'product_nav'):
        assert provider.scope_of(capability) == DataScope.PUBLIC_MARKET
    assert provider.scope_of('query_wide_daily') == DataScope.USER_PRIVATE


def test_unknown_capability_raises_keyerror_listing_known():
    """未登记能力抛 KeyError，文案带上已知能力 —— 报错要能直接指向下一步。"""
    with pytest.raises(KeyError, match='product_nav'):
        get_provider('jnami').tool_for('not_a_capability')


def test_wire_is_standard_jsonrpc():
    """本服务直连工具，没有二级网关（与 wind 的 ``market_call_tool`` 转发不同）。"""
    body = get_provider('jnami')._wire('query_product', {'reg_code': 'Z7001234ABCD'})
    assert body['method'] == 'tools/call'
    assert body['params'] == {'name': 'query_product', 'arguments': {'reg_code': 'Z7001234ABCD'}}


def test_token_env_is_registered():
    """凭据变量必须显式登记，否则 ``system_token`` 抛「未登记」而不是「未配置」。"""
    assert token_env_name('jnami') == 'JNAMI_API_KEY'


def test_capabilities_cover_the_two_entry_points():
    """能力表只登记有下游消费方的三项（产品搜索/详情共用 query_product）。"""
    assert get_provider('jnami').capabilities() == ('product_detail', 'product_nav', 'product_search')
    assert set(get_provider('jnami').read_only_tool_names()) == {'query_product', 'query_product_nav'}
