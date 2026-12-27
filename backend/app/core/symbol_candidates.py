# -*- coding: utf-8 -*-
"""读侧「候选身份键」枚举（`symbol_identity_candidates`）—— 单一实现。

## 为什么单独立模块（而不是放进 `core/symbol_utils.py`）

`symbol_utils.py` 已被 `scripts/guard_service_size.py` 冻结在基线（只减不增）。
候选枚举是**读侧**（查询「可能匹配到哪些 `symbol_norm`」）的口径，与写侧 `symbol_identity`
职责不同，单独成模块既守住基线，也把「哪些 venue 形态该尝试」收成一处——
此前 `symbol_scope` / `transaction_symbol_scope` / `price_depth` / `dangling_identity` /
`reconciliation_buckets` 各自手写循环。

## 为什么不告警

`normalize_by_venue` 的「EXCHANGE 归一失败，保留原值待人工确认」是**写入侧探针**：
它暴露真正落入错误 `symbol_norm` 的行。读侧候选枚举只是投机匹配：`MGR_*`（经理）/
投顾组合 / 指数 `CSI*` 这类**无场所实体**归一不成 EXCHANGE 是常态，
此前每次查询都刷告警（实测打开经理详情页一次 4 条：2 个大小写变体 × 持仓/流水两处）。
故这里走 `get_normalizer().normalize(..., venue=EXCHANGE)` 自行判成败，
失败**跳过**该 venue 候选（不产出虚假的 `EXCHANGE:MGR_*`）；写侧 API 零改动。

顺序固定 `默认形态 → EXCHANGE → OTC`（去重、剔空串）——
`reconciliation_buckets._row_identities` 依赖「精确形态在前、变体兜底」。
"""

from __future__ import annotations

from app.core.symbol_utils import get_normalizer, symbol_identity
from app.core.venues import EXCHANGE, OTC, venue_of_row, venue_of_symbol_form


def _exchange_identity(s: str) -> str:
    """EXCHANGE 身份键；归一化器判不出交易所时返回空串（不告警、不产出虚假候选）。"""
    normalized, _market, _asset_type = get_normalizer().normalize(s, venue=EXCHANGE)
    return f'{EXCHANGE}:{normalized}' if normalized else ''


def symbol_identity_candidates(symbol: str, asset_type: str | None = None) -> tuple[str, ...]:
    """一个 symbol 可能对应的全部身份键（候选，供查询匹配；默认形态在前、venue 变体在后）。

    与 `core.symbol_utils.symbol_identity` 的分工：后者说「这一行实际按什么身份落库」，
    归一不成要告警（写入侧误用探针）；本函数只枚举**可能**匹配到的键，归一不了是常态：

    - 无场所实体（`MGR_*` / 投顾组合 `ZH*` / 指数 `CSI*`、`CNI*`）在 EXCHANGE 下恒归一失败，
      此时**不出 EXCHANGE 候选、不告警**；OTC 与默认形态照常给出；
    - 非标的哨兵 `__CASH__` 经 `venue_of_row` 恒为 `NO_VENUE`，只出默认形态。
    """
    s = (symbol or '').strip().upper()
    if not s:
        return ()
    out: list[str] = []

    def _add(ident: str) -> None:
        if ident and ident not in out:
            out.append(ident)

    # 默认形态：先判断它会不会走 EXCHANGE；走了就自己归一（避免告警），没走才交给 symbol_identity
    default_venue = venue_of_row(s, asset_type, venue_of_symbol_form(s, asset_type))
    _add(_exchange_identity(s) if default_venue == EXCHANGE else symbol_identity(s, asset_type))

    for venue in (EXCHANGE, OTC):
        # 无场所实体（哨兵 `__CASH__` 等）显式 venue 也被 `venue_of_row` 挡回 NO_VENUE，跳过
        if venue_of_row(s, asset_type, venue) != venue:
            continue
        _add(_exchange_identity(s) if venue == EXCHANGE else symbol_identity(s, asset_type, venue))
    return tuple(out)
