# -*- coding: utf-8 -*-
"""清仓周期的盈亏结算：双边手续费与收益率分母（#3946 · D191）。

WHY 单独成文件
    `cleared_cycles.py` 被 `scripts/guard_service_size.py` 的 BASELINE 钉在
    「lines / max_func / max_cc 只减不增」，而补手续费要往配对循环里加逻辑。
    本仓对该文件已有三次同因拆分（`cleared_cycle_ledgers.py` / `post_clear.py`
    / `unrealized_losses.py`），本次沿用同一范式：本模块只放**纯粹的钱怎么算**，
    周期状态的拼装仍留在 `cleared_cycles._aggregate`，口径与状态码仍只有那一份。

两条口径（2026-12-22 与券商软件逐分对齐后定下，见 `decisions.md` D191）：

1. **盈亏扣双边手续费**：`(卖出回款 − 卖出费) − (配对买入成本 + 摊入的买入费)`。
   流水的 `amount` 是**毛额**（= 成交价 × 数量），费用单列在 `fee`、从未混进
   `amount`——全库 1194/1202 条买卖行满足 `amount == round(price * quantity / 1e6)`，
   场内 ETF / 股票、场外基金、manual / 各导入来源同一形态。故直接减不会双扣。
   （唯一例外是债券兑付：它的 `amount` 本身是净额，见
   `pnl_service.compute_redeem_realized_cents` 的推导——但兑付不进清仓轮次口径。）
   这与 D82「买入费不资本化、作为独立数字从总盈亏扣」同源：清仓轮次是当时漏掉的
   第五个总收益出口。

2. **收益率分母 = 本轮峰值净投入本金**：
   `max(Σ(买入 + 买入费) − Σ(卖出 − 卖出费))`。
   不能用「本轮全部买入额」——卖后再买回的那部分本金会被重复计入。实测
   159316 第一轮：全部买入额 25,908 元，而真实占用峰值只有 19,082.29 元，
   收益率于是算成 3.98%，券商是 5.37%（1025.66 / 19082.29 = 5.3749%）。
"""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Optional, Tuple


def match_sell(
    queue: List[Dict[str, Any]],
    sell_shares: int,
    sell_date: Optional[date],
) -> Tuple[int, int, int, int, bool]:
    """按 FIFO 消耗批次，返回 ``(匹配份额, 配对成本, 摊入买入费, 加权持有天数, 全额可算)``。

    ``queue`` 元素形态 ``{'date', 'shares', 'cost', 'fee'}``，本函数**原地修改**它
    （卖出按份额扣减批次剩余的成本与费用）。成本与费用都按份额摊销、批次剩余同步
    扣减，否则同一批次会被重复摊销（`behavior` 同款）。

    批次 ``cost <= 0`` 视为「成本不可知」（存量迁移 / 导入缺金额），返回的
    `全额可算` 为 False —— 调用方据此把盈亏退回 None，不编造成本。

    `sell_date` 为 None（缺确认日）时不计持有天数，不拿 wall clock 兜底。
    """
    matched = 0
    cost = 0
    fee = 0
    days_weighted = 0
    fully_matched = True
    while matched < sell_shares and queue:
        lot = queue[0]
        take = min(sell_shares - matched, lot['shares'])
        if lot['date'] is not None and sell_date is not None:
            days_weighted += take * max((sell_date - lot['date']).days, 0)
        if lot['shares'] > 0 and lot['cost'] > 0:
            take_cost = lot['cost'] * take // lot['shares']
            take_fee = int(lot.get('fee') or 0) * take // lot['shares']
            cost += take_cost
            fee += take_fee
            lot['cost'] -= take_cost
            lot['fee'] = int(lot.get('fee') or 0) - take_fee
        else:
            fully_matched = False
        matched += take
        lot['shares'] -= take
        if lot['shares'] == 0:
            queue.pop(0)
    return matched, cost, fee, days_weighted, fully_matched


def settle_pnl_cents(
    total_sell_cents: int,
    sell_fee_cents: int,
    matched_cost_cents: int,
    matched_buy_fee_cents: int,
) -> int:
    """盈亏（分）= (卖出回款 − 卖出费) − (配对成本 + 摊入买入费)。

    周期级（一轮全部卖出累计）与 leg 级（单笔卖出）共用本式：非 partial 周期下
    每笔 sell 都全额配对，故「逐笔累计」与「周期总额」恒等——`_append_sell_leg`
    的 docstring 把这条写成 bug 判据，不要绕过本函数各算一套。
    """
    return (int(total_sell_cents) - int(sell_fee_cents)) - (int(matched_cost_cents) + int(matched_buy_fee_cents))


def track_buy(cycle: Dict[str, Any], amount_cents: int, fee_cents: int) -> None:
    """记一笔买入对本轮「净投入本金」的影响，并抬高峰值。

    峰值只在买入后更新：卖出是收回本金，只会让净投入变小，抬不高峰值。
    """
    cycle['net_cents'] += int(amount_cents) + int(fee_cents)
    if cycle['net_cents'] > cycle['peak_net_cents']:
        cycle['peak_net_cents'] = cycle['net_cents']


def track_sell(cycle: Dict[str, Any], amount_cents: int, fee_cents: int) -> None:
    """卖出按**净回款**（回款 − 费用）收回本金。"""
    cycle['net_cents'] -= int(amount_cents) - int(fee_cents)


def cost_basis_cents(cycle: Dict[str, Any]) -> int:
    """收益率分母：峰值净投入本金；峰值非正（异常/全赠送）时回落配对成本（含买入费）。"""
    peak = int(cycle.get('peak_net_cents') or 0)
    if peak > 0:
        return peak
    return int(cycle.get('matched_cost_cents') or 0) + int(cycle.get('matched_buy_fee_cents') or 0)


def pnl_pct(realized_cents: Optional[int], cycle: Dict[str, Any]) -> Optional[float]:
    """收益率（%）= 盈亏 / 峰值净投入本金；分母 <= 0 时给 None（不产出 Infinity）。"""
    if realized_cents is None:
        return None
    base = cost_basis_cents(cycle)
    if base <= 0:
        return None
    return round(int(realized_cents) / base * 100, 2)
