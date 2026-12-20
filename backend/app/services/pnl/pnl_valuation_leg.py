# -*- coding: utf-8 -*-
"""收益日历的「收盘估值」腿：#1752（源 #2141 估值定格）回退窗口 + 估值/实际对照。

## 口径（用户 2026-12-20 拍板）

`fund_valuation_daily`（#2141）每天 15:15 / 19:15 / 21:15 定格场外基金的收盘估值。
官方净值（`daily_worth`，最早 D+1 21:30 落库）到位之前，那一天只有估值可用；
到位之后**以官方净值为准**，但**估值不能消失**——用户要能看到「估值 vs 实际」差多少。

于是行上有两个数（都是后端算的，前端不做二次盈亏计算）：

    daily_pnl      实际（官方净值优先；官方缺、估值在 ⇒ 用估值，并标 `estimated`）
    estimated_pnl  估值口径（有估值行就有，官方到位后仍在）

## 为什么回退窗口是 7 天，而不是「有估值就用」

`PRICE_FRESH_DAYS`（17）内的日期永不物化、读时恒现算（#1926）。估值回退卡在更短的
**7 天**内，是为了让估值结构上永远进不了物化快照——否则同一行的数字会在「估值行
落库 → 官方覆盖」之间变化，而选出的行已写死在快照里。窗口 < 新鲜窗 ⇒ 这个口子不存在。

7 天 ≈ 净值延迟（1~2 天）+ 一个完整周末 + 假期余量。
"""

from __future__ import annotations

import datetime as dt
from decimal import ROUND_HALF_UP, Decimal
from typing import Dict, Iterable, Optional, Set, Tuple

from sqlalchemy.orm import Session

from app.domains.funds.models import FundValuationDaily

#: 估值回退窗口（自然日）。必须 < `pnl_calendar.PRICE_FRESH_DAYS`（17），
#: 否则估值会进物化快照（见模块 docstring）。
ESTIMATE_FALLBACK_DAYS = 7

_PRICE_SCALE = Decimal('10000')
_PRICE_ONE = Decimal('1')


def _to_price_units(value) -> int:
    """元（Decimal/float/str）→ 0.0001 元整数单位（与 `pnl_calendar._to_price_units` 同尺度）。

    本叶子不 import `pnl_calendar`（后者 import 本模块），故内联一份等价实现。
    """
    if value is None:
        return 0
    scaled = value * _PRICE_SCALE if isinstance(value, Decimal) else Decimal(str(value)) * _PRICE_SCALE
    return int(scaled.quantize(_PRICE_ONE, rounding=ROUND_HALF_UP))


def estimate_window_start(today: dt.date) -> dt.date:
    """估值回退窗口的左端（含）。"""
    return today - dt.timedelta(days=ESTIMATE_FALLBACK_DAYS)


def load_estimate_navs(
    db: Session,
    codes: Iterable[str],
    start: dt.date,
    end: dt.date,
) -> Dict[str, Dict[dt.date, int]]:
    """窗口内的收盘估值定格：`{fund_code: {est_date: 0.0001 元}}`。

    空代码集直接返回 `{}`（不发查询）——热路径上每次请求都会路过。
    """
    code_list = sorted({(c or '').strip() for c in codes if (c or '').strip()})
    if not code_list or start > end:
        return {}
    rows = (
        db.query(FundValuationDaily.fund_code, FundValuationDaily.est_date, FundValuationDaily.estimated_nav)
        .filter(
            FundValuationDaily.fund_code.in_(code_list),
            FundValuationDaily.est_date >= start,
            FundValuationDaily.est_date <= end,
        )
        .all()
    )
    navs: Dict[str, Dict[dt.date, int]] = {}
    for code, est_date, estimated_nav in rows:
        if estimated_nav is None:
            continue
        navs.setdefault(code, {})[est_date] = _to_price_units(estimated_nav)
    return navs


def merge_estimates(
    fund_nav: Dict[str, Dict[dt.date, int]],
    est_navs: Dict[str, Dict[dt.date, int]],
    start: dt.date,
    end: dt.date,
) -> Set[Tuple[str, dt.date]]:
    """把窗口内的估值补进 `fund_nav`（**就地**）：只在官方净值缺该日时补。

    **官方优先**：`fund_nav[code][day]` 已有值就跳（不覆盖官方净值）。
    返回**用上估值**的 `(code, day)` 集合——调用方据此给那一天标 `estimated`。
    """
    used: Set[Tuple[str, dt.date]] = set()
    for code, by_date in est_navs.items():
        day_map = fund_nav.setdefault(code, {})
        for day, price in by_date.items():
            if day < start or day > end:
                continue
            if day_map.get(day) is None:
                day_map[day] = price
                used.add((code, day))
    return used


