# -*- coding: utf-8 -*-
r"""成交价口径（`price_basis`）的单一权威定义。

## 为什么需要这一层

交易日高低价区间校验（#948）唯一的正当职能是**防手误**——把 2.561 打成 25.61。
它只对「由交易所撮合产生的价格」成立。另有两类价格天然在区间外，且是**必然**在区间外：

| 口径 | 价格来源 | 典型场景 | 区间校验 | 整手校验 |
|---|---|---|---|---|
| `market` | 撮合成交价 | 股票 / ETF / LOF / 转债 的买卖 | 验 | 买验、卖按碎股规则 |
| `nav` | 基金净值 | 场外申购、场内 LOF 申购（D139 同口径） | 不验 | 不验（申购不是申报） |
| `cost` | 成本结转价 | 转托管、股份划转（原 deposit / withdraw 路径） | 不验 | 不验 |

2026-12-04 实测：LOF 溢价套利申购确认净值 2.561，而当日场内区间 2.8 ~ 3.026
（低点溢价 9.33%、收盘溢价 18.16%）。**溢价套利成功 ⇔ 申购价必在区间外**，
用撮合区间校验净值价，等于「谁套利拦谁」。

## 为什么不能用 `nav_pending` 顶替

`nav_pending` 是「净值还没发布」的语义：它会顺手改价、置 `entry_status='pending_nav'`、
把流水交给 `nav_backfill` 回填。套利场景的净值是**已知且最终**的，复用它会制造一条
永远等不到回填的 pending 流水。

## 缺省值按 op_type 给，不按品种给

`buy` / `sell` 缺省 `market`；`deposit` / `withdraw` 缺省 `cost`（这两类在本仓的语义是
股份划转 / 份额存取，按成本结转，从来不是当日撮合价）。显式传入优先，非法值抛错
（宁可报错，也不要静默按错的判据放行或拦截）。
"""

from __future__ import annotations

# ── 取值（唯一权威字符串，禁止在业务代码里手写 'nav' / 'cost'）──
MARKET = 'market'
NAV = 'nav'
COST = 'cost'

PRICE_BASES: tuple[str, ...] = (MARKET, NAV, COST)

#: op_type → 缺省口径。未登记的操作类型（dividend / split / bond_redeem…）不在这张表上，
#: 由 `resolve_price_basis` 统一退回 `market`——它们本就不带成交价，取值无实际影响。
_DEFAULT_BY_OP: dict[str, str] = {
    'buy': MARKET,
    'sell': MARKET,
    'deposit': COST,
    'withdraw': COST,
}


def normalize_price_basis(value: str | None) -> str | None:
    """规范化：空 → None；非法值抛 ValueError（不猜、不静默降级）。"""
    if value is None:
        return None
    normalized = str(value).strip().lower()
    if not normalized:
        return None
    if normalized not in PRICE_BASES:
        raise ValueError(f'非法 price_basis: {value!r}，应为 {"/".join(PRICE_BASES)} 之一')
    return normalized


def resolve_price_basis(value: str | None, op_type: str | None) -> str:
    """确定本笔写入的价格口径：显式优先，缺失按 op_type 给缺省。"""
    explicit = normalize_price_basis(value)
    if explicit:
        return explicit
    return _DEFAULT_BY_OP.get((op_type or '').strip().lower(), MARKET)


def is_matched_price(basis: str) -> bool:
    """是否「撮合价口径」——区间校验与买入整手校验的唯一放行条件。"""
    return basis == MARKET


__all__ = [
    'MARKET',
    'NAV',
    'COST',
    'PRICE_BASES',
    'normalize_price_basis',
    'resolve_price_basis',
    'is_matched_price',
]
