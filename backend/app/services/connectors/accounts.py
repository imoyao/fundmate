# -*- coding: utf-8 -*-
"""连接器账户发现（供 ``/connections/<provider>/accounts/`` 向导复用同一份响应形状）。

连接器通常只有一个登录账户（如天天基金扫码登录即对应唯一上游基金账户），
但仍按既有五组结构返回一组「连接器账户」，前端同步向导无需分叉。
"""

from __future__ import annotations

from typing import Any, Dict

from app.services.connectors.errors import ConnectorAuthError
from app.services.connectors.registry import get_connector
from app.services.mcp import user_credentials
from app.services.mcp.errors import McpAuthError

#: 连接器账户的统一组键（预览/建仓按 provider 分派，不依赖组键区分上游账户类型）
CONNECTOR_ACCOUNT_GROUP = 'connector'
CONNECTOR_ACCOUNT_PARAM = 'account'


def account_id_for(provider: str) -> str:
    return provider or 'primary'


def fetch_connector_accounts(provider: str, user_id: int) -> Dict[str, Any]:
    """返回与 ``sync_flow.fetch_accounts`` 同构的账户清单（未连接抛 ConnectorAuthError）。"""
    connector = get_connector(provider)
    try:
        cred = user_credentials.load_credential(user_id, provider)
    except McpAuthError as exc:
        raise ConnectorAuthError(str(exc.user_message), provider=provider) from exc
    if cred is None:
        raise ConnectorAuthError('尚未连接该服务，请先完成登录', provider=provider)
    account_id = account_id_for(provider)
    link = None
    try:
        from app.services.mcp.account_link import links_for  # noqa: PLC0415

        link = links_for(user_id, provider).get(f'{CONNECTOR_ACCOUNT_GROUP}:{account_id}')
    except Exception:  # noqa: BLE001 — 绑定信息是增强展示，读不到不影响账户发现
        link = None
    groups = [
        {
            'group': CONNECTOR_ACCOUNT_GROUP,
            'label': connector.name,
            'param': CONNECTOR_ACCOUNT_PARAM,
            'accounts': [
                {
                    'id': account_id,
                    'name': connector.name,
                    'lastSyncTime': None,
                    'link': link,
                }
            ],
        }
    ]
    return {'provider': provider, 'groups': groups}
