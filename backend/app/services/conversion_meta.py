# -*- coding: utf-8 -*-
"""转换腿的**展示元数据**（设计 §3.4 方案 A：存储不新增 txn_type，展示新增 convert）。

为什么不在 `transactions.txn_type` 里加 `convert`：新增枚举要同步导入器、XIRR、
盈亏口径、持仓重算、对账、汇总等 8 处白名单，其中 5 处是「不报错、只是少算」——
这类缺陷最难发现（见 docs/working-notes/fund-conversion-design-2026-10-17.md §3.4）。

落库仍是 `sell` + `buy`（+ 退款 `deposit`），由 `extra.conversion.role` 标明组内角色；
读侧统一经本模块给出 `display_type` / `conversion` 与 SQL 判据，资产流水页 / 账本 Tab /
持仓抽屉必须调用同一份实现，避免同一条转换在三张表里长出三种样子。
"""

import json

from sqlalchemy import and_, or_

from app.domains.transactions.models import Transaction

CONVERT_DISPLAY_TYPE = 'convert'
_CONVERSION_LEG_LIKE = '%"conversion"%'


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


def conversion_fields(txn) -> dict:
    """列表行要下发的转换字段（``display_type`` + ``conversion``），三处序列化共用。

    收成一个 dict 是为了「加一个转换字段只改一处」：资产流水页 / 账本 Tab / 持仓抽屉
    各自 ``**conversion_fields(txn)`` 展开，不会有人只加一半、让同一条转换在三张表里
    长出三种样子（本仓已因「三条序列化路径各拼字典」漏过字段）。
    """
    return {'display_type': display_type_of(txn), 'conversion': conversion_meta(txn)}


def conversion_leg_condition():
    """转换腿判据：``extra.conversion`` 存在（与 ``conversion_meta`` 的解析口径一致）。

    用 ``LIKE`` 而不是 JSON 函数：``extra`` 是 Text 列，SQLite / PostgreSQL 都要能跑；
    代价是「值里恰好出现同名子串」会误命中——本列只有转换链路写这个键，
    且 ``conversion_meta`` 还会再校验 ``role``，误命中的行展示上仍是原类型。
    """
    return and_(
        Transaction.link_group_id.isnot(None),
        Transaction.extra.like(_CONVERSION_LEG_LIKE),
    )


def non_conversion_leg_condition():
    """非转换腿判据（``extra`` 为 NULL 的行也算）。"""
    return or_(
        Transaction.extra.is_(None),
        ~Transaction.extra.like(_CONVERSION_LEG_LIKE),
    )


__all__ = [
    'CONVERT_DISPLAY_TYPE',
    'conversion_fields',
    'conversion_leg_condition',
    'conversion_meta',
    'display_type_of',
    'non_conversion_leg_condition',
]
