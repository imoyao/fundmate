# -*- coding: utf-8 -*-
"""账本精灵·完整自选清单工具（账户域）。

为什么单独一个模块
------------------
``tools.py`` 被体量守卫冻结；且首页摘要工具 ``get_watchlist_home_summary``
的语义是「首页卡片最多 5 条」，不能承载「完整自选清单 / 特别关注清单」。
本工具直接复用页面列表的筛选查询 ``get_filtered_items_query``，只读、不新增口径。

口径与边界
----------
- ``total`` 是筛选后的**全量**条数；``items`` 是按 ``offset/limit`` 截取的页，
  最多 100 条。叙事必须说清 total，不得把一页当全部；
- ``favorite=true`` 对应页面的「特别关注」（watchlist.favorite），``status``
  对应 HOLDING/WATCHING；两者都缺省时才是完整自选；
- 标的行家庭共享，但持仓市值/盈亏是钱——按可见账户收窄，与首页摘要同口径。
"""

from __future__ import annotations

from typing import Callable, Dict, List, Optional, Set

from app.core.money import Money
from app.domains.watchlist.models import WatchlistItem
from app.services.ai_recognizer.tool_session import tool_session
from app.services.watchlist.watchlist_service import (
    _symbol_holding_stats,
    compute_latest_quote,
    get_filtered_items_query,
    resolve_item_display_name,
)

_MAX_ROWS = 100
_DEFAULT_ROWS = 50


def _page_int(value, default: int, minimum: int, maximum: int) -> int:
    try:
        return max(minimum, min(int(value), maximum))
    except (TypeError, ValueError):
        return default


def _visible_ids(params: dict) -> Optional[Set[int]]:
    raw = params.get('visible_ledger_ids')
    if raw is None:
        return None
    try:
        return {int(v) for v in raw}
    except (TypeError, ValueError):
        return None


def _item_row(item, db, family_id: int, visible_ids: Optional[Set[int]]) -> dict:
    """单条自选行：与首页摘要共用同一套价格 / 持仓换算，字段按需收窄。"""
    stats = _symbol_holding_stats(db, family_id, item.symbol, visible_ids)
    qty_units = stats.qty_units if stats else None
    if qty_units:
        # quantity(×10000) × price(×10000) = ×1e8，Money 换算回元（口径见 build_home_summary）
        position_value = Money.cents_to_yuan(Money.multiply_price_quantity(stats.value_raw, 1))
        cost_value = Money.cents_to_yuan(Money.multiply_price_quantity(stats.cost_raw, 1))
        holding_quantity = Money.min_unit_to_shares(qty_units)
        holding_cost_price = cost_value / holding_quantity if holding_quantity else 0.0
        holding_pnl = position_value - cost_value
        holding_pnl_percent = (holding_pnl / cost_value * 100) if cost_value else 0.0
        avg_price_units = stats.avg_price_units
    else:
        position_value = 0.0
        holding_quantity = holding_cost_price = holding_pnl = holding_pnl_percent = None
        avg_price_units = stats.avg_price_units if stats else None

    quote = compute_latest_quote(db, item.symbol)
    price_value = (
        round(quote['close'], 4) if quote else (Money.price_units_to_yuan(avg_price_units) if avg_price_units else None)
    )
    asset_type = item.asset_type.lower() if item.asset_type else None
    return {
        'symbol': item.symbol,
        'display_name': resolve_item_display_name(item, db),
        'status': item.status,
        'favorite': bool(item.favorite),
        'is_pinned': bool(item.is_pinned),
        'asset_type': asset_type,
        'current_price': price_value,
        'change_pct': quote['change_pct'] if quote else None,
        'price_as_of': quote['trade_date'].isoformat() if quote and quote['trade_date'] else None,
        'position_market_value': round(position_value, 2),
        'holding_quantity': round(holding_quantity, 4) if holding_quantity is not None else None,
        'holding_cost_price': round(holding_cost_price, 4) if holding_cost_price is not None else None,
        'holding_pnl': round(holding_pnl, 2) if holding_pnl is not None else None,
        'holding_pnl_percent': round(holding_pnl_percent, 2) if holding_pnl_percent is not None else None,
    }


