# -*- coding: utf-8 -*-
"""逆回购「按笔」（lot）拆分：把同一标的的多笔买入还原成各自独立的合约。

## 为什么需要它

逆回购以孤儿流水记账（`position_id IS NULL`），`orphan_cash_like_breakdown` 原先按
`(symbol, name, asset_type)` 归组，于是**同标的不同日期的两笔买入被并成一行**
（真库 `SH204001`：2023-02-28 与 2025-09-29 各 21,000.00 元，页面显示「2 笔合计」）。
回款入口也按标的整笔结清，一次 `sell` 就把两笔一起冲掉——但逆回购是**逐合约到期**的，
两笔的到期日不同，合并结清等于替用户编了回款日，也说不清「结的是哪一笔」。

本模块把逐笔本金流水还原成 lot：

- 每笔 `buy` / `deposit`（本金桶正增量）是一个 lot；
- 每笔 `sell` / `withdraw`（负增量）按**显式配对组**优先扣减目标 lot（本仓回款写入时
  会带 `link_group_id = reverse_repo_lot:<买入流水 id>`），没有配对组时按日期 FIFO
  扣最早一笔——历史回款行（#3087 之前手工回的）没有配对组，FIFO 是唯一可解释的口径；
- lot 的 `outstanding_cents` = 买入本金 − 已回款；只有它 > 0 才可发起回款。

## 口径红线

- 只处理**本金桶**流水；收益行（`dividend` / `dividend_tax`）不参与 lot 拆分
  （回款弹窗只需要「哪一笔、还差多少」，累计收益仍按产品汇总展示）。
- 卖出多于买入（历史脏数据）时不造负数 lot：多出的部分忽略，行级净额由
  `orphan_cash_like_breakdown` 自己算，两者不互相篡改。
- 金额全程整数分；只有出参（给前端）才转元。
"""

from typing import Iterable, Optional

from app.core.money import Money

#: 回款写入时挂在 `Transaction.link_group_id` 上的配对前缀（见 `cash_like_settle.py`）。
#: 用前缀而不是新列：历史行没有这个值，新行有了就能精确点名，缺失时退回 FIFO。
LOT_GROUP_PREFIX = 'reverse_repo_lot:'


def lot_group_id(buy_id: int) -> str:
    """一笔买入对应的配对组名（回款本金行与利息行共用）。"""
    return f'{LOT_GROUP_PREFIX}{buy_id}'


def _lot_id_from_group(group_id: Optional[str]) -> Optional[int]:
    if not group_id or not group_id.startswith(LOT_GROUP_PREFIX):
        return None
    try:
        return int(group_id[len(LOT_GROUP_PREFIX) :])
    except ValueError:
        return None


def _sort_key(flow: dict) -> tuple:
    """日期升序、缺日期排最后、同日按 id——与展示顺序一致。"""
    return (flow.get('date') or '9999-12-31', flow['id'])


def build_lots(flows: Iterable[dict]) -> list[dict]:
    """逐笔本金流水 → lot 列表（金额为**分**）。

    `flows` 每项：`{id, date, amount_cents, link_group_id}`，其中 `amount_cents`
    带方向（买正卖负），`date` 为 `YYYY-MM-DD` 或 `None`。

    返回按日期升序的 lot：`{id, date, amount_cents, outstanding_cents}`。
    """
    ordered = sorted(flows, key=_sort_key)
    buys = [flow for flow in ordered if flow['amount_cents'] > 0]
    if not buys:
        return []

    lots = {
        flow['id']: {
            'id': flow['id'],
            'date': flow.get('date'),
            'amount_cents': flow['amount_cents'],
            'outstanding_cents': flow['amount_cents'],
        }
        for flow in buys
    }
    buy_order = [flow['id'] for flow in buys]

    for flow in ordered:
        remaining = -flow['amount_cents']
        if remaining <= 0:
            continue
        target_id = _lot_id_from_group(flow.get('link_group_id'))
        order = ([target_id] if target_id in lots else []) + [bid for bid in buy_order if bid != target_id]
        for buy_id in order:
            if remaining <= 0:
                break
            lot = lots[buy_id]
            taken = min(remaining, lot['outstanding_cents'])
            lot['outstanding_cents'] -= taken
            remaining -= taken
        # 卖出多于买入（脏数据）：不造负 lot，行级净额仍由 breakdown 按原始流水算
    return [lots[bid] for bid in buy_order]


def lots_payload(lots: Iterable[dict]) -> list[dict]:
    """lot 列表 → 前端出参（元、两位小数）。"""
    return [
        {
            'id': lot['id'],
            'date': lot['date'],
            'amount': round(Money.cents_to_yuan(lot['amount_cents']), 2),
            'outstanding_amount': round(Money.cents_to_yuan(lot['outstanding_cents']), 2),
        }
        for lot in lots
    ]


def find_lot(lots: Iterable[dict], buy_id: int) -> Optional[dict]:
    """按买入流水 id 取 lot；不存在返回 None（调用方决定报错文案）。"""
    for lot in lots:
        if lot['id'] == buy_id:
            return lot
    return None
