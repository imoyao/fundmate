# -*- coding: utf-8 -*-
"""天天基金连接器（只读）。

一期启用能力（见 ``capabilities.py``）：``ACCOUNT_HOLDING``（对账/展示）、
``TRADE_QUERY``（全历史流水/详情，后续由 importer 适配）、``TTFUND_FAVOR_ZX``
（只读自选）。其他只读能力已声明在目录中，按 tier 后续开启；写操作能力默认禁调。

登录协议走 ``ttskill``（服务端生成设备密钥 → 会话二维码 → App 扫码确认 →
服务端轮询并签名换 token），不依赖用户本机 CLI。
"""

from __future__ import annotations

import hashlib
import json
import platform
import socket
import sys
import uuid
from datetime import datetime, timedelta
from typing import Any, Dict, Optional

from app.core.time_utils import now_shanghai
from app.services.connectors import login_sessions, ttfund_data, ttfund_holdings, ttskill
from app.services.connectors.actions import HOLDING_CAPABILITY, HoldingSnapshot, register_action
from app.services.connectors.base import ConnectorAdapter, ConnectorCapability
from app.services.connectors.capabilities import (
    CAPABILITIES,
    assert_read_only,
    capability_for,
    enabled_capabilities,
)
from app.services.connectors.errors import (
    ConnectorAuthError,
    ConnectorError,
    LoginSessionNotFound,
)
from app.services.connectors.registry import register_connector
from app.services.mcp import user_credentials
from app.services.mcp.errors import McpAuthError

CLIENT_NAME = 'fundmate-backend'
CLIENT_VERSION = '1.0.0'
_DEFAULT_EXPIRES_IN = 30 * 24 * 3600
_LOGIN_TIMEOUT_SECONDS = 600


def _machine_id() -> str:
    digest = hashlib.sha256(socket.gethostname().encode('utf-8')).hexdigest()[:16]
    return f'{platform.system().lower()}-{digest}'


def _naive_now() -> datetime:
    return now_shanghai().replace(tzinfo=None)


