# -*- coding: utf-8 -*-
"""资产**身份**归一的唯一实现（#3855 从 `alerts/business_key.py` 上提）。

## 为什么上提成共享件

「同一只标的在不同表里必须得到同一个键」这条口径，现在有两个消费者：
- 提醒规则（`alerts`，#3854）；
- 资产元数据（标签 / 备注 / 分组 / 特别关注，#3855）。

留在 `alerts` 里会让 `services/asset/asset_metadata.py`（共享件）反向依赖
`services.alerts`（家族包）——`guard_layer_direction` 的 R5 正是拦这个。

## 键 = `(symbol, market, venue, asset_type)`

- 四段一律**不带 NULL**：空值落空串 `''`。SQLite / PG 的 UNIQUE 都把 NULL 视为
  互不相等，留 NULL 会让「同家庭同标的只有一行」静默失效；
- **`market` 是契约市场维度**（`CN_A` / `CN_HK` / `US` / `CRYPTO`），**不是交易所**
  （`SH` / `SZ` / `BJ`）：后者是 normalizer 命名空间（存量自选表 `watchlist.market`
  仍按跨域键契约存它），归一到契约市场后再比较——同一只标的在自选（`SZ`）、持仓
  （`CN_A`）、规则（`CN_A`）三处才会得到同一个键。交易所信息由 `symbol` 前缀携带；
- `asset_type` 走 `core/asset_types.normalize_asset_type` 小写归一（空值落 `''`）；
- **`market` 空而 `venue` 非空**时按 symbol 推一遍（存量自选行里有一批 `market=''`，
  而持仓侧的身份是代码推出来的）：不归一的话同一只标的在两侧是两个键。

`symbol` 始终保持**落库原值**（不采用推出来的规范化形态）——它是通知 `source_key`
与消息上下文的锚点，改写会让历史数据对不上。
"""

from __future__ import annotations

from typing import Any, Optional

from app.core.asset_types import normalize_asset_type
from app.core.markets import to_contract_market
from app.services.watchlist.watchlist_service import normalize_for_position


def clean(value: Optional[Any]) -> str:
    """身份里的字符串段：None → `''`，否则 strip。"""
    if value is None:
        return ''
    return str(value).strip()


def clean_asset_type(value: Optional[Any]) -> str:
    """asset_type 段：小写归一；空值 / 未给出 → `''`（不返回 None）。"""
    text = clean(value)
    if not text:
        return ''
    return normalize_asset_type(text) or ''


def identity_of(
    symbol: Optional[str],
    market: Optional[str],
    venue: Optional[str],
    asset_type: Optional[str],
) -> tuple:
    """身份四元组（原样归一，不做 market 推导）。"""
    return (clean(symbol), clean(market), clean(venue), clean_asset_type(asset_type))


def canonical_identity(
    symbol: Optional[str],
    market: Optional[str],
    venue: Optional[str],
    asset_type: Optional[str],
) -> tuple:
    """两侧一致的身份四元组：`market` 规约成契约市场；`market` 空而 `venue` 非空时按 symbol 推导。

    推不出来（异常形态的 symbol / asset_type）时保持原值不猜——宁可两侧对不上，
    也不要把一只标的的身份改写成另一只。`market` 的契约化只做别名映射（`SH`/`SZ`/`BJ`
    → `CN_A`、`HK` → `CN_HK`、`CR` → `CRYPTO`），不按 symbol 前缀补空（空 venue 的
    无市场实体保持 `''`，与存量索引/资产元数据行对齐）。
    """
    identity = identity_of(symbol, market, venue, asset_type)
    symbol_part, market_part, venue_part, asset_part = identity
    if symbol_part and venue_part and not market_part:
        try:
            norm = normalize_for_position(symbol_part, asset_part or None)
        except ValueError:
            norm = None
        if norm is not None:
            market_part, venue_part = norm['market'], norm['venue']
    return identity_of(symbol_part, to_contract_market(market_part) or market_part, venue_part, asset_part)


def identity_string(identity: tuple) -> str:
    """身份四元组的稳定字符串（前端行身份 / 日志用）。"""
    return '|'.join(clean(part) for part in identity)
