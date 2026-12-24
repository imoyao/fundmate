# -*- coding: utf-8 -*-
"""流水身份键的唯一入口（D193）。

WHY 单独成模块
    `symbol_identity(symbol, asset_type)` 是**纯函数**（两个入参 → 一个键），住在
    `core/symbol_utils.py`；而「从一行流水取键」还要处理「落库的 `symbol_norm` 优先」
    这条读侧规则。两者职责不同，且 `symbol_utils.py` 受 `guard_service_size` 冻结
    （只减不增），故本规则单独成文件——**不要**再把取键逻辑写回调用点。

一条规则
    先读落库派生列 `symbol_norm`（写入期由 `_fill_transaction_symbol_norm` 按
    `symbol_identity(symbol, asset_type)` 算好）→ 缺失才现算同一函数。
    见 `scripts/guard_symbol_identity_keys.py`：按 symbol 分组不许读字面量。
"""

from __future__ import annotations

from typing import Any

from app.core.symbol_utils import symbol_identity


def transaction_identity(txn: Any) -> str:
    """**流水的分组/配对身份键**——读侧唯一取键入口（D193）。

    ## 一条规则，不许再有第二套

    同一标的在库里可以有多种写法（`001937` / `SZ001937` / `sz001937`），
    但「是不是同一只」只有一个答案：**身份键**。定义与落库口径完全同源：

        symbol_norm（派生列，写入期由 `_fill_transaction_symbol_norm` 按
        `symbol_identity(symbol, asset_type)` 算好） → 缺失时现算同一函数

    所以本函数**不实现任何新规则**：它只做「先读落库值、读不到才算」，避免各调用点
    各写一份 `getattr(txn, 'symbol')` 把同一只标的劈成两条队列（`behavior` 的 FIFO
    队列、账外净额分组、分红↔扣税配对都踩过：真库 461 个身份键里 19 个存在多写法）。

    ## 为什么不是「自己拼字符串」

    venue 判定（场内 / 场外 / 无场所）与市场推断的权威实现只有
    `core/venues.venue_of_row` + `normalize_by_venue` 那一套；`symbol_identity` 是
    它唯一的出口。任何 `strip_exchange_prefix` / 前缀拼接 / `_x if y else z` 的现场
    发明都会与落库口径漂移——`SZ000638`（误加前缀的场外基金）与 `000638` 必须同一个
    键，`000638`（场外基金）与 `SZ000650`（深市股票）必须不同键，这两条只有它满足。

    ## 边界

    - 行上 `symbol` 为空（现金流水）→ 返回空串，调用方按「无标的」处理，不要塞进任何组；
    - `asset_type` 缺失时 `symbol_identity` 降级为 `NO_VENUE:{字面量}`（不猜市场，见
      `core/venues` 的 `000651` 双重身份教训）。这是已知降级，靠 `_fill_transaction_symbol_norm`
      的告警暴露，不在本函数里补救。
    """
    stored = getattr(txn, 'symbol_norm', None)
    if stored:
        return str(stored)
    return symbol_identity(getattr(txn, 'symbol', None), getattr(txn, 'asset_type', None))
