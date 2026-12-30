# -*- coding: utf-8 -*-
"""**成组流水**的展示元数据：基金转换（convert）与转托管（transfer）。

共同点：存储不新增 `txn_type`，落库仍是 `sell` / `buy`（转换另有退款 `deposit`），
由 `extra.<kind>.role` 标明组内角色；读侧统一经本模块给出 `display_type` 与组信息，
资产流水页 / 账本 Tab / 持仓抽屉必须调用同一份实现，避免同一笔组在三个地方长出三种样子。

为什么不在 `transactions.txn_type` 里加 `convert` / `transfer`：新增枚举要同步导入器、
XIRR、盈亏口径、持仓重算、对账、汇总等 8 处白名单，其中 5 处是「不报错、只是少算」——
这类缺陷最难发现（见 docs/working-notes/fund-conversion-design-2026-10-17.md §3.4）。

转托管（2026-12-04）复用同一套判据：设计见
docs/working-notes/venue-transfer-lof-arbitrage-design-2026-12-04.md。
两者的区别只在语义——转换是「卖一只、买另一只」（有费用、有净值差），
转托管是「同一批份额换场所」（零现金流、成本平移），因此统计上都要从
买入/卖出桶里剔出去，否则「交易笔数 / 换手金额」会被成组流水顶高。
"""

import json

from sqlalchemy import and_, or_

from app.domains.transactions.models import Transaction

CONVERT_DISPLAY_TYPE = 'convert'
TRANSFER_DISPLAY_TYPE = 'transfer'
_CONVERSION_LEG_LIKE = '%"conversion"%'
_TRANSFER_LEG_LIKE = '%"transfer"%'


def _leg_meta(txn, key: str) -> dict | None:
    """解析 ``extra.<key>``；无 / 非法 / 缺 role 一律 ``None``（不抛异常）。

    只认带 ``role`` 的对象：``extra`` 是自由 JSON 列，历史行可能出现
    ``{"conversion": true}`` 或与某功能无关的同名键，不能把它们当成组内腿。
    """
    raw = getattr(txn, 'extra', None)
    if not raw:
        return None
    try:
        payload = json.loads(raw)
    except (TypeError, ValueError):
        return None
    leg = payload.get(key) if isinstance(payload, dict) else None
    if not isinstance(leg, dict) or not leg.get('role'):
        return None
    return leg


def conversion_meta(txn) -> dict | None:
    """解析 ``extra.conversion``（转换腿）。"""
    return _leg_meta(txn, 'conversion')


def transfer_meta(txn) -> dict | None:
    """解析 ``extra.transfer``（转托管腿）。"""
    return _leg_meta(txn, 'transfer')


def display_type_of(txn) -> str:
    """展示类型：转托管腿 = ``transfer``，转换腿 = ``convert``，其余 = ``txn_type``。

    转托管先判：两腿的 ``extra`` 只会带自己的键，先判谁不影响结果，但把「更具体
    的语义」放前面，将来加第三种组也不需要回头调顺序。
    """
    if transfer_meta(txn):
        return TRANSFER_DISPLAY_TYPE
    if conversion_meta(txn):
        return CONVERT_DISPLAY_TYPE
    return getattr(txn, 'txn_type', '') or ''


def group_fields(txn) -> dict:
    """列表行要下发的成组字段（``display_type`` + 组信息），三处序列化共用。

    收成一个 dict 是为了「加一种组只改一处」：资产流水页 / 账本 Tab / 持仓抽屉
    各自 ``**group_fields(txn)`` 展开，不会有人只加一半、让同一条组在三张表里
    长出三种样子（本仓已因「三条序列化路径各拼字典」漏过字段）。
    """
    return {
        'display_type': display_type_of(txn),
        'conversion': conversion_meta(txn),
        'transfer': transfer_meta(txn),
    }


def conversion_leg_condition():
    """转换腿判据：``extra.conversion`` 存在（与 `conversion_meta` 的解析口径一致）。

    用 ``LIKE`` 而不是 JSON 函数：``extra`` 是 Text 列，SQLite / PostgreSQL 都要能跑；
    代价是「值里恰好出现同名子串」会误命中——本列只有对应链路写这个键，
    且 ``conversion_meta`` 还会再校验 ``role``，误命中的行展示上仍是原类型。
    """
    return and_(
        Transaction.link_group_id.isnot(None),
        Transaction.extra.like(_CONVERSION_LEG_LIKE),
    )


def transfer_leg_condition():
    """转托管腿判据（与 `transfer_meta` 同口径）。"""
    return and_(
        Transaction.link_group_id.isnot(None),
        Transaction.extra.like(_TRANSFER_LEG_LIKE),
    )


def grouped_leg_condition():
    """任一种成组腿的判据——统计里「不能算作真实买卖」的那批行。"""
    return or_(conversion_leg_condition(), transfer_leg_condition())


def non_conversion_leg_condition():
    """非转换腿判据（``extra`` 为 NULL 的行也算）。

    只排转换、**不排转托管**——迁移期兼容用；「真实买卖」口径应改用
    :func:`non_grouped_leg_condition`。
    """
    return or_(
        Transaction.extra.is_(None),
        ~Transaction.extra.like(_CONVERSION_LEG_LIKE),
    )


def non_grouped_leg_condition():
    """非成组腿判据：既不是转换腿、也不是转托管腿——真实买卖 / 申赎的那批行。"""
    return or_(
        Transaction.extra.is_(None),
        and_(
            ~Transaction.extra.like(_CONVERSION_LEG_LIKE),
            ~Transaction.extra.like(_TRANSFER_LEG_LIKE),
        ),
    )


__all__ = [
    'CONVERT_DISPLAY_TYPE',
    'TRANSFER_DISPLAY_TYPE',
    'conversion_leg_condition',
    'conversion_meta',
    'display_type_of',
    'group_fields',
    'grouped_leg_condition',
    'non_conversion_leg_condition',
    'non_grouped_leg_condition',
    'transfer_leg_condition',
    'transfer_meta',
]
