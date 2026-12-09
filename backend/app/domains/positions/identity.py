# -*- coding: utf-8 -*-
"""持仓行的**读侧身份键**：库内 `symbol_norm` 优先，缺失时按 symbol + asset_type 现算。

与 `core.symbol_utils.symbol_identity` 的分工：那个函数回答「**这一行应该落成什么身份**」
（写入侧 / 回填用，输入是原始字段）；本函数回答「**这一行在库里已经是哪个身份**」
（读侧聚合用，输入是 ORM 行）。读侧必须先信库内值——LOF / ETF 场内外两栖，
``160222`` 与 ``EXCHANGE:SZ160222`` 可能是同一只基金的两种份额，现算只会得到场外那只。
"""

from typing import Any

from app.core.symbol_utils import symbol_identity


def position_identity(position: Any) -> str:
    """持仓行的身份键：优先 `symbol_norm`，缺失时按 `symbol` + `asset_type` 现算。

    归一到 `symbol_identity` 失败时**退空串**，表示「不参与身份分组」，而不是
    「独立一只标的」——调用方（计数 / 对账分桶）各自决定怎么兜，判据不再分叉。

    此前两个调用点（`analytics.unrealized_losses` 的去重计数、`reconciliation_buckets`
    的分桶）各写一份，兜底写法虽不同但实际等价（走到 except 时 `symbol_norm` 必为空）。
    """
    norm = getattr(position, 'symbol_norm', None)
    if norm:
        return norm
    try:
        return symbol_identity(getattr(position, 'symbol', None), getattr(position, 'asset_type', None))
    except Exception:  # noqa: BLE001 — 归一失败不拦调用方，退空串表示不参与身份分组
        return ''