def _tool_list_watchlist(params: dict) -> dict:
    """完整自选清单：按 favorite / status 过滤，分页返回，total 为筛选后总数。"""
    family_id = params.get('family_id') or 1
    favorite = bool(params.get('favorite', False))
    status = params.get('status') or None
    pinned = params.get('pinned')
    limit = _page_int(params.get('limit'), _DEFAULT_ROWS, 1, _MAX_ROWS)
    offset = _page_int(params.get('offset'), 0, 0, 10000)
    visible_ids = _visible_ids(params)

    with tool_session() as db:
        query, _ = get_filtered_items_query(
            db, family_id, status=status, favorite=favorite, symbol=None, tag_ids_str=None
        )
        if pinned is not None:
            query = query.filter(WatchlistItem.is_pinned.is_(bool(pinned)))
        # 置顶优先，其次特别关注时间倒序；fn 兜底保证分页稳定（SQLite 同值不定序）
        query = query.order_by(
            WatchlistItem.is_pinned.desc(),
            WatchlistItem.favorite_at.desc().nullslast(),
            WatchlistItem.updated_at.desc().nullslast(),
            WatchlistItem.symbol.asc(),
        )
        total = query.count()
        rows = query.offset(offset).limit(limit).all()
        items = [_item_row(item, db, family_id, visible_ids) for item in rows]

    return {
        'items': items,
        'total': total,
        'count': len(items),
        'offset': offset,
        'truncated': offset + len(items) < total,
        'filters': {'favorite': favorite, 'status': status, 'pinned': pinned},
    }


_WATCHLIST_TOOL_FUNCS: Dict[str, Callable[[dict], dict]] = {
    'list_watchlist': _tool_list_watchlist,
}

WATCHLIST_TOOLS_METADATA: List[dict] = [
    {
        'name': 'list_watchlist',
        'description': '查询**完整自选清单**（不是首页摘要）：可按 favorite=true 筛「特别关注」、'
        'status 筛持仓中/观察中、pinned 筛置顶。返回 total 是筛选后的**全量**条数，'
        'items 是按 offset/limit 截取的一页（最多 100 条）；回答「我的自选有哪些/一共多少条」'
        '「特别关注有哪些」必须用 total，不要把一页 items 当成全部。持仓市值/盈亏只统计'
        '当前账号有权查看的账户。只看首页置顶与持仓市值最大的 5 条时用 get_watchlist_home_summary',
        'parameters': {
            'type': 'object',
            'properties': {
                'family_id': {
                    'type': 'integer',
                    'description': '家庭 id（服务端自动注入，调用方无需提供）',
                },
                'favorite': {
                    'type': 'boolean',
                    'description': 'true=只看特别关注（watchlist.favorite），缺省查全部',
                },
                'status': {
                    'type': 'string',
                    'enum': ['HOLDING', 'WATCHING'],
                    'description': '按持仓状态筛选，缺省查全部',
                },
                'pinned': {
                    'type': 'boolean',
                    'description': 'true=只看置顶，false=只看非置顶，缺省查全部',
                },
                'limit': {
                    'type': 'integer',
                    'description': '本页最多返回几条，缺省 50、上限 100',
                },
                'offset': {
                    'type': 'integer',
                    'description': '本页起始位置，缺省 0',
                },
            },
        },
    },
]


def install_watchlist_tools(register: Callable[[str, Callable], None], metadata: List[dict]) -> None:
    """把完整自选工具接进 ``tools.py`` 的注册表与元数据清单。"""
    for name, func in _WATCHLIST_TOOL_FUNCS.items():
        register(name, func)
    metadata.extend(WATCHLIST_TOOLS_METADATA)


__all__ = ['WATCHLIST_TOOLS_METADATA', 'install_watchlist_tools']
