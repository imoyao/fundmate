# -*- coding: utf-8 -*-
"""易方达指数直通车 Index Hub v3（官方仓库 EFundAI/index-hub-skills）。

协议（v3 catalog 原文，2026-12-18 实测连通性通过）：
- BASE ``https://www.etf.com.cn/api/etf-api-service``；
- 头 ``Authorization: Bearer {API_KEY}`` + ``X-Caller-Type: external``；
- 信封 ``{success, code('0000'), message, data}``；
- GET 接口数组参数走逗号拼接字符串，POST 走 JSON body；
- 每日 500 次配额，调用间隔 ≥3 秒。

能力 → (方法, 路径) 映射见 :data:`ROUTE_FOR_CAPABILITY`。参数原样透传，口径以官方
catalog 为准（本层不臆造字段）。三个 skill 共用一张 API Key。
"""

from __future__ import annotations

from typing import Any, Dict, Tuple

from app.services.etf_connectors.base import EtfConnectorError, EtfDataConnector

BASE_URL = 'https://www.etf.com.cn/api/etf-api-service'
CALLER_TYPE = 'external'

#: capability → (method, path)
ROUTE_FOR_CAPABILITY: Dict[str, Tuple[str, str]] = {
    'etf_advanced': ('POST', '/skill/v3/search/etf-advanced'),
    'etf_by_stock': ('POST', '/skill/v3/search/etf-by-stock'),
    'etf_detail': ('GET', '/skill/v3/etf/detail'),
    'etf_dividends': ('POST', '/skill/v3/etf/dividends'),
    'etf_holdings': ('POST', '/skill/v3/etf/holdings'),
    'index_valuation': ('GET', '/skill/v3/index/valuation'),
    'index_valuation_history': ('GET', '/skill/v3/index/valuation/history'),
    'index_dividend': ('GET', '/skill/v3/index/dividend-ratio/history'),
    'index_by_stock': ('POST', '/skill/v3/search/index-by-stock'),
    'index_detail': ('GET', '/skill/v3/index/detail'),
    'oef_detail': ('GET', '/skill/v3/oef/detail'),
    'oef_dividends': ('POST', '/skill/v3/oef/dividends'),
}


class EfundConnector(EtfDataConnector):
    provider = 'efund'
    name = '易方达指数直通车'
    base_url = BASE_URL
    token_env = 'EFUND_INDEX_HUB_API_KEY'

    def auth_headers(self, token: str) -> Dict[str, str]:
        if not token:
            return {}
        return {'Authorization': f'Bearer {token}', 'X-Caller-Type': CALLER_TYPE}

    def call(self, capability: str, params: Dict[str, Any], token: str) -> Any:
        route = ROUTE_FOR_CAPABILITY.get(capability)
        if not route:
            raise ValueError(f'易方达指数直通车无能力 {capability!r} 的路由映射')
        method, path = route
        if method == 'GET':
            resp = self._get(path, params, token)
        else:
            resp = self._post(path, params, token)
        if isinstance(resp, dict) and resp.get('success') is True:
            return resp.get('data')
        message = resp.get('message') if isinstance(resp, dict) else ''
        raise EtfConnectorError(f'易方达指数直通车业务失败（{message or "unknown"}）', provider=self.provider)

    def verify(self, token: str) -> Dict[str, Any]:
        data = self.call('etf_detail', {'fundCodes': '510300'}, token)
        return {'provider': self.provider, 'ok': data is not None}


__all__ = ['BASE_URL', 'ROUTE_FOR_CAPABILITY', 'EfundConnector']
