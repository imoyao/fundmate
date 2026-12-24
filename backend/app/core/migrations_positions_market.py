# -*- coding: utf-8 -*-
"""positions.market / currency 契约市场收敛（2026-12-15，HK 港股口径修复）。

## 背景

导入链路曾把持仓行的 ``market`` / ``currency`` 写死 ``CN_A``/``CNY``（写入点已修：
`orchestrator_parse._build_import_data`、`position_buy_command._create_position_row`、
`position_recompute.rebuild_position_from_txns`、`dangling_ref_settle_service`、
`orchestrator_holdings` 影子持仓，统一走 `core.markets.market_currency` 推导）。
真库 ``HK03690``（美团，港股）因此被记成 A 股人民币口径——``market='CN_A'``、
``currency='CNY'``，读侧 ``EXCHANGE_RATES.get(currency, 1.0)`` 汇率恒为 1，
市值与收益从导入那天起就没有换算过（2026-12-15 本机库实测 positions 1041/1129）。

## 口径

- 只收编 ``symbol`` 以 ``HK`` 开头的持仓行 → ``CN_HK``/``HKD``（有实证数据的形态）；
  US / CRYPTO 无存量实证，盲扫会把识别不了的脏 symbol 改坏——宁窄勿猜。
- 幂等：只更新 ``market != 'CN_HK'`` 的行，重跑零改动。
- 币种随市场推导（`core.markets.currency_for_market`），不单独判 ``currency``——
  market 修对了币种必然跟着对，两列分头判会出现「CN_HK + CNY」的中间态。
- watchlist **不在此列**：它存 normalizer 命名空间（HK 而非 CN_HK），
  是跨域键契约形态，动了会断市场侧资料 / 估值（见 `core/markets.py` docstring）。

## 汇率债（不在本卡）

静态汇率表 ``EXCHANGE_RATES``（HKD 0.92）维持现状；动态汇率源、历史汇率、
按日估值换算的设计与 #2139（多市场交易日历与时区）相邻，单独排期
（2026-12-15 拍板：本卡只修「口径写错」，不扩汇率机制）。
"""

from __future__ import annotations

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine


def migrate_positions_market_currency(engine: Engine) -> str:
    """HK 前缀持仓 → 契约市场 ``CN_HK`` + ``HKD``；幂等，返回收敛行数描述。"""
    if not inspect(engine).has_table('positions'):
        return '[SKIP] positions 表不存在'
    with engine.begin() as conn:
        result = conn.execute(
            text(
                "UPDATE positions SET market = 'CN_HK', currency = 'HKD' "
                "WHERE symbol LIKE 'HK%' AND (market IS NULL OR market <> 'CN_HK')"
            )
        )
        changed = result.rowcount or 0
    if changed:
        return f'[OK] positions 港股口径收敛: {changed} 行 → CN_HK/HKD（幂等，重跑零改动）'
    return '[OK] positions 港股口径无需收敛（0 行）'
