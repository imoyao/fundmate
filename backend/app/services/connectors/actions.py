# -*- coding: utf-8 -*-
"""连接器只读能力执行层：能力 key → 执行器（Ports & Adapters）。

连接器适配器只负责登录/凭据/协议；具体只读能力通过 ``@register_action`` 注册，
消费方（对账等）只依赖 ``run_action`` 与规范化输出契约，不认识某一家取数函数。
新增一个只读能力 = 声明 capability + 注册执行器 + 适配器补取数，主链路按能力
key 自动发现，不再在视图/服务里写 ``if provider == ...``。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Tuple

from app.services.connectors.capabilities import assert_read_only
from app.services.connectors.errors import ConnectorError, ConnectorNotFound
from app.services.connectors.registry import get_connector

#: 账户对账依赖的能力 key（持仓快照）
HOLDING_CAPABILITY = 'ACCOUNT_HOLDING'


@dataclass(frozen=True)
class HoldingSnapshot:
    """仓位快照统一契约：不同上游归一化到这组字段后交给对账引擎。"""

    provider: str
    capability: str
    summary: Dict[str, Any]
    items: List[Dict[str, Any]]
    payload: Dict[str, Any]
    reasons: List[str] = field(default_factory=list)
    family: str = 'connector'
    #: ``quantity`` = 数量+成本可比；``market_value`` = 上游只有市值时按市值比对
    compare_dimension: str = 'market_value'


Handler = Callable[..., Any]
_ACTIONS: Dict[Tuple[str, str], Handler] = {}


def register_action(provider: str, capability: str) -> Callable[[Handler], Handler]:
    """注册某连接器的只读能力执行器（handler(connector, user_id, **kwargs)）。"""

    def decorator(handler: Handler) -> Handler:
        _ACTIONS[(provider, capability)] = handler
        return handler

    return decorator


def _registered(provider: str, capability: str) -> bool:
    try:
        get_connector(provider)  # 触发内置适配器加载；未登记会抛 ConnectorNotFound
    except ConnectorNotFound:
        return False
    return (provider, capability) in _ACTIONS


def capability_available(provider: str, capability: str) -> bool:
    """能力是否可执行：已登记且为启用的只读能力 + 有对应执行器。"""
    if not _registered(provider, capability):
        return False
    try:
        assert_read_only(capability)
    except (KeyError, PermissionError):
        return False
    return True


def supports_account_sync(provider: str) -> bool:
    """该连接器能否走账户对账（需持仓能力已启用且已注册执行器）。"""
    return capability_available(provider, HOLDING_CAPABILITY)


def run_action(provider: str, capability: str, user_id: int, **kwargs: Any) -> Any:
    """执行一个只读能力（按 provider + capability 查执行器；写操作/未启用能力拒绝）。"""
    connector = get_connector(provider)
    try:
        assert_read_only(capability)
    except KeyError:
        raise ConnectorError(f'未登记的能力 {capability}', provider=provider) from None
    except PermissionError as exc:
        raise ConnectorError(str(exc), provider=provider, code='forbidden') from exc
    handler = _ACTIONS.get((provider, capability))
    if handler is None:
        raise ConnectorError(f'{connector.name}暂不支持该能力', provider=provider, code='unsupported')
    return handler(connector, user_id, **kwargs)
