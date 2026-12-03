# -*- coding: utf-8 -*-
"""转换腿的**展示元数据**（设计 §3.4 方案 A：存储不新增 txn_type，展示新增 convert）。

为什么不在 `transactions.txn_type` 里加 `convert`：新增枚举要同步导入器、XIRR、
盈亏口径、持仓重算、对账、汇总等 8 处白名单，其中 5 处是「不报错、只是少算」——
这类缺陷最难发现（见 docs/working-notes/fund-conversion-design-2026-10-17.md §3.4）。

落库仍是 `sell` + `buy`（+ 退款 `deposit`），由 `extra.conversion.role` 标明组内角色；
读侧统一经本模块给出 `display_type` 与 `conversion` 元数据，资产流水页 / 账本 Tab /
持仓抽屉三个序列化出口都必须调用，避免同一条转换在三张表里长出三种样子。
"""

import json

CONVERT_DISPLAY_TYPE = 'convert'


def conversion_meta(txn) -> dict | None:
    """解析 ``extra.conversion``；无 / 非法 / 缺 role 一律 ``None``（不抛异常）。

    只认带 ``role`` 的对象：``extra`` 是自由 JSON 列，历史行可能出现
    ``{"conversion": true}`` 或与本功能无关的同名键，不能把它们当成转换腿。
    """
    raw = getattr(txn, 'extra', None)
    if not raw:
        return None
    try:
        payload = json.loads(raw)
    except (TypeError, ValueError):
        return None
    conversion = payload.get('conversion') if isinstance(payload, dict) else None
    if not isinstance(conversion, dict) or not conversion.get('role'):
        return None
    return conversion


def display_type_of(txn) -> str:
    """展示类型：转换腿 = ``convert``，其余 = ``txn_type``（设计 §3.4）。"""
    if conversion_meta(txn):
        return CONVERT_DISPLAY_TYPE
    return getattr(txn, 'txn_type', '') or ''


__all__ = ['CONVERT_DISPLAY_TYPE', 'conversion_meta', 'display_type_of']