def estimate_level(
    price: Optional[int],
    est_price: Optional[int],
    shares: int,
    avg_price: int,
    realized: int,
    fee_cum: int,
    fx: float,
) -> Optional[int]:
    """估值口径的当日水平值（分）：与主口径**同一个公式**，只把价格换成估值价。

    主口径 `level = 市值 − 成本 + realized − fee`（`pnl_calendar._value_positions`）。
    估值口径的用途只有一个：`estimated_pnl` = 估值水平值的日差分，给用户看
    「估值 vs 实际」。两个数同一条公式 ⇒ 差值是可比的两个数，不是两套算法凑出来的。

    缺价（`est_price is None`）⇒ 返回 None（不猜）。
    """
    from decimal import Decimal

    from app.core.money import Money

    if est_price is None:
        return None
    market_value = Money.multiply_price_quantity(est_price, shares)
    cost = Money.multiply_price_quantity(avg_price or 0, shares)
    if fx != 1.0:
        market_value = int(Decimal(market_value) * Decimal(str(fx)))
        cost = int(Decimal(cost) * Decimal(str(fx)))
    return market_value - cost + realized - fee_cum


def accumulate_estimate(est_acc: Optional[dict], state: dict, pos, price: int, day, est_navs, uncosted: bool) -> None:
    """把该持仓在「估值口径」下的水平值累进 `est_acc`（就地改，调用方零分支）。

    `est_acc` 形如 `{'total': 0, 'opening': 0, 'day': False}`：
      total    当日估值口径的水平值累计
      opening  建仓日成本缺失要剔除的部分（与主口径 `opening_pnl` 同义）
      day      该日是否真有估值行（决定是否输出 `estimated_pnl`）
    """
    if est_acc is None:
        return
    est_price = (est_navs or {}).get((pos.symbol or '').strip(), {}).get(day)
    est_level = estimate_level_delta(
        price, est_price, state['shares'], pos.avg_price or 0, state['realized'], state['fee_cum'], state['rate']
    )
    if est_price is not None:
        est_acc['day'] = True
    est_acc['total'] += est_level
    if uncosted:
        est_acc['opening'] += est_level


def estimate_level_delta(
    price: int,
    est_price,
    shares: int,
    avg_price: int,
    realized: int,
    fee_cum: int,
    fx: float,
) -> int:
    """估值口径的水平值（分）——与主口径同一个公式，只把价格换成估值价。

    `price` 是主口径当日价（未用到，保留入参便于对齐语义）；`est_price` 为
    `None` 时按主口径返回（该日无估值 ⇒ 估值口径与主口径同值）。
    公式 `level = 市值 − 成本 + realized − fee`（与 `pnl_calendar._value_positions`
    逐字一致，两个数才可比）。
    """
    from decimal import Decimal

    from app.core.money import Money

    used_price = price if est_price is None else est_price
    market_value = Money.multiply_price_quantity(used_price, shares)
    cost = Money.multiply_price_quantity(avg_price or 0, shares)
    if fx != 1.0:
        market_value = int(Decimal(market_value) * Decimal(str(fx)))
        cost = int(Decimal(cost) * Decimal(str(fx)))
    return market_value - cost + realized - fee_cum


def estimated_keys_by_day(pairs: Iterable[Tuple[str, dt.date]]) -> Dict[dt.date, Set[str]]:
    """`{(code, day)}` → `{day: {code}}`：`_value_positions` 按日查用上估值的代码集合。"""
    out: Dict[dt.date, Set[str]] = {}
    for code, day in pairs:
        out.setdefault(day, set()).add(code)
    return out


def estimate_day_used(day: dt.date, symbol: str, estimated_codes_by_day: Optional[Dict[dt.date, Set[str]]]) -> bool:
    """该持仓在该日是否用上了估值（决定行上是否标 `estimated`）。"""
    if not estimated_codes_by_day:
        return False
    codes = estimated_codes_by_day.get(day)
    return bool(codes) and (symbol or '').strip() in codes


__all__ = [
    'ESTIMATE_FALLBACK_DAYS',
    'accumulate_estimate',
    'estimate_level_delta',
    'estimate_level',
    'estimate_day_used',
    'estimate_window_start',
    'estimated_keys_by_day',
    'load_estimate_navs',
    'merge_estimates',
]
