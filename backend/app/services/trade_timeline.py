# -*- coding: utf-8 -*-
"""持仓交易时间线重放（#2171 · 详情页买卖点 / 成本线 / 累计收益）。

买方视角：用户要看清「每笔买卖发生在什么价位、当时成本线在哪、至今落袋多少」。
与 XIRR（``services/performance``）的分工——XIRR 回答「年化多少」，本模块回答
「过程长什么样」：逐笔交易点 + 交易后成本线序列 + 逐日累计已实现，供走势图叠加。

## 口径（全部有出处，开发时不得偏离）

- **收敛键 = ``symbol`` 写法变体集合**（``symbol_scope``，与 #1966 我的持仓 /
  #2009 XIRR 收敛同一真相源）；**禁用 ``transactions.position_id``——其覆盖率
  仅 45%（#2009 实测），靠它收敛等于漏掉一半流水；
- **``ledger_id`` 可选过滤**：不传 = 该家庭该产品**全部账户合并**（产品级视角，
  与 ``calculate_symbol_xirr`` 同源）；传入 = 单账户（分渠道展示时接）；
- **重放按 ``COALESCE(trade_date, confirm_date)`` 升序**：买方视角是「我哪天操作的」
  （#2171 定稿），历史导入流水大量只填确认日，排序与定位必须与列表接口
  ``transaction_service`` 的屏上日期同口径（否则整批沉底 / 被跳过）；
  确认日（``confirm_date``）随交易点返回供悬浮展示，不错位曲线；
- **成本含手续费**：买入 / 转入 / 红利再投 成本 = 成交金额（``amount``，分）+
  手续费（``fee``，分）；卖出 / 取出按**移动加权比例缩减**剩余成本（成本率不变），
  全部清空则成本归零——「成本总额不变」会让成本率随减持被动抬升，且下一轮
  建仓会续上前轮成本（两者均在 #2171 开发实测中抓到）；
- **清仓中断**：份额归零后不再产出成本线点（该笔交易点带 ``closed=True``），
  新一轮建仓自然重放出新的成本线；
- **现金分红（``dividend`` 与 ``dividend_cash`` 两种写法都认）不进成本线**：
  真机两种码并存（实测 69 / 66 笔，``generate_cashflows`` 只认新码、漏掉历史码，
  此处不复刻该缺口）。分红改变现金流而非份额 / 成本，计入
  ``summary.dividend_count`` 与累计已实现；
- **累计收益曲线 = 累计已实现盈亏**（分红 + 净回款 − 释放成本）：**不做市值估计**。
  浮动盈亏在「我的持仓」卡（unit_nav 口径，NavService 标准口径），同页不造第二个
  收益数字（#2171 决策）；本曲线的收益率 = 累计已实现 ÷ 累计投入（简单回报率，
  非年化——年化数字在业绩卡 XIRR，不重复）；
  **输出是逐日序列、补到今天**（#2857）：它是阶梯量，只在成交日跳变，
  前一版「只在流水日给点」会让两笔流水的标的变成一条斜线（详见
  `_extend_profit_line_daily`）；
- **红利再投（``dividend_reinvest``）视同入股**：增份额、增成本，已实现 +分红额，
  但不是「买卖决策」——不进散点层；
- **其余类型（拆分 / 兑付 / 扣税 / 其他）不参与重放**：计入
  ``summary.ignored_*`` 计数，不静默丢弃。

## 单位（与 ``core/money.py`` 一致）

入参：金额存**分**、价格存 **0.0001 元**、份额存最小单位（**0.0001 份**）。
输出统一换算为「元 / 份」（前端不接触存储单位），保留位数见各字段注释。

⚠️ **成本线输出两个字段，量纲不同，别混用**（#2171 实测教训）：

| 字段 | 含义 | 量纲 | 谁用 |
|---|---|---|---|
| ``avg_cost_yuan`` | 当日持仓**单位成本** | 元/份（~1.x） | **走势图成本线**（与净值同轴可比）|
| ``cost_yuan`` | 当日持仓**总成本** | 元（千级） | 交易明细「当时成本」金额列 |

首版只给了 ``cost_yuan``，前端把「总成本（元）」当价格画进了净值图：真机一条 10,000 元的
成本线遇上 1.x 的净值，y 轴被拉到万元级，整条净值曲线被压成贴着 0 的一条直线
（用户报的「勾选买卖点后走势变成一条为 0 的直线」）。两个字段都保留，各供各的口径。
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from sqlalchemy import String, cast, func, or_
from sqlalchemy.orm import Session

from app.core.time_utils import today_shanghai
from app.domains.transactions.models import Transaction
from app.services.common.symbol_scope import build_transaction_symbol_conditions

# 参与成本重放但**不作为买卖点**展示的类型：转入 / 取出 / 红利再投 / 债券兑付
# 改变份额与成本，却不是用户的买卖决策（#2171 定稿：叠加层只画 buy/sell 决策点）。
# bond_redeem 于 #2832 并入：兑付后持仓份额归零，若仍留在忽略集，成本线会一直停在
# 买入当天的值、「已实现盈亏」也永远不含兑付这笔——曲线与事实相反。
_SHARE_TYPES = frozenset({'buy', 'sell', 'deposit', 'withdraw', 'dividend_reinvest', 'bond_redeem'})
# 买卖决策点（前端 scatter 层只画这两类）
_DECISION_TYPES = frozenset({'buy', 'sell'})
# 现金分红：历史码 + 新码并存（真机实测 69 / 66 笔），只认一种会漏一半分红
_DIVIDEND_TYPES = frozenset({'dividend', 'dividend_cash'})
# 减持类：份额减少、成本按剩余份额比例释放（#2832 起含债券兑付）。
# 重放主循环的「卖出/取出/兑付」分支以此为准——不要在分支里手写类型元组，
# 否则集合成了摆设、新增类型时两处必漏一处（本次就差点犯）。
_DIVEST_TYPES = frozenset({'sell', 'withdraw', 'bond_redeem'})
# 不参与重放的其余类型（拆分 / 扣税 / 其他），仅计数
_IGNORED_TYPES = frozenset({'split', 'tax', 'other'})

# 存储单位 → 输出单位换算
_CENTS_PER_YUAN = 100
_PRICE_UNITS = 10_000  # 0.0001 元
_QTY_UNITS = 10_000  # 0.0001 份


def _to_yuan(cents: Optional[int]) -> float:
    return round((cents or 0) / _CENTS_PER_YUAN, 2)


def _to_price_yuan(units: Optional[int]) -> float:
    return round((units or 0) / _PRICE_UNITS, 4)


def _to_qty(units: Optional[int]) -> float:
    return round((units or 0) / _QTY_UNITS, 4)


def _avg_cost_yuan(cost_cents: int, qty_units: int) -> Optional[float]:
    """持仓均价（元/份）。无持仓时返回 None——「低于成本线」编码的参照不存在。"""
    if qty_units <= 0:
        return None
    # 分×10000 ÷ 100 ÷ 份额最小单位 = 元/份
    return round(cost_cents * _PRICE_UNITS / _CENTS_PER_YUAN / qty_units, 4)


def _trade_day(txn: Transaction) -> Optional[dt.date]:
    """交易日（T 日）。``trade_date`` 是 DateTime，确认日 ``confirm_date`` 是 Date。

    **trade_date 为空时兜底 confirm_date**（``COALESCE`` 语义）：历史导入流水大量只填
    确认日（列表接口 ``transaction_service`` 实测 1,921 笔里 1,211 笔 ``trade_date``
    为空，本重放路径的持仓同样如此），只认 ``trade_date`` 会把它们全部计入
    ``no_date`` 跳过——成本线 / 收益贡献 / 买卖点整条曲线静默变空。两处必须同口径：
    屏上显示哪天，曲线就按哪天重放。两列都没有才返回 None（真正无法定位）。
    """
    value = txn.trade_date
    if value is None:
        value = txn.confirm_date
    if value is None:
        return None
    return value.date() if isinstance(value, dt.datetime) else value


def _extend_profit_line_daily(line: List[Dict], until: dt.date) -> List[Dict]:
    """把「只在流水日推点」的累计已实现序列补齐为**逐日**序列（#2857）。

    ## 为什么必须补齐

    已实现盈亏是**阶梯量**：两次卖出之间它一动不动。上一版只在流水日 append，
    于是「买入一笔 + 卖出各一笔」的标的只得到 2 个点 —— 类别轴上两个类别平分整幅宽度，
    曲线被画成一条跨半年的斜线：既没有时间感，又暗示「每天都在赚」，属失真呈现。

    ## 为什么补到「今天」而不是最后一个流水日

    这条曲线答的是「至今累计已实现」。末端停在最后一次操作，等于把「之后没再交易」
    画成「曲线到此结束」——该标的清仓后仍有持仓收益、甚至仍是本轮关注对象，
    停在最后一笔会让人以为数据断了。补平到今天是同一个数值的延续，不引入新信息。

    ## 补齐只重复前值，绝不插值

    `realized_yuan` / `invested_yuan` 在两次流水之间保持不变（阶梯的平段）。插值会造出
    「某天赚了一点点」这种不存在的中间态——比不画更坏。前端配 `step: 'end'` 呈现，
    阶梯的跳变点才落在真实交易日上。

    **两段都要补**：流水日之间（1 月买入 → 3 月卖出，中间两个月不能空缺，否则类别轴
    仍按点数平分宽度）与最后一笔之后（到今天）。只补末端等于只修一半——第一版就漏了
    区间内那一段，被 `test_profit_line_daily_staircase` 的「逐日连续」断言当场抓住。

    流水日已晚于 `until`（脏数据 / 未来日期）时，区间内照补、末端不补：
    倒着补会造出 `until` 之后的多余点。
    """
    if not line:
        return line
    filled: List[Dict] = []
    prev_day: Optional[dt.date] = None
    prev_values: Optional[Dict] = None
    for point in line:
        day = dt.date.fromisoformat(point['date'])
        if prev_day is not None and prev_values is not None:
            gap_day = prev_day + dt.timedelta(days=1)
            while gap_day < day:
                filled.append(
                    {
                        'date': gap_day.isoformat(),
                        'realized_yuan': prev_values['realized_yuan'],
                        'invested_yuan': prev_values['invested_yuan'],
                    }
                )
                gap_day += dt.timedelta(days=1)
        filled.append(point)
        prev_day = day
        prev_values = point

    if prev_day is None or prev_values is None or prev_day >= until:
        return filled
    day = prev_day + dt.timedelta(days=1)
    while day <= until:
        filled.append(
            {
                'date': day.isoformat(),
                'realized_yuan': prev_values['realized_yuan'],
                'invested_yuan': prev_values['invested_yuan'],
            }
        )
        day += dt.timedelta(days=1)
    return filled


def empty_trade_timeline(symbol: str) -> Dict:
    """空时间线（未登录 / 无流水）：与 :func:`build_trade_timeline` 结构一致。

    前端不分支：拿到的永远是同一形状，``points`` 为空即不渲染叠加层。
    """
    return {
        'symbol': (symbol or '').strip().upper(),
        'points': [],
        'cost_line': [],
        'contributions': [],
        'profit_line': [],
        'summary': {
            'buy_count': 0,
            'sell_count': 0,
            'dividend_count': 0,
            'total_buy_amount_yuan': 0.0,
            'total_sell_amount_yuan': 0.0,
            'total_dividend_yuan': 0.0,
            'total_fee_yuan': 0.0,
            'total_invested_yuan': 0.0,
            'realized_pnl_yuan': 0.0,
            'first_trade_date': None,
            'last_trade_date': None,
            'current_quantity': 0.0,
            'current_cost_yuan': 0.0,
            'current_avg_cost_yuan': None,
            'ignored_count': 0,
            'ignored_types': {},
        },
    }


@dataclass
class _ReplayState:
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


def _load_replay_transactions(
    db: Session,
    code: str,
    family_id: int,
    ledger_id: Optional[int],
) -> List[Transaction]:
    """按交易身份键取出参与重放的流水（含清仓行），按有效交易日升序。"""
    # 身份键匹配（#1662 遗留项）：原先走「两步读」——先用持仓侧拿真实写法、再对交易表 IN。
    # 该前提是「持仓与流水写法一致」，而实测持仓 `001937`、流水 `SZ001937`，`IN` 一条也命中
    # 不了，正是「历轮买卖」薄数据的成因。现两侧都有符号身份，直接在同一口径上判定。
    # 不过滤 quantity——清仓行的流水同样是重放对象（#2171「历轮买卖」）。
    query = db.query(Transaction).filter(
        Transaction.family_id == family_id,
        or_(*build_transaction_symbol_conditions(code)),
    )
    if ledger_id is not None:
        query = query.filter(Transaction.ledger_id == ledger_id)
    # 排序键 = 有效交易日（trade_date 兜底 confirm_date，与 _trade_day 同口径）：
    # 只按 trade_date 排会把「只有确认日」的流水整批沉底，而重放/屏上用的却是确认日
    # （两列类型不同，转文本再 COALESCE，理由同 transaction_service 的 effective_day——
    # SQLite 对 DATETIME CAST 走 NUMERIC 亲和性会把日期排错位）。
    effective_day = func.coalesce(cast(Transaction.trade_date, String), cast(Transaction.confirm_date, String))
    return query.order_by(effective_day.asc(), Transaction.id.asc()).all()


def _apply_money_flow(
    state: _ReplayState,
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
    elif txn_type in _DIVEST_TYPES:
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
    elif txn_type in _DIVIDEND_TYPES:
        # 现金分红：份额与成本均不变；分红即已实现收益
        contribution_cents = amount_cents
        state.realized_cents += amount_cents
        state.dividend_count += 1
        state.total_dividend_cents += amount_cents
    elif txn_type in _IGNORED_TYPES:
        state.ignored_types[txn_type] = state.ignored_types.get(txn_type, 0) + 1
        return None
    else:
        # 未识别类型：不猜语义，计数跳过
        key = txn_type or 'empty'
        state.ignored_types[key] = state.ignored_types.get(key, 0) + 1
        return None

    return contribution_cents


def _append_replay_outputs(
    state: _ReplayState,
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
    state.contributions.append(
        {
            'txn_id': txn.id,
            'kind': txn_type,
            'date': day.isoformat(),
            'cost_after_yuan': _to_yuan(state.cost_cents),
            'profit_contribution_yuan': _to_yuan(contribution_cents),
        }
    )

    if txn_type in _DECISION_TYPES:
        state.points.append(
            {
                'txn_id': txn.id,
                'date': day.isoformat(),
                'side': txn_type,
                'amount_yuan': _to_yuan(amount_cents),
                'quantity': _to_qty(qty),
                'price_yuan': _to_price_yuan(price),
                'fee_yuan': _to_yuan(fee_cents),
                'confirm_date': txn.confirm_date.isoformat() if txn.confirm_date else None,
                'account_name': txn.account_name or None,
                # 该笔之前的持仓均价（元/份）；首笔前无持仓为 None——
                # 前端据此做「低于当时成本线」的空心编码，无参照时不判
                'cost_before_avg_yuan': _avg_cost_yuan(cost_before_cents, qty_before_units),
                # 该笔之后的成本线值；清仓笔为 0（前端在此断线）
                'cost_after_yuan': _to_yuan(state.cost_cents) if state.qty_units > 0 else 0.0,
                'closed': state.qty_units <= 0,
            }
        )

    # 成本线只由**改变持仓**的类型产出（buy/sell/deposit/withdraw/红利再投）：
    # 现金分红当日成本不变，产线只会得到与上一条等值的重复点；成本线的「延续」由
    # 前端折线自然完成，不需要在这里补点。
    # 按日去重：同日多笔只保留当日最后一笔后的值。
    if txn_type in _SHARE_TYPES and state.qty_units > 0:
        point = {
            'date': day.isoformat(),
            # 单位成本（元/份）——**走势图画的就是它**，与净值同量纲、同轴可比
            'avg_cost_yuan': _avg_cost_yuan(state.cost_cents, state.qty_units),
            # 持仓总成本（元）——金额口径，供交易明细「当时成本」列；**不要画进净值图**
            'cost_yuan': _to_yuan(state.cost_cents),
        }
        if state.cost_line and state.cost_line[-1]['date'] == day.isoformat():
            state.cost_line[-1] = point
        else:
            state.cost_line.append(point)

    # 累计收益线：每笔参与重放的流水都推进一次（同日多笔去重留当日末值）。
    # realized = 累计已实现盈亏；invested = 累计投入成本（含费）。
    if state.profit_line and state.profit_line[-1]['date'] == day.isoformat():
        state.profit_line[-1]['realized_yuan'] = _to_yuan(state.realized_cents)
        state.profit_line[-1]['invested_yuan'] = _to_yuan(state.invested_cents)
    else:
        state.profit_line.append(
            {
                'date': day.isoformat(),
                'realized_yuan': _to_yuan(state.realized_cents),
                'invested_yuan': _to_yuan(state.invested_cents),
            }
        )


def _build_timeline_summary(
    state: _ReplayState,
    first_day: Optional[dt.date],
    last_day: Optional[dt.date],
) -> Dict:
    """汇总计数与当前持仓口径（输出单位元 / 份）。"""
    return {
        'buy_count': state.buy_count,
        'sell_count': state.sell_count,
        'dividend_count': state.dividend_count,
        'total_buy_amount_yuan': _to_yuan(state.total_buy_cents),
        'total_sell_amount_yuan': _to_yuan(state.total_sell_cents),
        'total_dividend_yuan': _to_yuan(state.total_dividend_cents),
        'total_fee_yuan': _to_yuan(state.total_fee_cents),
        'total_invested_yuan': _to_yuan(state.invested_cents),
        'realized_pnl_yuan': _to_yuan(state.realized_cents),
        'first_trade_date': first_day.isoformat() if first_day else None,
        'last_trade_date': last_day.isoformat() if last_day else None,
        'current_quantity': _to_qty(state.qty_units),
        'current_cost_yuan': _to_yuan(state.cost_cents),
        'current_avg_cost_yuan': _avg_cost_yuan(state.cost_cents, state.qty_units),
        'ignored_count': sum(state.ignored_types.values()),
        'ignored_types': state.ignored_types,
    }


def build_trade_timeline(
    db: Session,
    *,
    symbol: str,
    family_id: int,
    ledger_id: Optional[int] = None,
) -> Dict:
    """重放该产品（可选单账户）的全量流水，输出交易点 + 成本线 + 贡献明细 + 累计收益。

    Args:
        db: **user 域**会话（transactions / positions 都在 user 域）。
        symbol: 产品代码（任意入口形态，变体收敛由 symbol_scope 负责）。
        family_id: 家庭 ID（数据隔离）。
        ledger_id: 可选，只重放某一账户的流水。

    Returns:
        ``{symbol, points, cost_line, contributions, profit_line, summary}``；
        无流水时各序列为空数组、summary 计数为 0（**不是错误**——没持仓的用户
        走不到这个端点，走到的一般是「有持仓但流水被删」的异常态，空序列让
        前端降级不渲染叠加层）。
    """
    code = (symbol or '').strip()
    if not code:
        raise ValueError('缺少 symbol 参数')

    transactions = _load_replay_transactions(db, code, family_id, ledger_id)

    state = _ReplayState()
    first_day: Optional[dt.date] = None
    last_day: Optional[dt.date] = None

    for txn in transactions:
        day = _trade_day(txn)
        if day is None:
            # 没有交易日期的流水无法定位到曲线，跳过并计数（不静默）
            state.ignored_types['no_date'] = state.ignored_types.get('no_date', 0) + 1
            continue
        if first_day is None:
            first_day = day
        last_day = day

        txn_type = (txn.txn_type or '').strip().lower()
        amount_cents = txn.amount or 0
        fee_cents = txn.fee or 0
        qty = txn.quantity or 0
        price = txn.price or 0

        # 该笔之前的持仓状态（「低于成本线」编码与释放成本的参照）
        qty_before_units = state.qty_units
        cost_before_cents = state.cost_cents

        contribution_cents = _apply_money_flow(
            state,
            txn_type,
            qty=qty,
            amount_cents=amount_cents,
            fee_cents=fee_cents,
            cost_before_cents=cost_before_cents,
        )
        if contribution_cents is None:
            continue

        _append_replay_outputs(
            state,
            txn,
            day,
            txn_type,
            amount_cents=amount_cents,
            fee_cents=fee_cents,
            qty=qty,
            price=price,
            qty_before_units=qty_before_units,
            cost_before_cents=cost_before_cents,
            contribution_cents=contribution_cents,
        )

    summary = _build_timeline_summary(state, first_day, last_day)

    return {
        'symbol': code,
        'points': state.points,
        'cost_line': state.cost_line,
        'contributions': state.contributions,
        # #2857：补齐为逐日阶梯（口径与 WHY 见 `_extend_profit_line_daily`）
        'profit_line': _extend_profit_line_daily(state.profit_line, today_shanghai()),
        'summary': summary,
    }


def build_contribution_map(
    db: Session,
    *,
    symbol: str,
    family_id: int,
    ledger_id: Optional[int] = None,
) -> Dict[int, Dict[str, Optional[float]]]:
    """交易 id → 「当时成本 / 收益贡献」两列的映射（#2857）。

    交易记录列表原先靠**第二个请求**（`/api/products/trade-timeline/`）取 contributions，
    再在前端按 `txn_id ↔ row.id` 关联。这套结构的失效方式是静默的：两个请求各自取数，
    一个到了、一个没到，界面就只剩一列 `--`，而且没有日志、没有提示——
    用户无法分辨「本来就空」「请求失败」「关联不上」三者中的哪一种。

    收进主表响应后只剩一次请求、一份口径。代价是该标的流水的一次内存重放
    （`build_trade_timeline`，与走势卡叠加层同一函数）：本机最长的标的 54 笔买卖 / 百余行
    流水，远低于任何需要缓存的门槛。

    **仅当调用方按 `symbol` 过滤时才该调用**（账本全量列表逐页重放等于白烧 CPU，
    且那些页面根本不显示这两列）。

    Returns:
        `{txn_id: {'cost_after_yuan': ..., 'profit_contribution_yuan': ...}}`。
        未参与重放的类型（拆分 / 扣税 / 其他 / 无日期）不在映射里——查不到即「无口径」，
        由调用方落 `None`（前端渲染 `--`），**不要**退回 `0.0`：那会把「没有数据」
        伪装成「这笔不赚钱」。
    """
    timeline = build_trade_timeline(db, symbol=symbol, family_id=family_id, ledger_id=ledger_id)
    return {
        row['txn_id']: {
            'cost_after_yuan': row['cost_after_yuan'],
            'profit_contribution_yuan': row['profit_contribution_yuan'],
        }
        for row in timeline['contributions']
    }
