# -*- coding: utf-8 -*-
"""清仓周期的逐笔（legs）拼装：把一条流水 + 配对结果翻译成前端直出的元/ISO 结构。

WHY 单独成文件
    与 `cleared_cycle_pnl.py` 同因：`cleared_cycles.py` 被
    `scripts/guard_service_size.py` 的 BASELINE 钉死（lines / max_func / max_cc
    只减不增），而补手续费要往配对与逐笔两处加逻辑。本仓对该文件已有三次同因
    拆分（`cleared_cycle_ledgers.py` / `post_clear.py` / `unrealized_losses.py`），
    本次沿用同一范式：钱怎么算在 `cleared_cycle_pnl.py`，逐笔怎么拼装在这里，
    周期状态与口径说明仍留在 `cleared_cycles.py`（唯一真相源不变）。

两条纪律（口径见 `cleared_cycles` 模块 docstring 与 decisions D191）：

1. **逐笔盈亏不只是 `amount − cost`**：还要减本笔卖出费、减按份额摊入的买入费，
   与周期级共用 `settle_pnl_cents`——否则「逐笔之和 = 周期盈亏」这条恒等式一破，
   用户按逐笔对账就会差出一个手续费总额。
2. **逐笔 `pnl_pct` 的分母是这一笔的配对成本（含买入费），不是整轮峰值本金**：
   逐笔回答的是「这笔卖得赚不赚」，不是「这轮占用了多少本金」。
"""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, Optional

from app.core.money import Money
from app.services.analytics.cleared_cycle_pnl import settle_pnl_cents

_CENTS_PER_YUAN = 100


def yuan(cents: Optional[int]) -> Optional[float]:
    """分 → 元（round 2）。None 原样透传：`None` 是「算不出」，不是 0。"""
    if cents is None:
        return None
    return round(cents / _CENTS_PER_YUAN, 2)


def price_yuan(txn: Any, shares_units: int, amount_cents: int) -> Optional[float]:
    """成交单价（元/份）：优先流水 `price` 列（0.0001 元），缺失时由金额 ÷ 份额反算。

    为什么不能只用 `amount / quantity`：份额是 0.0001 份整数、金额是分，两次整除会
    把 2.000 元算成 1.99；`price` 列本身就是成交价快照，更准。但导入流水里 `price`
    常为 0，此时反算好过留空——**反算值标注来源由前端决定**，这里只保证不返回 0
    冒充「免费成交」。

    `shares_units` 是库里的最小单位（0.0001 份），反算前必须换成份，否则价差一万倍。
    """
    raw = getattr(txn, 'price', None)
    if raw:
        return round(int(raw) / 10000, 4)
    shares = Money.min_unit_to_shares(shares_units)
    if shares > 0 and amount_cents:
        return round(amount_cents / _CENTS_PER_YUAN / shares, 4)
    return None


def append_buy_leg(cycle: Dict[str, Any], txn: Any, d: Optional[date], shares: int, amount_cents: int) -> None:
    """记一笔买入 leg：轮内第 1 笔叫「建仓」，之后叫「加仓」。

    判定用**自增后**的 `buy_count`（调用方先 `+= 1` 再调本函数），故第 1 笔恒为 1。
    """
    cycle['legs'].append(
        {
            'txn_id': getattr(txn, 'id', None),
            'date': d.isoformat() if d else None,
            'txn_type': 'buy',
            'op': '建仓' if cycle['buy_count'] == 1 else '加仓',
            # 品类快照：前端按它决定价格小数位（基金 4 位 / 股票 2 位），
            # 不能从 symbol 形态猜——场内 ETF 与股票长得一样但位数不同
            'asset_type': getattr(txn, 'asset_type', None),
            'shares': Money.min_unit_to_shares(shares),
            'price': price_yuan(txn, shares, amount_cents),
            'amount': yuan(amount_cents),
            'fee': yuan(int(getattr(txn, 'fee', None) or 0)),
            'matched_cost': None,
            'realized_pnl': None,
            'pnl_pct': None,
            'is_final': False,
        }
    )


def append_sell_leg(
    cycle: Dict[str, Any],
    txn: Any,
    d: Optional[date],
    shares: int,
    amount_cents: int,
    matched_shares: int,
    matched_cost_cents: int,
    matched_buy_fee_cents: int,
    *,
    is_final: bool,
) -> None:
    """记一笔卖出 leg：份额归零叫「清仓」，否则叫「减仓」。

    **该笔盈亏只在全额配对时给数**：`matched_shares < shares`（先卖后买 / 导入缺
    买入流水）或批次无成本时，这一笔的盈亏算不出来 → `None`，前端显示 `--`。
    这与周期级 `pnl_known` 同一条纪律（不编造成本），只是粒度落到笔上。

    恒等式：非 partial 周期里 `sum(legs.realized_pnl) == cycle.realized_pnl`。
    不成立就说明两处摊销口径漂了，是 bug 而不是取整误差——2026-12-22 补手续费
    （D191）正是靠它校验：两侧都走 `settle_pnl_cents`，单边漏减就会当场破。
    """
    fee_cents = int(getattr(txn, 'fee', None) or 0)
    # 展示口径的「配对成本」含摊入的买入费：用户拿它与交割单核，差额只剩卖出费
    cost_basis = matched_cost_cents + matched_buy_fee_cents
    known = matched_shares >= shares and matched_cost_cents > 0
    pnl_cents = settle_pnl_cents(amount_cents, fee_cents, matched_cost_cents, matched_buy_fee_cents) if known else None
    cycle['legs'].append(
        {
            'txn_id': getattr(txn, 'id', None),
            'date': d.isoformat() if d else None,
            'txn_type': 'sell',
            'op': '清仓' if is_final else '减仓',
            'asset_type': getattr(txn, 'asset_type', None),
            'shares': Money.min_unit_to_shares(shares),
            'price': price_yuan(txn, shares, amount_cents),
            'amount': yuan(amount_cents),
            'fee': yuan(fee_cents),
            'matched_cost': yuan(cost_basis) if known else None,
            'realized_pnl': yuan(pnl_cents),
            'pnl_pct': (round(pnl_cents / cost_basis * 100, 2) if pnl_cents is not None and cost_basis > 0 else None),
            'is_final': is_final,
        }
    )
