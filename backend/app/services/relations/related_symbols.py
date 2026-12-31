# -*- coding: utf-8 -*-
# Author : imoyao
# Date : 2026/10/9
# File : related_symbols.py
# app/services/relations/related_symbols.py
"""跨渠道关联标的（#1976 · 详情页关联标的区块；#2504 扩层 3/4 + A/C 份额）。

同一底层资产常在多个渠道有同义标的：指数 / 场内 ETF / 场外联接与指数基金 / 同基金其他份额 /
持股基金。``channel_links`` 存**有向**关系，本服务按「本标的品类 + 角色」双向展开，
对任一端都返回「另一侧」清单，前端无需判断方向。

## 为什么读侧要带 asset_type（#2504）

裸代码跨品类重叠（指数 000001=上证指数 vs 基金 000001=华夏成长A vs 股票 000001=平安银行）：
不知道本标的品类，就会把股票 000001 的持股基金挂到基金 000001 的详情页。
品类→关系的侧别映射与标签/角色全部收在 `services/relations/channel_link_types.py`（读侧三处共用），
本模块只做编排。**缺省 asset_type 退回旧口径**（只查 index_etf / etf_feeder），
旧调用方行为不变；新前端一律传详情页的 asset_type。

## 层 4（股票 → 持股基金）是按需取

股票端不在建链 job 里预抓全市场——详情页要时才调东财取前 20 只并写缓存，
口径、缓存与降级全在 `services/stock/stock_fund_links.py`。

## 覆盖率的诚实说明

层 1/2/3 靠**名称匹配**建立（落库口径实测：指数↔ETF 66.4%、ETF↔联接 68.3%、指数↔场外 63.8%），
股票↔持股基金只覆盖「按持股市值前 20」；故无关联时返回 ``links: []``（前端渲染 ``—``），
**不用「0 个」**，也不返回容易被读成完整性的覆盖率数字。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.services.relations.channel_link_types import build_link_dicts, candidate_rows, code_variants, select_rows
from app.services.stock.stock_fund_links import ensure_stock_fund_links

# 裸代码最大长度：ETF / 联接基金 6 位，指数可能带后缀（如 931637 / H30178），留余量到 10
MAX_BARE_CODE_LEN = 10


def build_related_symbols(db: Session, symbol: str, asset_type: Optional[str] = None) -> Dict[str, Any]:
    """查一个标的的跨渠道关联清单。

    Args:
        db: market 域会话。
        symbol: 标准化 symbol（``SH510300`` / ``SH600519``）或裸代码均可。
        asset_type: 本标的品类（``fund`` / ``etf`` / ``index`` / ``stock``）；缺省走旧口径。

    Returns:
        ``{'links': [...], 'groups': [...]}``；**无关联时 links 为空列表**（前端降级 ``—``）。
        每个 link 形状：``{code, name, link_type, label, peer_role}``。
    """
    if not any(len(v) <= MAX_BARE_CODE_LEN for v in code_variants(symbol)):
        return {'links': [], 'groups': []}
    at = (asset_type or '').strip().lower()
    if at == 'stock':
        ensure_stock_fund_links(db, symbol)
    picked = select_rows(candidate_rows(db, symbol, at), symbol, at)
    links = build_link_dicts(db, picked)
    if not links:
        return {'links': [], 'groups': []}
    return {'links': links, 'groups': _group_labels(links)}


def _group_labels(links: List[Dict[str, Any]]) -> List[str]:
    """按出现顺序去重后的分组标签（用于前端分区展示）。"""
    seen: List[str] = []
    for item in links:
        label = item['label']
        if label not in seen:
            seen.append(label)
    return seen
