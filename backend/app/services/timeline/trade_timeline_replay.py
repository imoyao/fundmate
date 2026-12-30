# -*- coding: utf-8 -*-
"""持仓重放的**状态与输出装配**（#3625 从 ``trade_timeline.py`` 下沉）。

``trade_timeline.py`` 保留「取流水 → 按日重放 → 组响应」的编排；本模块承载
「一笔流水怎样推进份额 / 成本 / 累计量」与「一笔流水在四条输出序列上留什么」。
拆开的原因只有一个：源文件体量已冻结（``guard_service_size`` 基线 587 行 /
单函数 87 行），而 #3625 必须在输出上增加两个字段——按「职责下沉到更细的
子模块」解，不提基线。

口径与拆分前逐字一致，唯一的变化是 #3625 的两处复权换算（见
``trade_timeline_values`` 头注释的推导）：

- ``cost_line[*].avg_cost_acc_yuan``：成本线的**累计净值口径**值（走势图画它）；
- ``points[*].price_acc_yuan`` / ``cost_before_acc_yuan``：成交价与「当时成本」
  的同一口径版本，供 tooltip 双显与「低于成本」空心判定。

⚠️ 一切**该笔之前**的量都用更新前的 offset：更新只影响成本线与后续笔。反过来会让
「这笔买在成本线上方还是下方」按买完之后的成本判，语义就反了。
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from app.domains.transactions.models import Transaction
from app.services.timeline.trade_timeline_values import (
    CumDividendSeries,
    acc_value,
    avg_cost_yuan,
    blend_div_offset,
    to_price_yuan,
    to_qty,
    to_yuan,
)

# 参与成本重放但**不作为买卖点**展示的类型：转入 / 取出 / 红利再投 / 债券兑付
# 改变份额与成本，却不是用户的买卖决策（#2171 定稿：叠加层只画 buy/sell 决策点）。
# bond_redeem 于 #2832 并入：兑付后持仓份额归零，若仍留在忽略集，成本线会一直停在
# 买入当天的值、「已实现盈亏」也永远不含兑付这笔——曲线与事实相反。
SHARE_TYPES = frozenset({'buy', 'sell', 'deposit', 'withdraw', 'dividend_reinvest', 'bond_redeem'})
# 买卖决策点（前端 scatter 层只画这两类）
DECISION_TYPES = frozenset({'buy', 'sell'})
# 现金分红：历史码 + 新码并存（真机实测 69 / 66 笔），只认一种会漏一半分红
DIVIDEND_TYPES = frozenset({'dividend', 'dividend_cash'})
# 减持类：份额减少、成本按剩余份额比例释放（#2832 起含债券兑付）。
# 重放主循环的「卖出/取出/兑付」分支以此为准——不要在分支里手写类型元组，
# 否则集合成了摆设、新增类型时两处必漏一处（本次就差点犯）。
DIVEST_TYPES = frozenset({'sell', 'withdraw', 'bond_redeem'})
# 不参与重放的其余类型（拆分 / 扣税 / 其他），仅计数
IGNORED_TYPES = frozenset({'split', 'tax', 'other'})


@dataclass
class ReplayState:
    """重放过程中的累计状态（份额 / 成本 / 计数 / 输出序列）。"""

    qty_units: int = 0
    cost_cents: int = 0
    buy_count: int = 0
    sell_count: int = 0
    dividend_count: int = 0
    total_buy_cents: int = 0
    total_sell_cents: int = 0
    total_fee_cents: int = 0
    total_dividend_cents: int = 0
    invested_cents: int = 0
    realized_cents: int = 0
    points: List[Dict] = field(default_factory=list)
    cost_line: List[Dict] = field(default_factory=list)
    contributions: List[Dict] = field(default_factory=list)
    profit_line: List[Dict] = field(default_factory=list)
    ignored_types: Dict[str, int] = field(default_factory=dict)
    # 复权换算（#3625）：当日累积分红（每份）的**输入序列**，与按份额加权的
    # 「买入时刻累计分红」。空序列 = 无分红标的，输出退化为原值。
    cum_dividends: CumDividendSeries = field(default_factory=CumDividendSeries)
    div_offset: float = 0.0


def apply_money_flow(
    state: ReplayState,
    txn_type: str,
    *,
    qty: int,
    amount_cents: int,
    fee_cents: int,
    cost_before_cents: int,
) -> Optional[int]:
    """按类型推进份额 / 成本 / 累计量，返回该笔的已实现贡献（分）。

    返回 ``None`` 表示该类型不参与重放（跳过本笔的贡献点、买卖点与曲线），
    与「参与但贡献为 0」区分开。
    """
    contribution_cents = 0

    if txn_type == 'buy':
        state.qty_units += qty
        state.cost_cents += amount_cents + fee_cents
        state.invested_cents += amount_cents + fee_cents
        state.total_buy_cents += amount_cents
        state.total_fee_cents += fee_cents
        state.buy_count += 1
    elif txn_type == 'deposit':
        # 转入视同买入：增份额、增成本、增累计投入，但不是「买卖决策」
        state.qty_units += qty
        state.cost_cents += amount_cents + fee_cents
        state.invested_cents += amount_cents + fee_cents
        state.total_fee_cents += fee_cents
    elif txn_type == 'dividend_reinvest':
        # 红利再投：分红已实现（+金额），所得当即转为份额与成本
        state.qty_units += qty
        state.cost_cents += amount_cents + fee_cents
        state.invested_cents += amount_cents + fee_cents
        state.realized_cents += amount_cents
        state.dividend_count += 1
        state.total_dividend_cents += amount_cents
        state.total_fee_cents += fee_cents
    elif txn_type in DIVEST_TYPES:
        # 卖出 / 取出 / 债券兑付：移动加权——剩余成本按剩余份额**比例缩减**（成本率不变），
        # 全部清空则成本归零（否则新一轮建仓会续上前轮成本，#2171 实测教训）。
        # 注意「成本总额不变」是错的：那会让成本率随减持被动抬升。
        #
        # 兑付与卖出共用这一段是因为会计语义相同（份额减少、成本按比例释放），
        # 差异只在金额口径——兑付的 amount 是到账净额（含应计利息），卖出的是
        # 价格×数量毛额。两者都用「amount − fee − 释放成本」这一个算式，
        # 前提是 amount 的口径各自成立（兑付见 pnl_service.compute_redeem_realized_cents）。
        remaining = state.qty_units - qty
        if remaining > 0:
            state.cost_cents = int(state.cost_cents * remaining / state.qty_units)
        else:
            state.cost_cents = 0
        # 释放成本 = 该笔之前成本 − 之后成本（比例缩减的差额）
        released_cents = cost_before_cents - state.cost_cents
        # 已实现 = 净回款（金额 − 费）− 释放成本
        contribution_cents = (amount_cents - fee_cents) - released_cents
        state.realized_cents += contribution_cents
        state.qty_units = remaining
        if txn_type in ('sell', 'bond_redeem'):
            # 兑付计入「累计卖出金额」（它确实是回款），但不计入 sell_count：
            # 兑付是被动退出，不是用户的卖出决策，混进决策计数会让「卖出 N 笔」
            # 与买卖点个数对不上。
            state.total_sell_cents += amount_cents
            state.total_fee_cents += fee_cents
            if txn_type == 'sell':
                state.sell_count += 1
        else:
            state.total_fee_cents += fee_cents
    elif txn_type in DIVIDEND_TYPES:
        # 现金分红：份额与成本均不变；分红即已实现收益
        contribution_cents = amount_cents
        state.realized_cents += amount_cents
        state.dividend_count += 1
        state.total_dividend_cents += amount_cents
    elif txn_type in IGNORED_TYPES:
        state.ignored_types[txn_type] = state.ignored_types.get(txn_type, 0) + 1
        return None
    else:
        # 未识别类型：不猜语义，计数跳过
        key = txn_type or 'empty'
        state.ignored_types[key] = state.ignored_types.get(key, 0) + 1
        return None

    return contribution_cents


def append_replay_outputs(
    state: ReplayState,
    txn: Transaction,
    day: dt.date,
    txn_type: str,
    *,
    amount_cents: int,
    fee_cents: int,
    qty: int,
    price: int,
    qty_before_units: int,
    cost_before_cents: int,
    contribution_cents: int,
) -> None:
    """把本笔流水落到贡献明细 / 买卖点 / 成本线 / 累计收益线。"""
    offset_before, cum_on_day = state.div_offset, state.cum_dividends.at(day)
    added = state.qty_units - qty_before_units
    if added > 0:
        state.div_offset = blend_div_offset(offset_before, qty_before_units, added, cum_on_day)
    elif state.qty_units <= 0:
        state.div_offset = 0.0

    state.contributions.append(
        {
            'txn_id': txn.id,
            'kind': txn_type,
            'date': day.isoformat(),
            'cost_after_yuan': to_yuan(state.cost_cents),
            'profit_contribution_yuan': to_yuan(contribution_cents),
        }
    )

    if txn_type in DECISION_TYPES:
        cost_before_avg = avg_cost_yuan(cost_before_cents, qty_before_units)
        state.points.append(
            {
                'txn_id': txn.id,
                'date': day.isoformat(),
                'side': txn_type,
                'amount_yuan': to_yuan(amount_cents),
                'quantity': to_qty(qty),
                'price_yuan': to_price_yuan(price),
                'fee_yuan': to_yuan(fee_cents),
                'confirm_date': txn.confirm_date.isoformat() if txn.confirm_date else None,
                'account_name': txn.account_name or None,
                # 该笔之前的持仓均价（元/份）；首笔前无持仓为 None——
                # 前端据此做「低于当时成本线」的空心编码，无参照时不判
                'cost_before_avg_yuan': cost_before_avg,
                # 同一参照的**累计净值口径**（#3625）：空心判定与它在图上的相对
                # 位置必须同空间，否则「低于成本」的点会画在成本线上方
                'cost_before_acc_yuan': acc_value(cost_before_avg, offset_before),
                # 成交价的累计净值口径（#3625）：tooltip 双显用，不隐藏真实成交价
                'price_acc_yuan': round(to_price_yuan(price) + cum_on_day, 4),
                # 该笔之后的成本线值；清仓笔为 0（前端在此断线）
                'cost_after_yuan': to_yuan(state.cost_cents) if state.qty_units > 0 else 0.0,
                'closed': state.qty_units <= 0,
            }
        )

    # 成本线只由**改变持仓**的类型产出（buy/sell/deposit/withdraw/红利再投）：
    # 现金分红当日成本不变，产线只会得到与上一条等值的重复点；成本线的「延续」由
    # 前端折线自然完成，不需要在这里补点。
    # 按日去重：同日多笔只保留当日最后一笔后的值。
    if txn_type in SHARE_TYPES and state.qty_units > 0:
        unit_cost = avg_cost_yuan(state.cost_cents, state.qty_units)
        point = {
            'date': day.isoformat(),
            # 单位成本（元/份）——金额与真实买入口径，tooltip 双显用（#3625）
            'avg_cost_yuan': unit_cost,
            # **走势图成本线画的是它**（累计净值口径，#3625）：与主曲线同空间；
            # 零分红标的下与 `avg_cost_yuan` 逐字节相等
            'avg_cost_acc_yuan': acc_value(unit_cost, state.div_offset),
            # 持仓总成本（元）——金额口径，供交易明细「当时成本」列；**不要画进净值图**
            'cost_yuan': to_yuan(state.cost_cents),
        }
        if state.cost_line and state.cost_line[-1]['date'] == day.isoformat():
            state.cost_line[-1] = point
        else:
            state.cost_line.append(point)

    # 累计收益线：每笔参与重放的流水都推进一次（同日多笔去重留当日末值）。
    # realized = 累计已实现盈亏；invested = 累计投入成本（含费）。
    if state.profit_line and state.profit_line[-1]['date'] == day.isoformat():
        state.profit_line[-1]['realized_yuan'] = to_yuan(state.realized_cents)
        state.profit_line[-1]['invested_yuan'] = to_yuan(state.invested_cents)
    else:
        state.profit_line.append(
            {
                'date': day.isoformat(),
                'realized_yuan': to_yuan(state.realized_cents),
                'invested_yuan': to_yuan(state.invested_cents),
            }
        )


def build_timeline_summary(
    state: ReplayState,
    first_day: Optional[dt.date],
    last_day: Optional[dt.date],
) -> Dict:
    """汇总计数与当前持仓口径（输出单位元 / 份）。"""
    avg_cost = avg_cost_yuan(state.cost_cents, state.qty_units)
    return {
        'buy_count': state.buy_count,
        'sell_count': state.sell_count,
        'dividend_count': state.dividend_count,
        'total_buy_amount_yuan': to_yuan(state.total_buy_cents),
        'total_sell_amount_yuan': to_yuan(state.total_sell_cents),
        'total_dividend_yuan': to_yuan(state.total_dividend_cents),
        'total_fee_yuan': to_yuan(state.total_fee_cents),
        'total_invested_yuan': to_yuan(state.invested_cents),
        'realized_pnl_yuan': to_yuan(state.realized_cents),
        'first_trade_date': first_day.isoformat() if first_day else None,
        'last_trade_date': last_day.isoformat() if last_day else None,
        'current_quantity': to_qty(state.qty_units),
        'current_cost_yuan': to_yuan(state.cost_cents),
        'current_avg_cost_yuan': avg_cost,
        # 同一成本的累计净值口径（#3625）：与走势图主曲线同空间
        'current_avg_cost_acc_yuan': acc_value(avg_cost, state.div_offset),
        'ignored_count': sum(state.ignored_types.values()),
        'ignored_types': state.ignored_types,
    }
