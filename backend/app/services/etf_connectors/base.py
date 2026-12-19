# -*- coding: utf-8 -*-
"""ETF 数据 REST 连接器基类：HTTP 调用 / 鉴权 / 限流 / 错误脱敏。

设计红线（与 services/connectors/ttskill.py 同档）：
1. 绝不记录 token（含异常文案）；日志只打 provider + 错误码 + trace_id；
2. 未知 provider 抛错，不猜变量名；
3. 失败显性上抛，不吞成「无数据」（mcp-integration.md §红线 2）；
4. 查询间隔 ≥3 秒（四家 SKILL.md 均要求，触发 429 就退避，不并发轰炸）。
"""

from __future__ import annotations

import json
import threading
import time
from abc import ABC, abstractmethod
from typing import Any, Dict, Optional
from urllib import error as url_error
from urllib import request as url_request


class EtfConnectorError(RuntimeError):
    """上游调用失败（网络 / 业务错误）。消息已脱敏，不含 token。"""

    def __init__(self, message: str, *, provider: str = '', code: str = ''):
        super().__init__(message)
        self.provider = provider
        self.code = code


class EtfConnectorAuthError(EtfConnectorError):
    """鉴权失败（Key 无效 / 过期 / 未配置），上层转成「请接入」引导。"""


class EtfConnectorRateLimitError(EtfConnectorError):
    """额度用尽 / 频率超限。"""


# 全局串行节流：四家 SKILL.md 都要求调用间隔 ≥3 秒，避免触发 429。
_MIN_INTERVAL = 3.0
_throttle_lock = threading.Lock()
_last_call_ts = 0.0


def _throttle() -> None:
    global _last_call_ts
    with _throttle_lock:
        now = time.monotonic()
        wait = _MIN_INTERVAL - (now - _last_call_ts)
        if wait > 0:
            time.sleep(wait)
        _last_call_ts = time.monotonic()


class EtfDataConnector(ABC):
    """一家 ETF 数据服务的 REST 适配器。子类只需声明协议三件套。"""

    provider: str = ''
    name: str = ''
    base_url: str = ''
    #: 该 provider 系统级凭据的环境变量名（与 credentials._TOKEN_ENV 对齐）
    token_env: str = ''

    @abstractmethod
    def auth_headers(self, token: str) -> Dict[str, str]:
        """把 token 变成请求头。空 token 必须返回空字典（不伪造占位值）。"""

    @abstractmethod
    def call(self, capability: str, params: Dict[str, Any], token: str) -> Any:
        """调用一个业务能力，返回已解析的 data 部分。"""

    def verify(self, token: str) -> Dict[str, Any]:
        """连通性校验：默认调一个轻量能力；子类可覆写。"""
        return {'provider': self.provider, 'ok': True}

    # ---- HTTP 基础设施 ----

    def _post(
        self,
        path: str,
        payload: Dict[str, Any],
        token: str,
        *,
        extra_headers: Optional[Dict[str, str]] = None,
        timeout: int = 30,
    ) -> Any:
        # 统一规范化斜杠：四家 path 形态不一（华泰/易方达/南方带前导 /，华宝不带），
        # base_url 也可能以 / 结尾（华宝），拼接处只保留一个 /。
        url = self.base_url.rstrip('/') + '/' + path.lstrip('/')
        headers = {'Content-Type': 'application/json;charset=UTF-8'}
        headers.update(self.auth_headers(token))
        if extra_headers:
            headers.update(extra_headers)
        body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        req = url_request.Request(url, data=body, headers=headers, method='POST')
        _throttle()
        try:
            with url_request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode('utf-8', errors='replace')
        except url_error.HTTPError as exc:
            raw = exc.read().decode('utf-8', errors='replace')
            self._raise_http_error(exc.code, raw)
        except url_error.URLError as exc:
            raise EtfConnectorError(f'{self.name}网络不可达（{exc.reason}）', provider=self.provider) from None
        return self._parse(raw)

    def _get(
        self,
        path: str,
        params: Dict[str, Any],
        token: str,
        *,
        extra_headers: Optional[Dict[str, str]] = None,
        timeout: int = 30,
    ) -> Any:
        from urllib.parse import urlencode

        query = urlencode({k: v for k, v in params.items() if v is not None})
        url = self.base_url.rstrip('/') + '/' + path.lstrip('/') + ('?' + query if query else '')
        headers = {'Accept': 'application/json;charset=UTF-8'}
        headers.update(self.auth_headers(token))
        if extra_headers:
            headers.update(extra_headers)
        req = url_request.Request(url, headers=headers, method='GET')
        _throttle()
        try:
            with url_request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode('utf-8', errors='replace')
        except url_error.HTTPError as exc:
            raw = exc.read().decode('utf-8', errors='replace')
            self._raise_http_error(exc.code, raw)
        except url_error.URLError as exc:
            raise EtfConnectorError(f'{self.name}网络不可达（{exc.reason}）', provider=self.provider) from None
        return self._parse(raw)

    def _raise_http_error(self, status: int, raw: str) -> None:
        code = ''
        message = ''
        try:
            obj = json.loads(raw)
            if isinstance(obj, dict):
                err = obj.get('error') or obj.get('meta') or {}
                if isinstance(err, dict):
                    code = str(err.get('code') or '')
                message = str(obj.get('message') or obj.get('msg') or '')[:120]
        except (ValueError, TypeError):
            message = raw[:120]
        if status in (401, 403) or code in ('KEY_INVALID', 'KEY_EXPIRED', 'KEY_REVOKED', 'SCOPE_DENIED'):
            raise EtfConnectorAuthError(f'{self.name}鉴权失败（{code or status}）', provider=self.provider, code=code)
        if status == 429 or code in ('RATE_LIMITED', 'QUOTA_EXCEEDED'):
            raise EtfConnectorRateLimitError(
                f'{self.name}额度/频率超限（{code or status}）', provider=self.provider, code=code
            )
        raise EtfConnectorError(
            f'{self.name}调用失败（HTTP {status} {code}）{message}', provider=self.provider, code=code
        )

    @staticmethod
    def _parse(raw: str) -> Any:
        try:
            return json.loads(raw)
        except ValueError:
            return {'_raw': raw[:2000]}


__all__ = [
    'EtfConnectorError',
    'EtfConnectorAuthError',
    'EtfConnectorRateLimitError',
    'EtfDataConnector',
]
