# -*- coding: utf-8 -*-
"""南方基金 ETFirst（etfapp.euler.southernfund.com:13000）。

协议（0.4.2 CLI 源码 etfapp/core/auth.py + utils/etfapp_backend.py 原文）：
- 登录 ``POST /etfapp/retail/auth/cli-login`` 头 ``X-Api-Key: {KEY}`` → 响应 session
  header（或 Set-Cookie）拿到 SESSION；
- 业务请求带 ``session: {SESSION}`` + 微信小程序 UA + ``X-Client-Type: cli``；
- 信封 ``{code:'00000', message, data}``；A0302/A0303=session 过期需重登；
- 本连接器每次调用现登现用（无状态，不落本地 session 文件），避免多用户串 session。

能力 → 命令路径映射见 :data:`ROUTE_FOR_CAPABILITY`。这些路径来自 CLI 的
core/index_base.py / product.py / info.py，参数沿用 CLI --json 的参数名。
"""

from __future__ import annotations

import json
from typing import Any, Dict, Tuple
from urllib import error as url_error
from urllib import request as url_request

from app.services.etf_connectors.base import (
    EtfConnectorAuthError,
    EtfConnectorError,
    EtfDataConnector,
    _throttle,
)

BASE_URL = 'https://etfapp.euler.southernfund.com:13000'
PATH_LOGIN = '/etfapp/retail/auth/cli-login'
UA = (
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) '
    'Chrome/120.0.0.0 Safari/537.36 MicroMessenger/7.0.20.1781(0x6700143B) NetType/WIFI'
)

#: capability → (method, path)
ROUTE_FOR_CAPABILITY: Dict[str, Tuple[str, str]] = {
    'index_class': ('GET', '/etfapp/retail/indexBase/clas'),
    'etf_list': ('GET', '/etfapp/retail/indexBase/list-etf'),
    'index_detail': ('GET', '/etfapp/retail/indexDetail/detail'),
    'etf_detail': ('GET', '/etfapp/retail/etfDetail/detail'),
    'oef_detail': ('GET', '/etfapp/retail/otcDetail/detail'),
    'market_heat': ('GET', '/etfapp/retail/info/market-heat'),
}


class EtfirstConnector(EtfDataConnector):
    provider = 'etfirst'
    name = '南方基金ETFirst'
    base_url = BASE_URL
    token_env = 'ETFIRST_API_KEY'

    def auth_headers(self, token: str) -> Dict[str, str]:
        # 南方是 session 机制，鉴权头在 _session() + extra_headers 里带，这里返回空
        return {}

    def _session(self, api_key: str) -> str:
        """用 API Key 换 SESSION（每次现登，避免跨用户串 session）。"""
        req = url_request.Request(
            BASE_URL + PATH_LOGIN,
            data=b'{}',
            headers={
                'Content-Type': 'application/json',
                'X-Api-Key': api_key,
                'User-Agent': UA,
                'X-Client-Type': 'cli',
            },
            method='POST',
        )
        _throttle()
        try:
            with url_request.urlopen(req, timeout=30) as resp:
                raw = resp.read().decode('utf-8', errors='replace')
                session = resp.headers.get('session') or resp.headers.get('SESSION') or ''
        except (url_error.HTTPError, url_error.URLError) as exc:
            raise EtfConnectorError(
                f'南方基金ETFirst登录失败（{type(exc).__name__}）', provider=self.provider
            ) from None
        try:
            body = json.loads(raw)
        except ValueError:
            body = {}
        code = str(body.get('code') or '') if isinstance(body, dict) else ''
        if code and code not in ('00000', '0000', '200', '0'):
            if code in ('C0100', 'C0101', 'C0102', 'C0104'):
                raise EtfConnectorAuthError(
                    f'南方基金ETFirst鉴权失败（{code}）', provider=self.provider, code=code
                )
            raise EtfConnectorError(
                f'南方基金ETFirst登录业务失败（{code}）', provider=self.provider, code=code
            )
        if not session:
            raise EtfConnectorAuthError('南方基金ETFirst未返回 session', provider=self.provider)
        return session

    def call(self, capability: str, params: Dict[str, Any], token: str) -> Any:
        route = ROUTE_FOR_CAPABILITY.get(capability)
        if not route:
            raise ValueError(f'南方基金ETFirst无能力 {capability!r} 的路由映射')
        method, path = route
        session = self._session(token)
        extra = {
            'User-Agent': UA,
            'X-Client-Type': 'cli',
            'session': session,
            'Accept': 'application/json;charset=UTF-8',
        }
        if method == 'GET':
            resp = EtfDataConnector._get(self, path, params, token, extra_headers=extra)
        else:
            resp = EtfDataConnector._post(self, path, params, token, extra_headers=extra)
        if isinstance(resp, dict):
            code = str(resp.get('code') or '')
            if code in ('A0302', 'A0303'):
                raise EtfConnectorAuthError('南方基金ETFirst session 过期', provider=self.provider, code=code)
            if code in ('00000', '0000', '200', '0'):
                return resp.get('data')
        raise EtfConnectorError('南方基金ETFirst业务失败', provider=self.provider)

    def verify(self, token: str) -> Dict[str, Any]:
        session = self._session(token)
        return {'provider': self.provider, 'ok': bool(session)}


__all__ = ['BASE_URL', 'ROUTE_FOR_CAPABILITY', 'EtfirstConnector']
