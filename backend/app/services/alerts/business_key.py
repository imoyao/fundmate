# -*- coding: utf-8 -*-
"""提醒规则的**业务键**（#3854）：把「自选条目 / 持仓 / 规则行」归一到同一个可比较的键。

## 键 = `(symbol, market, venue, asset_type, alert_type)`

五段一律**不带 NULL**：空值落空串 `''`。原因见 `domains/watchlist/models.WatchlistAlert`
的 `@validates`：SQLite / PG 的 UNIQUE 都把 NULL 视为互不相等，留 NULL 会让
「同家庭同标的同类型只有一行」静默失效。

`asset_type` 走 `core/asset_types.normalize_asset_type` 小写归一（空值落 `''`），
与 `watchlist` 写入侧同口径——否则 `STOCK` 与 `stock` 会被当成两只标的。

## 为什么单独一个模块

`service` / `scan` / `overview` / `notification_context` 四处都要用；放在任一处会让
其余三处反向依赖，而 `service` 已顶满职责（`guard_service_size` 的存在理由）。
"""

from __future__ import annotations

from typing import Any, Optional

from app.core.asset_types import normalize_asset_type
from app.services.watchlist_service import normalize_for_position

#: 业务键的展示形态（前端 `row.item.key`）：`symbol|market|venue|asset_type`
_IDENTITY_SEP = '|'


def clean(value: Optional[Any]) -> str:
    """业务键里的字符串段：None → `''`，否则 strip。"""
    if value is None:
        return ''
    return str(value).strip()


def clean_asset_type(value: Optional[Any]) -> str:
    """asset_type 段：小写归一；空值 / 未给出 → `''`（不返回 None）。"""
    text = clean(value)
    if not text:
        return ''
    return normalize_asset_type(text) or ''


def identity_of(symbol: Optional[str], market: Optional[str], venue: Optional[str], asset_type: Optional[str]) -> tuple:
    """标的身份四元组（不含 alert_type）：`(symbol, market, venue, asset_type)`。"""
    return (clean(symbol), clean(market), clean(venue), clean_asset_type(asset_type))


def canonical_identity(
    symbol: Optional[str],
    market: Optional[str],
    venue: Optional[str],
    asset_type: Optional[str],
) -> tuple:
    """把身份四元组归一到**两侧一致**的形态（#3854）。

    ## 为什么要这一步

    持仓侧的身份是**代码推出来的**（`positions` 没有 market/venue 列），而自选侧读的是
    落库值。存量自选行里有一批 `market = ''`（唯一键允许空串），若不归一，同一只标的
    在「自选」与「持仓」两侧会得到两个键，规则跨来源匹配不上——而这正是本卡要保证的
    「删了自选，持仓上配的规则还认得出这只标的」。

    规则：`market` 空而 `venue` 非空时（有交易场所却没写市场），用
    `normalize_for_position` 推一遍 market/venue；推不出来（异常形态）保持原值不猜。
    """
    identity = identity_of(symbol, market, venue, asset_type)
    symbol_part, market_part, venue_part, asset_part = identity
    if not (symbol_part and venue_part and not market_part):
        return identity
    try:
        norm = normalize_for_position(symbol_part, asset_part or None)
    except ValueError:
        return identity
    # symbol 保持**落库原值**：它是通知 `source_key` / 消息上下文的锚点，
    # 这里只补 market/venue，不改写身份锚（改写会让历史通知对不上规则）。
    return identity_of(symbol_part, norm['market'], norm['venue'], asset_part)


def key_of(
    symbol: Optional[str],
    alert_type: str,
    *,
    market: Optional[str] = None,
    venue: Optional[str] = None,
    asset_type: Optional[str] = None,
) -> tuple:
    """完整业务键（含 alert_type）；`alert_type` 由调用方保证已归一。"""
    return canonical_identity(symbol, market, venue, asset_type) + (clean(alert_type),)


def rule_identity(rule: Any) -> tuple:
    """规则 → 标的身份四元组（用于按标的聚合规则）。"""
    return canonical_identity(
        getattr(rule, 'symbol', None),
        getattr(rule, 'market', None),
        getattr(rule, 'venue', None),
        getattr(rule, 'asset_type', None),
    )


def item_identity(item: Any) -> tuple:
    """自选条目 → 标的身份四元组（存量空 market 会按 symbol 归一，见 `canonical_identity`）。"""
    return canonical_identity(
        getattr(item, 'symbol', None),
        getattr(item, 'market', None),
        getattr(item, 'venue', None),
        getattr(item, 'asset_type', None),
    )


def holding_identity(symbol: Optional[str], asset_type: Optional[str]) -> tuple:
    """持仓 → 标的身份四元组。

    `positions` 没有 `venue` 列，故走 `watchlist_service.normalize_for_position`
    （买入自动入自选用的是同一个函数）——这样「同一只标的」在自选与持仓两侧
    必然得到同一个键，家庭默认才能对它统一生效。
    """
    if not clean(symbol):
        return ('', '', '', clean_asset_type(asset_type))
    norm = normalize_for_position(clean(symbol), asset_type)
    return identity_of(norm['symbol'], norm['market'], norm['venue'], asset_type)


def identity_string(identity: tuple) -> str:
    """身份四元组的稳定字符串（前端行身份 / 日志用）。"""
    return _IDENTITY_SEP.join(clean(part) for part in identity)
