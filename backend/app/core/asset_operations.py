# -*- coding: utf-8 -*-
"""资产操作类型注册表（M29 / P1）。

单一真相源：按资产类别声明「支持哪些操作、怎么推导、产出什么流水、识别判据是什么」。
导入别名、手动记账入口、自动识别与前端下发都消费本模块，禁止再维护并列的操作数组
（设计见 docs/working-notes/asset-operation-taxonomy-2026-12-31.md）。

本模块是纯逻辑 + 纯函数：不碰 DB、不依赖 ORM，便于被 core / services / domains 任意引用。
声明数据（OperationSpec 与 SPECS）见 core/operation_specs.py。
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Any, Dict, Optional, Tuple

from app.core.operation_specs import ASSET_CLASSES, OperationSpec
from app.core.operation_specs import SPECS as _SPECS

#: 操作来源。导入/手动/自动识别三选一；NULL = 存量未标注。
ORIGINS: Tuple[str, ...] = ('manual', 'import', 'auto_detect')

#: 操作状态流：
#: 自动高置信入账 / 人工确认 / 待核对（未入账） / 判不是 / 已撤销。
STATUSES: Tuple[str, ...] = ('auto_applied', 'confirmed', 'pending_review', 'rejected', 'reversed')

#: code → OperationSpec
OPERATIONS: Dict[str, OperationSpec] = {spec.code: spec for spec in _SPECS}


def get_operation(code: Optional[str]) -> Optional[OperationSpec]:
    return OPERATIONS.get(str(code or ''))


def list_operations(*, asset_class: Optional[str] = None) -> Tuple[OperationSpec, ...]:
    """按资产类别过滤；未知 asset_class 返回空（调用方自行决定 400 / 空表）。"""
    if not asset_class:
        return _SPECS
    return tuple(spec for spec in _SPECS if asset_class in spec.asset_classes)


def validate_operation_fields(
    code: Optional[str] = None,
    origin: Optional[str] = None,
    status: Optional[str] = None,
) -> None:
    """写库前的统一值域校验；None 合法（存量未标注行）。"""
    if code is not None and code not in OPERATIONS:
        raise ValueError(f'未知 operation_code={code!r}；必须来自 asset_operations.OPERATIONS')
    if origin is not None and origin not in ORIGINS:
        raise ValueError(f'非法 operation_origin={origin!r}，必须是 {ORIGINS}')
    if status is not None and status not in STATUSES:
        raise ValueError(f'非法 operation_status={status!r}，必须是 {STATUSES}')


def stamp_operation_defaults(kwargs: Dict[str, Any]) -> Dict[str, Any]:
    """为新建流水补齐最小操作标注（就地修改并返回）。

    P1 只管「普通 buy/sell 等有最小标注」，不猜特殊业务识别：
    - `operation_code` 默认取 `txn_type`（必须在注册表内，否则留空不编造）；
    - `operation_origin` 默认：`source == 'manual'` 或空 → manual；其余来源视为 import；
      自动识别路径必须显式传 `auto_detect`（P2 起）。
    - `operation_status` 默认 `confirmed`（用户确认过的导入/手动），自动入账显式传
      `auto_applied`，待核对/拒绝/撤销由对应流程显式写。
    """
    if not kwargs.get('operation_code'):
        txn_type = kwargs.get('txn_type')
        kwargs['operation_code'] = txn_type if txn_type in OPERATIONS else None
    if not kwargs.get('operation_origin'):
        source = kwargs.get('source')
        if source not in (None, '', 'manual'):
            kwargs['operation_origin'] = 'import'
        elif kwargs.get('import_hash'):
            kwargs['operation_origin'] = 'import'
        else:
            kwargs['operation_origin'] = 'manual'
    if not kwargs.get('operation_status'):
        kwargs['operation_status'] = 'confirmed'
    validate_operation_fields(
        kwargs.get('operation_code'),
        kwargs.get('operation_origin'),
        kwargs.get('operation_status'),
    )
    return kwargs


def build_payload(*, asset_class: Optional[str] = None) -> Dict[str, Any]:
    """只读下发 / 调试用的注册表载荷（结构稳定、可 JSON 序列化）。"""
    return {
        'origins': list(ORIGINS),
        'statuses': list(STATUSES),
        'asset_classes': list(ASSET_CLASSES),
        'operations': [asdict(spec) for spec in list_operations(asset_class=asset_class)],
    }


__all__ = [
    'ASSET_CLASSES',
    'OPERATIONS',
    'ORIGINS',
    'STATUSES',
    'OperationSpec',
    'build_payload',
    'get_operation',
    'list_operations',
    'stamp_operation_defaults',
    'validate_operation_fields',
]
