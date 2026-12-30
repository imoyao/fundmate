# -*- coding: utf-8 -*-
"""提醒规则的**业务键**（#3854）：把「自选条目 / 持仓 / 规则行」归一到同一个可比较的键。

身份归一（`clean` / `clean_asset_type` / `identity_of` / `canonical_identity`）的唯一实现
已上提到共享件 `services/asset/asset_identity.py`（#3855 起资产元数据也要用它；留在本包会让
共享件反向依赖家族包），这里只做**重导出**与规则专有的三个函数。

## 键 = `(symbol, market, venue, asset_type, alert_type)`

五段一律**不带 NULL**：空值落空串 `''`。原因见 `domains/watchlist/models.WatchlistAlert`
的 `@validates`：SQLite / PG 的 UNIQUE 都把 NULL 视为互不相等，留 NULL 会让
「同家庭同标的同类型只有一行」静默失效。
"""

from __future__ import annotations

from typing import Any, Optional

from app.services.asset.asset_identity import (
    canonical_identity,
    clean,
    clean_asset_type,
    identity_of,
    identity_string,
)
from app.services.watchlist.watchlist_service import normalize_for_position

__all__ = [
    'canonical_identity',
    'clean',
    'clean_asset_type',
    'holding_identity',
    'identity_of',
    'identity_string',
    'item_identity',
    'key_of',
    'rule_identity',
]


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
    """自选条目 → 标的身份四元组（存量空 market 会按 symbol 归一）。"""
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
