# -*- coding: utf-8 -*-
"""连接器域：统一「连接定义 / 认证方式 / 凭据实例」与 Skill 类连接器适配器。"""

from app.services.connectors.base import ConnectorAdapter, ConnectorCapability
from app.services.connectors.errors import (
    ConnectorAuthError,
    ConnectorError,
    ConnectorNotFound,
    LoginSessionNotFound,
)
from app.services.connectors.registry import connector_names, get_connector, is_connector

__all__ = [
    'ConnectorAdapter',
    'ConnectorCapability',
    'ConnectorError',
    'ConnectorAuthError',
    'ConnectorNotFound',
    'LoginSessionNotFound',
    'connector_names',
    'get_connector',
    'is_connector',
]
