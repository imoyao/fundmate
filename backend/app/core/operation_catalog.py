# -*- coding: utf-8 -*-
"""操作目录（M29/P3）：按手动记账页的 ``ledger_type`` 视角给注册表做视图。

不是第二份操作表——只是对 ``core.operation_specs.SPECS`` 的过滤/分组视图，
前端据此渲染「证券账户 / 基金账户」的手动操作集，不再硬编码操作数组。

``ledger_types`` 的推导规则：
- ``buy`` / ``sell`` 归证券账户（基金账户用 fund_subscribe/fund_redeem，不出现买卖重复）；
- 场外基金语义的码（申购/赎回/定投/转换/退款/红利再投）归基金/银行账户；
- 其余按 ``asset_classes`` 推导：含 stock/bond → 证券；含 fund → 基金+银行。
"""

from __future__ import annotations

from typing import Any, Dict, Optional, Tuple

from app.core.asset_operations import OperationSpec, build_payload, list_operations

LEDGER_TYPES: Tuple[str, ...] = ('stock', 'fund', 'bank')

_STOCK_ONLY = frozenset({'buy', 'sell'})
_FUND_LEDGER_ONLY = frozenset(
    {'fund_subscribe', 'fund_redeem', 'fund_drip', 'fund_convert', 'fund_refund', 'dividend_reinvest'}
)


def ledger_types_of(spec: OperationSpec) -> Tuple[str, ...]:
    """该操作在哪些手动记账页出现（stock / fund / bank）。"""
    if spec.code in _STOCK_ONLY:
        return ('stock',)
    if spec.code in _FUND_LEDGER_ONLY:
        return ('fund', 'bank')
    kinds: list[str] = []
    if set(spec.asset_classes) & {'stock', 'bond'}:
        kinds.append('stock')
    if 'fund' in spec.asset_classes:
        kinds.extend(['fund', 'bank'])
    return tuple(dict.fromkeys(kinds))


def build_catalog_payload(
    *,
    asset_class: Optional[str] = None,
    ledger_type: Optional[str] = None,
) -> Dict[str, Any]:
    """只读下发载荷：按 asset_class / ledger_type 过滤，每条带 ``ledger_types``。"""
    payload = build_payload(asset_class=asset_class)
    operations = []
    for spec in list_operations(asset_class=asset_class):
        kinds = ledger_types_of(spec)
        if ledger_type and ledger_type not in kinds:
            continue
        item = next(op for op in payload['operations'] if op['code'] == spec.code)
        operations.append({**item, 'ledger_types': list(kinds)})
    payload['operations'] = operations
    payload['ledger_types'] = list(LEDGER_TYPES)
    return payload


__all__ = ['LEDGER_TYPES', 'build_catalog_payload', 'ledger_types_of']
