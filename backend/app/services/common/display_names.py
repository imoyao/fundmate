# -*- coding: utf-8 -*-
"""资产展示名解析的**唯一批量实现**（源 CNB #1684 二轮：提醒中心把名字显示成编码）。

## 为什么需要它
`watchlist_service.resolve_item_display_name`（快照优先 → 反查链 → symbol）是单条口径，
批量版此前只长在 `watchlist_display.batch.BatchContext` 里，且**链序手工抄了一遍**
（文件里写着「改链序必须同步改原函数，两者禁止漂移」——靠自觉）。

提醒中心 / 抽屉 / 扫描投递都要批量解析名字，却只需要**名字这一件事**：把它们塞进
`BatchContext` 会额外预取持仓聚合 / 行情 / 分组标签…（几十条查询换 4 张名字表）。
故把「链」与「预取」抽成本模块，三处共用一份：

- `BatchContext`（自选列表页）→ `NameMaps` + `resolve_by_chain`；
- `alerts.overview` / `alerts.service`（提醒中心、抽屉、扫描文案）→ `NameIndex`。

## 边界
- 预取只读四张名字表（Security / 可转债 / Fund / IndexCatalog）+ 经理 + 投顾组合，
  均为**同域单表 IN 查询**（无跨域 join，双库安全）。
- 裸码回退仍受 `looks_like_exchange_code` 形态闸门约束（#2029），指数不回退 funds（#1497）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.constants import MANAGER_SYMBOL_PREFIX
from app.core.symbol_utils import bare_code
from app.domains.funds.models import AdvisorPortfolio, Fund, Manager
from app.domains.indices.models import IndexCatalog
from app.domains.securities.models import ConvertibleBondTerm, Security
from app.domains.watchlist.models import WatchlistItem
from app.services.common.manager_symbol import is_manager_symbol, manager_symbol
from app.services.watchlist.watchlist_service import bare_code_of, looks_like_exchange_code


@dataclass
class NameMaps:
    """反查链的六张名字字典（键形态见各字段注释）。"""

    manager: dict[str, str] = field(default_factory=dict)  # 完整 symbol（MGR_xxx）
    security: dict[str, str] = field(default_factory=dict)  # 自选/持仓侧 symbol
    bond: dict[str, str] = field(default_factory=dict)
    advisor: dict[str, str] = field(default_factory=dict)
    index: dict[str, str] = field(default_factory=dict)  # 裸码
    fund: dict[str, str] = field(default_factory=dict)  # 精确码 + 场内裸码


def prefetch_security_names(db: Session, symbols: Iterable[str]) -> dict[str, str]:
    """按 securities 契约形态查名，再映射回自选/持仓侧 symbol（港股 ``HK00700`` ↔ ``00700.HK``）。"""
    from app.services.securities.hk_security_basics import to_security_code

    symbols = list(symbols)
    if not symbols:
        return {}
    keys = {s: (to_security_code(s) or s) for s in symbols}
    rows = db.query(Security.symbol, Security.name).filter(Security.symbol.in_(set(keys.values()))).all()
    by_symbol = {s: n for s, n in rows if n}
    return {s: by_symbol[key] for s, key in keys.items() if key in by_symbol}


def resolve_by_chain(maps: NameMaps, symbol: str, asset_type: Optional[str] = None) -> str:
    """展示名**反查链**（与 `watchlist_service.resolve_display_name` 逐字同序）。

    Manager → Security → 可转债 → AdvisorPortfolio → IndexCatalog(仅 index)
    / Fund(精确 + 场内形态裸码回退) → symbol 兜底。**改这里要同步单条版**。
    """
    # #4060：经理键统一为小写 `MGR_<lower>`，兼容历史大写 symbol
    canonical_mgr = manager_symbol(symbol) if is_manager_symbol(symbol) else ''
    if canonical_mgr and maps.manager.get(canonical_mgr):
        return maps.manager[canonical_mgr]
    if maps.security.get(symbol):
        return maps.security[symbol]
    if maps.bond.get(symbol):
        return maps.bond[symbol]
    if maps.advisor.get(symbol):
        return maps.advisor[symbol]
    if (asset_type or '').strip().lower() == 'index':
        idx = maps.index.get(bare_code_of(symbol))
        if idx:
            return idx
    else:
        if maps.fund.get(symbol):
            return maps.fund[symbol]
        if looks_like_exchange_code(symbol):
            bare = bare_code_of(symbol)
            if bare and bare != symbol and maps.fund.get(bare):
                return maps.fund[bare]
    return symbol


def prefetch_symbol_name_maps(db: Session, symbols: Iterable[str]) -> NameMaps:
    """四张**标的型**名字表（Security / 可转债 / Fund / IndexCatalog）——自选页预取的就是这四张。"""
    symbols = [s for s in dict.fromkeys(s for s in symbols if s)]
    maps = NameMaps()
    if not symbols:
        return maps
    maps.security = prefetch_security_names(db, symbols)
    maps.bond = {
        s: n
        for s, n in db.query(ConvertibleBondTerm.symbol, ConvertibleBondTerm.name)
        .filter(ConvertibleBondTerm.symbol.in_(symbols))
        .all()
        if n
    }

    fund_codes: set[str] = set(symbols)
    for s in symbols:
        if looks_like_exchange_code(s):
            bare = bare_code_of(s)
            if bare and bare != s:
                fund_codes.add(bare)
    maps.fund = {
        c: n for c, n in db.query(Fund.fund_code, Fund.name).filter(Fund.fund_code.in_(list(fund_codes))).all() if n
    }
    bare_codes = [b for b in (bare_code(s) for s in symbols) if b]
    if bare_codes:
        maps.index = {
            c: n
            for c, n in db.query(IndexCatalog.index_code, IndexCatalog.name)
            .filter(IndexCatalog.index_code.in_(bare_codes))
            .all()
            if n
        }
    return maps


def _fill_ref_name_maps(db: Session, symbols: list[str], maps: NameMaps) -> None:
    """两个**实体型**名字源（投顾组合 / 基金经理）——键形态与 symbol 不同，单独一段。"""
    maps.advisor = {
        c: n
        for c, n in db.query(AdvisorPortfolio.code, AdvisorPortfolio.name)
        .filter(AdvisorPortfolio.code.in_(symbols))
        .all()
        if n
    }
    mgr_codes = [manager_symbol(s)[len(MANAGER_SYMBOL_PREFIX) :] for s in symbols if is_manager_symbol(s)]
    if mgr_codes:
        for m in db.query(Manager).filter(func.lower(Manager.mgr_code).in_(mgr_codes)).all():
            if m.name:
                maps.manager[manager_symbol(m.mgr_code)] = m.name


def prefetch_name_maps(db: Session, symbols: Iterable[str]) -> NameMaps:
    """一次 IN 查齐六张名字字典（无持仓/行情/分组预取）。"""
    symbols = [s for s in dict.fromkeys(s for s in symbols if s)]
    maps = prefetch_symbol_name_maps(db, symbols)
    if symbols:
        _fill_ref_name_maps(db, symbols, maps)
    return maps


class NameIndex:
    """一批自选 / 持仓的展示名解析器：**快照优先**（#1508），缺失才走反查链。"""

    def __init__(self, db: Session, items: Iterable[WatchlistItem] = ()):
        self._maps = prefetch_name_maps(db, [getattr(i, 'symbol', '') for i in items])

    def display_name(self, item: WatchlistItem) -> str:
        snap = (getattr(item, 'name', None) or '').strip()
        if snap:
            return snap
        return resolve_by_chain(self._maps, item.symbol, item.asset_type)

    @classmethod
    def for_symbols(cls, db: Session, symbols: Iterable[str]) -> 'NameIndex':
        """只有 symbol、没有 `WatchlistItem` 时（如扫描投递）也能用。"""
        inst = cls(db)
        inst._maps = prefetch_name_maps(db, symbols)
        return inst

    def name_of(self, symbol: str, asset_type: Optional[str] = None, snapshot: Optional[str] = None) -> str:
        snap = (snapshot or '').strip()
        if snap:
            return snap
        return resolve_by_chain(self._maps, symbol, asset_type)
