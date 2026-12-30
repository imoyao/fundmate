# -*- coding: utf-8 -*-
"""华泰柏瑞 ETF_SKILL（恒生聚源底座，v1.1.0）。

协议（2026-12-18 用个人 Key 实测，勿再猜）：
- 网关 ``https://esa.huatai-pb.com/api/v1``；
- 先用 API Key 换短期 Token：``POST /auth/token`` body={apiKey, skillId, nonce, timestamp}；
- 业务调用 ``POST /business/{api_id}:invoke`` 带 ``Authorization: Bearer {accessToken}``；
- 上游已确认无每日调用配额（2026-12-30），调用间隔 ≥3 秒；错误码见 SKILL.md §九。

能力映射（capability → api_id + 参数构造）见 :data:`API_FOR_CAPABILITY`；
参数口径以官方 references/apis/<api_id>.md 为准，这里只做透传，不臆造字段。
"""

from __future__ import annotations

import time
import uuid
from typing import Any, Dict

from app.services.etf_connectors.base import (
    EtfConnectorAuthError,
    EtfConnectorError,
    EtfDataConnector,
)

BASE_URL = 'https://esa.huatai-pb.com/api/v1'
SKILL_ID = 'htbr-etf-skill'

#: capability → (api_id, 是否原样透传 params)
API_FOR_CAPABILITY: Dict[str, str] = {
    'pcf': 'etf-pcf-data',
    'index_valuation': 'index-value-analysis',
    'earning_forecast': 'etf-earning-forecast',
    'manager_image': 'fund-manager-image',
    'manager_resolve': 'fund-manager-resolve',  # 姓名→personalCode（恒生聚源内码）
    'fund_resolve': 'fund-resolve',  # 基金代码/名称→innerCode（华泰内码）
    'dividend': 'fund-dividend-history',
    'capital_flow': 'etf-capital-flow',
    'fund_holding': 'fund-holding-detail',
    'manager_viewpoint': 'fund-manager-viewpoint',
}


class HuataiConnector(EtfDataConnector):
    provider = 'htbr'
    name = '华泰柏瑞ETF'
    base_url = BASE_URL
    token_env = 'HTBR_ETF_API_KEY'

    def __init__(self) -> None:
        self._token_cache: Dict[str, Any] = {'access': '', 'exp': 0.0}

    def auth_headers(self, token: str) -> Dict[str, str]:
        if not token:
            return {}
        return {'Authorization': f'Bearer {token}'}

    def _access_token(self, api_key: str) -> str:
        """用 API Key 换短期 Token（进程内缓存，临期刷新）。"""
        now = time.time()
        if self._token_cache['access'] and now < self._token_cache['exp'] - 120:
            return self._token_cache['access']
        payload = {
            'apiKey': api_key,
            'skillId': SKILL_ID,
            'nonce': str(uuid.uuid4()),
            'timestamp': int(now),
        }
        # 认证接口也要节流（与业务间隔共享锁），避免连打触发 429
        resp = EtfDataConnector._post(self, '/auth/token', payload, '')
        if not isinstance(resp, dict) or not resp.get('success'):
            raise EtfConnectorAuthError('华泰柏瑞ETF鉴权失败（换 token 未成功）', provider=self.provider)
        data = resp.get('data') or {}
        access = data.get('accessToken')
        if not access:
            raise EtfConnectorAuthError('华泰柏瑞ETF鉴权失败（无 accessToken）', provider=self.provider)
        self._token_cache['access'] = access
        self._token_cache['exp'] = now + int(data.get('expiresIn') or 0)
        return access

    def call(self, capability: str, params: Dict[str, Any], token: str) -> Any:
        api_id = API_FOR_CAPABILITY.get(capability)
        if not api_id:
            raise ValueError(f'华泰柏瑞ETF无能力 {capability!r} 的 api_id 映射')
        access = self._access_token(token)
        resp = self._post(f'/business/{api_id}:invoke', params, access)
        if isinstance(resp, dict) and resp.get('success'):
            return resp.get('data') or {}
        # 未放行的接口返回 404 API_NOT_FOUND，_post 已抛；这里处理业务层 success=false
        err = resp.get('error') if isinstance(resp, dict) else None
        code = str(err.get('code') or '') if isinstance(err, dict) else ''
        raise EtfConnectorError(f'华泰柏瑞ETF业务失败（{code or "unknown"}）', provider=self.provider, code=code)

    def verify(self, token: str) -> Dict[str, Any]:
        access = self._access_token(token)
        return {'provider': self.provider, 'ok': bool(access)}


__all__ = ['BASE_URL', 'API_FOR_CAPABILITY', 'HuataiConnector']
