# -*- coding: utf-8 -*-
"""华宝基金 ETF/指数数据（UDSP 网关，Wind 底座）。

协议（官方 INSTALL.md + SKILL.md 原文，2026-12-18 实测 17 接口）：
- BASE ``https://app.fsfund.com/apps/cerdo/udsp-api/udsp/skill/v01/``；
- 头 ``hjAppSecret: {KEY}`` + ``Content-Type: application/json;charset=UTF-8``；
- **接口清单动态下发**：``POST get_udsp_2_api_out_in_param`` body=
  ``{"skill_url":"fsfund-etf-index"}`` → ``result[].PATH`` 即业务接口名；
- 业务调用 ``POST {PATH}``（PATH 拼在 BASE 后），信封 ``{code:'0000', data, message}``；
- 平台新增接口无需改代码，refresh-meta 重拉即可。

特殊能力：
- ``list_apis`` → 拉元数据接口清单（非业务 PATH）；
- ``schema`` → 取某 PATH 的入参/出参 schema（params 需带 ``path``）；
- 其余 capability 直接当作 PATH 调用（如 ``INF_FUND_INFO``）。
"""

from __future__ import annotations

from typing import Any, Dict

from app.services.etf_connectors.base import EtfConnectorError, EtfDataConnector

BASE_URL = 'https://app.fsfund.com/apps/cerdo/udsp-api/udsp/skill/v01/'
META_PATH = 'get_udsp_2_api_out_in_param'
SKILL_URL = 'fsfund-etf-index'


class FsfundConnector(EtfDataConnector):
    provider = 'fsfund'
    name = '华宝基金ETF指数'
    base_url = BASE_URL
    token_env = 'HUABAO_ETF_API_KEY'

    def auth_headers(self, token: str) -> Dict[str, str]:
        if not token:
            return {}
        return {'hjAppSecret': token}

    def _post_path(self, path: str, payload: Dict[str, Any], token: str) -> Any:
        resp = EtfDataConnector._post(self, path, payload, token)
        if isinstance(resp, dict):
            code = str(resp.get('code') or '')
            if code and code not in ('0000', '00000', '200', '0'):
                raise EtfConnectorError(
                    f'华宝基金业务失败（{code}）{str(resp.get("message") or "")[:80]}',
                    provider=self.provider,
                    code=code,
                )
            return resp.get('data')
        raise EtfConnectorError('华宝基金返回结构异常', provider=self.provider)

    def call(self, capability: str, params: Dict[str, Any], token: str) -> Any:
        if capability == 'list_apis':
            return self._post_path(META_PATH, {'skill_url': SKILL_URL}, token)
        if capability == 'schema':
            path = params.get('path')
            if not path:
                raise ValueError('schema 能力需要 params.path 指定接口名')
            meta = self._post_path(META_PATH, {'skill_url': SKILL_URL}, token)
            for row in (meta.get('result') or []) if isinstance(meta, dict) else []:
                if isinstance(row, dict) and row.get('PATH') == path:
                    return row
            raise EtfConnectorError(f'华宝基金无接口 {path!r}', provider=self.provider)
        # 其余 capability 直接当业务 PATH
        return self._post_path(capability, params, token)

    def verify(self, token: str) -> Dict[str, Any]:
        meta = self._post_path(META_PATH, {'skill_url': SKILL_URL}, token)
        rows = (meta.get('result') or []) if isinstance(meta, dict) else []
        return {'provider': self.provider, 'ok': bool(rows), 'api_count': len(rows)}


__all__ = ['BASE_URL', 'META_PATH', 'SKILL_URL', 'FsfundConnector']
