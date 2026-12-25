# -*- coding: utf-8 -*-
# Author : imoyao
# Date : 2026/12/25
# File : manager_symbol.py
# app/services/common/manager_symbol.py
"""基金经理 symbol 的权威形态与大小写兼容口径（#4060，单一实现）。

- **新生成**：链接与自选写入统一 ``MGR_<小写哈希>``，保留 ``MGR_`` 命名空间
  前缀（#1286 符号契约）；库内 ``managers.mgr_code`` 本身即 12 位小写十六进制。
- **读侧兼容**：历史大写链接、自选行、消息 deep link 均继续可用——
  :func:`manager_symbol_variants` 给出大小写两种写法供查询，
  :func:`watchlist_symbol_condition` 给出大小写不敏感的自选查重条件，
  不查库改存量，也不产生身份分裂。
"""

from __future__ import annotations

from sqlalchemy import func

from app.core.constants import MANAGER_SYMBOL_PREFIX
from app.domains.watchlist.models import WatchlistItem


def is_manager_symbol(symbol: str | None) -> bool:
    """symbol 是否带 ``MGR_`` 命名空间前缀（大小写不敏感）。"""
    code = (symbol or '').strip()
    return code[: len(MANAGER_SYMBOL_PREFIX)].upper() == MANAGER_SYMBOL_PREFIX and bool(
        code[len(MANAGER_SYMBOL_PREFIX) :]
    )


def manager_symbol(mgr_code: str | None) -> str:
    """把经理码（裸 ``mgr_code`` 或 ``MGR_<code>``）归一成 ``MGR_<小写哈希>``。"""
    code = (mgr_code or '').strip()
    if is_manager_symbol(code):
        code = code[len(MANAGER_SYMBOL_PREFIX) :]
    return f'{MANAGER_SYMBOL_PREFIX}{code.lower()}' if code else ''


def manager_symbol_variants(symbol: str) -> tuple[str, ...]:
    """返回查库用的写法变体：经理给 ``(大写, 小写权威)``，其余品类只给原值。"""
    return (symbol, manager_symbol(symbol)) if is_manager_symbol(symbol) else (symbol,)


def normalize_resolve_symbol(symbol: str | None) -> tuple[str, tuple[str, ...]]:
    """产品 resolver 的 symbol 入口归一：大写化 + 经理大小写变体；空串抛 ValueError。"""
    upper = (symbol or '').strip().upper()
    if not upper:
        raise ValueError('缺少 symbol 参数')
    return upper, manager_symbol_variants(upper)


def variant_conditions(variants: tuple[str, ...], builder):
    """按写法变体拼查询条件（持仓 / 流水共用 symbol_scope 的同一套 builder）。"""
    return [cond for v in variants for cond in builder(v)]


def watchlist_symbol_condition(symbol: str, asset_type: str | None):
    """自选查重条件：经理按大小写不敏感匹配，其余品类保持字面量。"""
    if (asset_type or '').strip().lower() == 'manager':
        return func.lower(WatchlistItem.symbol) == manager_symbol(symbol).lower()
    return WatchlistItem.symbol == symbol


def find_watchlist_duplicate(db, symbol: str, asset_type: str | None, normalized: dict, family_id: int):
    """家庭维度自选查重：经理大小写不敏感，防与历史大写行并存。"""
    return (
        db.query(WatchlistItem)
        .filter_by(market=normalized['market'], venue=normalized['venue'], family_id=family_id)
        .filter(watchlist_symbol_condition(symbol, asset_type))
        .first()
    )
