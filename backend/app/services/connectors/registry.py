# -*- coding: utf-8 -*-
"""连接器注册表（策略模式：新接一家只需注册一个 Adapter 类）。"""

from typing import Dict, Type

from app.services.connectors.base import ConnectorAdapter
from app.services.connectors.errors import ConnectorNotFound

_CONNECTORS: Dict[str, Type[ConnectorAdapter]] = {}
_BUILTINS_LOADED = False


def register_connector(cls: Type[ConnectorAdapter]) -> Type[ConnectorAdapter]:
    """装饰器注册连接器适配器（键 = ``cls.provider``）。"""
    provider = getattr(cls, 'provider', '')
    if not provider:
        raise ValueError(f'{cls.__name__} 未定义 provider，无法注册为连接器')
    _CONNECTORS[provider] = cls
    return cls


def _load_builtins() -> None:
    global _BUILTINS_LOADED
    if _BUILTINS_LOADED:
        return
    from app.services.connectors import ttfund  # noqa: F401  # 导入即注册

    _BUILTINS_LOADED = True


def connector_names() -> tuple[str, ...]:
    _load_builtins()
    return tuple(sorted(_CONNECTORS))


def is_connector(provider: str) -> bool:
    _load_builtins()
    return provider in _CONNECTORS


def get_connector(provider: str) -> ConnectorAdapter:
    """按 provider 取适配器实例（无状态，每次新建）。"""
    _load_builtins()
    cls = _CONNECTORS.get(provider)
    if cls is None:
        raise ConnectorNotFound(f'未登记的连接器：{provider}')
    return cls()