def _iso_or_none(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat(sep=' ') if value else None


@register_connector
class TtfundConnector(ConnectorAdapter):
    """天天基金只读连接器适配器。"""

    provider = 'ttfund'
    name = '天天基金'
    description = '天天基金账户持仓/交易流水/自选（只读）'
    auth_kind = 'cli_login'
    icon_key = 'ttfund'
    capabilities = CAPABILITIES

    # ── 登录 ──

    def start_login(self, user_id: int, *, callback_url: str = '') -> Dict[str, Any]:
        """生成设备密钥并发起上游扫码登录会话。"""
        key = ttskill.generate_device_key()
        trace_id = uuid.uuid4().hex
        now_aware = now_shanghai()
        expires_aware = now_aware + timedelta(seconds=_LOGIN_TIMEOUT_SECONDS)
        payload: Dict[str, Any] = {
            'client_name': CLIENT_NAME,
            'client_version': CLIENT_VERSION,
            'platform': sys.platform,
            'machine_name': socket.gethostname(),
            'machine_id': _machine_id(),
            'device_public_key': key['device_public_key'],
            'sign_algorithm': 'ed25519',
            'callback_payload': 'session',
            'token_exchange': 'cli_signed',
            'local_callback_timeout_seconds': str(_LOGIN_TIMEOUT_SECONDS),
            'local_callback_expires_at': expires_aware.isoformat(),
            'login_trace_id': trace_id,
        }
        if callback_url:
            payload['callback_url'] = callback_url
        upstream = ttskill.session_start(payload)
        session_id = str(upstream['session_id'])
        expires_in = int(upstream.get('expires_in') or _LOGIN_TIMEOUT_SECONDS)
        session_expires = (now_aware + timedelta(seconds=expires_in)).replace(tzinfo=None)
        login_sessions.clear_pending_sessions(user_id, self.provider)
        login_sessions.create_login_session(
            user_id,
            self.provider,
            session_id,
            {
                'device_code': str(upstream['device_code']),
                'device_private_key_pem': key['device_private_key_pem'],
                'device_public_key': key['device_public_key'],
                'login_trace_id': trace_id,
            },
            expires_at=session_expires,
        )
        verification_uri = upstream.get('verification_uri_complete') or upstream.get('qr_code_url') or ''
        return {
            'provider': self.provider,
            'session_id': session_id,
            'verification_uri_complete': verification_uri,
            'qr_code_url': upstream.get('qr_code_url') or verification_uri,
            'expires_in': expires_in,
            'expires_at': _iso_or_none(session_expires),
            'interval': int(upstream.get('interval') or 3),
            'status': 'pending',
        }

    def poll_login(self, user_id: int, session_id: str) -> Dict[str, Any]:
        """轮询登录状态；上游批准后换 token 并加密落凭据（独立短事务）。"""
        session = login_sessions.load_login_session(user_id, self.provider, session_id)
        if session is None:
            raise LoginSessionNotFound('登录会话不存在或已失效')
        if session['status'] != 'pending':
            return self._poll_result(session['status'], session)
        if login_sessions.is_expired(session):
            login_sessions.mark_login_session(session_id, 'expired')
            return self._poll_result('expired', session)
        state = session.get('state') or {}
        device_code = str(state.get('device_code') or '')
        if not device_code:
            login_sessions.mark_login_session(session_id, 'error')
            return self._poll_result('error', session)
        detail = ttskill.session_detail(session_id, device_code)
        upstream_status = str(detail.get('status') or 'pending')
        if upstream_status in ('rejected', 'expired', 'revoked'):
            login_sessions.mark_login_session(session_id, upstream_status)
            return self._poll_result(upstream_status, session)
        if upstream_status not in ('approved', 'consumed'):
            return self._poll_result('pending', session)
        token = ttskill.exchange_token(session_id, device_code, str(state.get('device_private_key_pem') or ''))
        expires_in = int(token.get('expires_in') or _DEFAULT_EXPIRES_IN)
        user_credentials.save_cli_login_credential(
            user_id,
            self.provider,
            access_token=str(token['access_token']),
            refresh_token=token.get('refresh_token'),
            device_private_key_pem=str(state.get('device_private_key_pem') or ''),
            device_public_key=str(state.get('device_public_key') or ''),
            session_id=session_id,
            account_summary=token.get('account_summary'),
            expires_in=expires_in,
        )
        login_sessions.mark_login_session(session_id, 'consumed')
        return {
            'provider': self.provider,
            'session_id': session_id,
            'status': 'connected',
            'expires_in': expires_in,
            'expires_at': _iso_or_none(_naive_now() + timedelta(seconds=expires_in)),
            'account_summary': token.get('account_summary') or {},
        }

    @staticmethod
    def _poll_result(status: str, session: Dict[str, Any]) -> Dict[str, Any]:
        return {
            'provider': 'ttfund',
            'session_id': session.get('session_id'),
            'status': status,
            'expires_at': _iso_or_none(session.get('expires_at')),
        }

    # ── 校验与调用 ──

    def verify(self, user_id: int) -> Dict[str, Any]:
        """用当前凭据调一次持仓总览，证明连接可用并返回已启用能力清单。"""
        cred = self._credential(user_id)
        body = self._invoke_with_cred(cred, 'ACCOUNT_HOLDING', 'holding_total')
        holding = body.get('holding_total_result') or {}
        caps = enabled_capabilities()
        return {
            'provider': self.provider,
            'name': self.name,
            'tool_count': len(caps),
            'tools': [{'name': cap.key, 'description': cap.summary} for cap in caps],
            'account': holding,
            'account_summary': cred.extra.get('account_summary') or {},
        }

    def invoke(
        self,
        user_id: int,
        skill_id: str,
        action: str,
        *,
        fields: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """受只读门禁保护的通用调用入口（P2 取数/解析复用）。"""
        try:
            cap = assert_read_only(skill_id)
        except KeyError:
            raise ConnectorError(f'未登记的能力 {skill_id}', provider=self.provider) from None
        except PermissionError as exc:
            raise ConnectorError(str(exc), provider=self.provider, code='forbidden') from exc
        cred = self._credential(user_id)
        return self._invoke_with_cred(cred, cap.skill_id, action, cap=cap, fields=fields)

    def invoke_analysis(
        self,
        user_id: int,
        skill_id: str,
        fields: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """给 Agent 用的只读分析能力调用入口（2026-12-16）。

        与 :meth:`invoke` 的区别：分析类 skill 在能力目录里是 ``evaluation`` 档
        （未纳入连接器一期同步），但都是 ``read_only=True`` 的公共投研能力。
        Agent 场景只做只读分析，故这里**只守 read_only 红线、放开 tier 门禁**——
        绝不碰写操作能力。凭证仍走 ``_credential(user_id)``：谁调用烧谁自己的
        天天基金配额（300/500 每日），未接入直接抛 ConnectorAuthError。
        """
        cap = capability_for(skill_id)
        if not cap.read_only:
            raise ConnectorError(f'{skill_id} 是写操作能力，Agent 禁止调用', provider=self.provider, code='forbidden')
        cred = self._credential(user_id)
        return self._invoke_with_cred(cred, cap.skill_id, 'default', cap=cap, fields=fields)

    def _credential(self, user_id: int):
        try:
            cred = user_credentials.load_credential(user_id, self.provider)
        except McpAuthError as exc:
            raise ConnectorAuthError(str(exc.user_message), provider=self.provider) from exc
        if cred is None or cred.auth_type != 'cli_login':
            raise ConnectorAuthError('尚未连接天天基金，请先扫码登录', provider=self.provider)
        extra = cred.extra or {}
        if not extra.get('device_private_key_pem') or not extra.get('session_id'):
            raise ConnectorAuthError('天天基金凭据不完整，请重新扫码登录', provider=self.provider)
        return cred

    def _invoke_with_cred(
        self,
        cred: Any,
        skill_id: str,
        action: str,
        *,
        cap: Optional[ConnectorCapability] = None,
        fields: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        if cap is None:
            cap = next((item for item in self.capabilities if item.skill_id == skill_id), None)
        version = cap.skill_version if cap else ''
        if not version:
            raise ConnectorError(f'能力 {skill_id} 缺少版本登记', provider=self.provider)
        data = ttskill.invoke_skill(
            cred.token,
            str((cred.extra or {}).get('session_id') or ''),
            str((cred.extra or {}).get('device_private_key_pem') or ''),
            skill_id=skill_id,
            skill_version=version,
            action=action,
            fields=fields,
        )
        return ttskill.unwrap_result(data)

    def fetch_holding_total(self, user_id: int) -> Dict[str, Any]:
        """账户总资产分项（对账用）。"""
        return self.invoke(user_id, 'ACCOUNT_HOLDING', 'holding_total')


@register_action('ttfund', HOLDING_CAPABILITY)
def _holding_snapshot(connector: TtfundConnector, user_id: int) -> HoldingSnapshot:
    """持仓能力执行器：拉总览+明细并归一化成统一快照契约。"""
    total_block = ttfund_data.fetch_holding_total(connector, user_id)
    raw_list = ttfund_data.fetch_holding_list(connector, user_id)
    built = ttfund_holdings.build_holding_snapshot(total_block, raw_list)
    return HoldingSnapshot(
        provider=connector.provider,
        capability=HOLDING_CAPABILITY,
        summary=built['summary'],
        items=built['items'],
        payload=built['payload'],
        reasons=built['reasons'],
    )


# 便于测试/脚本直接取原始 JSON 的辅助（不参与业务逻辑）
def describe_capabilities() -> str:
    return json.dumps(
        [{'key': c.key, 'tier': c.tier, 'read_only': c.read_only} for c in CAPABILITIES],
        ensure_ascii=False,
    )
