# -*- coding: utf-8 -*-
"""相关性模块的「对端候选装载」与 QDII 标记（从 ``pro_allocation`` 拆出）。

拆出的原因只是 ``scripts/guard_service_size.py`` 的体量闸门：``pro_allocation.py`` 已在
存量基线里**只许降不许涨**（2026-12-26 加 QDII 标记时触发），故把两个与「算相关性」
无关的职责移到这里——一个负责「找谁跟它比」，一个负责「给 peer 打 QDII 标签」。
计算本身仍在 ``analytics/correlation.py``，本模块不新增口径。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from loguru import logger
from sqlalchemy.orm import Session

from app.core.symbol_utils import symbol_identity
from app.domains.positions.models import Position
from app.domains.watchlist.models import WatchlistItem


def mark_qdii_peers(ranked: List[Dict[str, Any]], db: Session) -> None:
    """给每只 peer 打 ``is_qdii``（QDII / 海外市场）——「不同市场相关性天然偏低」的说明。

    判定走全仓唯一真相源 ``qdii_classifier``，两个来源取或：

    1. ``funds`` 官方简称（``resolve_qdii_fund_types``，单次查询）；
    2. 页面**实际显示**的标的名称——实测 513130 在 ``funds.name`` 里叫
       「恒生科技ETF华泰柏瑞」（不含 QDII），而前端显示的是
       「华泰柏瑞南方东英恒生科技指数ETF(QDII)」，只看 1 会漏标。

    只查基金/ETF：股票/债券不参与（避免股票代码被归一化后撞到同名基金代码）。
    标记失败一律按非 QDII 处理——缺一个 Tag 不该拖垮相关性结论。
    """
    try:
        from app.services.common.qdii_classifier import is_qdii_symbol, resolve_qdii_fund_types
        from app.services.fund.fund_utils import normalize_fund_code

        fund_symbols = [r['symbol'] for r in ranked if (r.get('asset_type') or '') in ('fund', 'etf')]
        qdii_map = resolve_qdii_fund_types(fund_symbols, db) if fund_symbols else {}
        for item in ranked:
            if (item.get('asset_type') or '') in ('fund', 'etf'):
                item['is_qdii'] = bool(
                    qdii_map.get(normalize_fund_code(item['symbol']), False) or is_qdii_symbol(item.get('name'))
                )
            else:
                item['is_qdii'] = False
    except Exception as e:  # noqa: BLE001 - 标记缺失不该拖垮相关性结论
        logger.warning(f'QDII 标记解析失败，全部按非 QDII 处理: {e}')
        for item in ranked:
            item['is_qdii'] = False


def identity(symbol: str, asset_type: Optional[str]) -> str:
    """标的身份键——与 Position.symbol_norm 同一算法（见 models._fill_position_symbol_norm）。"""
    return (symbol_identity(symbol, asset_type) or '').strip()


def load_peer_candidates(db: Session, family_id: int, base_identity: str) -> List[Dict[str, Any]]:
    """家庭其余持仓 ∪ 自选（按 symbol_norm 去重，排除 base 自身）。

    - 持仓：``ownership_status='active'``（与 dividend_service._load_holdings 同口径，
      已清仓/挂起的行不进相关性）；
    - 自选：``watchlist`` 全量（HOLDING / WATCHING 都算——观察中的标的同样要回答
      「它跟我已有的东西会不会一起涨跌」）；
    - 同一身份既持仓又自选 ⇒ 合并成一条，两个来源标记都为真；
    - 基金经理无历史收益序列数据源，自选里的 manager 行直接排除（不制造必然跳过的噪声）。
    """
    seen: Dict[str, Dict[str, Any]] = {}
    rows = db.query(Position).filter(Position.family_id == family_id, Position.ownership_status == 'active').all()
    for p in rows:
        ident = (p.symbol_norm or '').strip() or identity(p.symbol, p.asset_type)
        if not ident or ident == base_identity:
            continue  # 空身份（脏行）与自己都不参与
        if ident in seen:
            continue  # 同一只基金的多账户行只保留一条
        seen[ident] = {
            'symbol': p.symbol,
            'name': p.name,
            'asset_type': p.asset_type,
            'is_holding': True,
            'is_watchlisted': False,
        }

    items = db.query(WatchlistItem).filter(WatchlistItem.family_id == family_id).order_by(WatchlistItem.id.asc()).all()
    for item in items:
        ident = identity(item.symbol, item.asset_type)
        if not ident or ident == base_identity:
            continue
        if ident in seen:
            seen[ident]['is_watchlisted'] = True
            continue
        if (item.asset_type or '').strip().lower() == 'manager':
            continue
        seen[ident] = {
            'symbol': item.symbol,
            'name': item.name,
            'asset_type': item.asset_type,
            'is_holding': False,
            'is_watchlisted': True,
        }
    return list(seen.values())
