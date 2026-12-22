# -*- coding: utf-8 -*-
"""策略引擎的「按标的归堆」（D193）。

为什么单独成文件：`data_provider.py` / `diagnosis.py` 都被 `guard_service_size`
冻结在「只减不增」，而按身份键分组需要多一行；新文件走 `NEW_FILE_LIMITS`。
规则本身不在这里定义——只调 `core.symbol_utils.symbol_identity` 与
`TradeRecord.symbol_key`（取数时已按 `transaction_identity` 算好）。
"""

from __future__ import annotations

from typing import Dict, Iterable, List, Mapping, Optional, Sequence

from app.core.symbol_utils import symbol_identity
from app.services.strategy_engine.behavior_profile import TradeRecord


def group_by_identity(trades: Sequence[TradeRecord]) -> Dict[str, List[TradeRecord]]:
    """按身份键分组；`symbol_key` 缺失的老记录退回字面量（不丢数据）。"""
    grouped: Dict[str, List[TradeRecord]] = {}
    for t in trades:
        grouped.setdefault(t.symbol_key or t.symbol, []).append(t)
    return grouped


def group_trades_for(
    holdings: Iterable[Mapping] | Sequence,
    trades: Sequence[TradeRecord],
) -> Dict[str, List[TradeRecord]]:
    """按**持仓的字面量**建索引的身份分组表。

    调用方（诊断）拿到的是持仓的 `symbol` 字面量，而流水可能写成别的形态；
    直接把身份分组结果按持仓身份重映射一遍，后续仍可安全地 `grouped.get(持仓symbol)`。
    """
    by_identity = group_by_identity(trades)
    out: Dict[str, List[TradeRecord]] = {}
    for h in holdings:
        # 这里**故意**用持仓字面量做索引（调用方按持仓 symbol 查表），
        # 与「同一只是不是同一只」用身份键 join —— 两者分工不同，别混。
        symbol = getattr(h, 'symbol', None)
        if not symbol:
            continue
        ident: Optional[str] = getattr(h, 'symbol_key', None) or symbol_identity(symbol, getattr(h, 'asset_type', None))
        out[symbol] = by_identity.get(ident, [])
    return out
