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
from contextlib import closing
from typing import Dict, List, Optional, Tuple

from sqlalchemy import String, cast, func, or_
from sqlalchemy.orm import Session

from app.core import db_factory as db_f
from app.core.time_utils import today_shanghai
from app.domains.transactions.models import Transaction
from app.services.common.symbol_scope import build_transaction_symbol_conditions
from app.services.timeline.trade_timeline_replay import (
    ReplayState,
    append_replay_outputs,
    apply_money_flow,
    build_timeline_summary,
)
from app.services.timeline.trade_timeline_values import (
    EMPTY_CUM_DIVIDEND,
    CumDividendSeries,
    load_cum_dividend_series,
)

# 类型集合、重放状态与四路输出装配落在 `trade_timeline_replay`（#3625 职责下沉：
# 本文件体量已冻结，把「重放细节」拆出去而不是提基线）。本文件只留编排。
# 存储单位与复权换算落在 `trade_timeline_values`。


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

    summary **由 ``build_timeline_summary`` 生成，不在这里手写第二份**（#3625）：
    新增字段（如 ``current_avg_cost_acc_yuan``）时手写的那份必然漏，漏了不会报错
    ——空态的键会缺失，前端读到的是 ``undefined`` 而不是「没有数据」。
    """
    return {
        'symbol': (symbol or '').strip().upper(),
        'points': [],
        'cost_line': [],
        'contributions': [],
        'profit_line': [],
        'summary': build_timeline_summary(ReplayState(), None, None),
    }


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


def _replay_transactions(
    transactions: List[Transaction],
    cum_dividends: CumDividendSeries,
) -> Tuple[ReplayState, Optional[dt.date], Optional[dt.date]]:
    """按有效交易日重放流水，返回累计状态与首 / 末流水日（#3625 拆出）。

    独立成函数是为让 ``build_trade_timeline`` 不因「复权序列入参 + 状态初始化」
    顶穿 87 行的函数体量基线（``guard_service_size``）；口径与拆分前逐字一致。
    """
    state = ReplayState(cum_dividends=cum_dividends)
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

        contribution_cents = apply_money_flow(
            state,
            txn_type,
            qty=qty,
            amount_cents=amount_cents,
            fee_cents=fee_cents,
            cost_before_cents=cost_before_cents,
        )
        if contribution_cents is None:
            continue

        append_replay_outputs(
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

    return state, first_day, last_day


def build_trade_timeline(
    db: Session,
    *,
    symbol: str,
    family_id: int,
    ledger_id: Optional[int] = None,
    cum_dividends: Optional[CumDividendSeries] = None,
) -> Dict:
    """重放该产品（可选单账户）的全量流水，输出交易点 + 成本线 + 贡献明细 + 累计收益。

    Args:
        db: **user 域**会话（transactions / positions 都在 user 域）。
        symbol: 产品代码（任意入口形态，变体收敛由 symbol_scope 负责）。
        family_id: 家庭 ID（数据隔离）。
        ledger_id: 可选，只重放某一账户的流水。
        cum_dividends: 累积分红序列（#3625，由调用方从 **market 域** ``daily_worth``
            取，``trade_timeline_values.load_cum_dividend_series``）；缺省 = 无分红
            标的，叠加层输出退化为原值。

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
    state, first_day, last_day = _replay_transactions(transactions, cum_dividends or EMPTY_CUM_DIVIDEND)
    summary = build_timeline_summary(state, first_day, last_day)

    return {
        'symbol': code,
        'points': state.points,
        'cost_line': state.cost_line,
        'contributions': state.contributions,
        # #2857：补齐为逐日阶梯（口径与 WHY 见 `_extend_profit_line_daily`）
        'profit_line': _extend_profit_line_daily(state.profit_line, today_shanghai()),
        'summary': summary,
    }


def build_trade_timeline_for_request(
    symbol: str,
    *,
    family_id: int,
    ledger_id: Optional[int] = None,
) -> Dict:
    """请求级编排：market 域取复权序列 + user 域重放（#3625）。

    放在 service 而不是视图：视图层体量已冻结（``check_view_thickness`` 基线
    638 行），而「跨两个域各开一个只读会话」是编排、不是 HTTP 事实——视图只剩
    「是否登录 → 调本函数 → 组信封」。

    两个会话**串行**开启：先在 market 取完序列再进 user 重放，不长时间同时持有
    两条连接（重放本身不需要 market 的任何东西）。
    """
    with closing(db_f.market_session_factory()()) as market_db:
        cum_dividends = load_cum_dividend_series(market_db, symbol)
    with closing(db_f.user_session_factory()()) as db:
        return build_trade_timeline(
            db,
            symbol=symbol,
            family_id=family_id,
            ledger_id=ledger_id,
            cum_dividends=cum_dividends,
        )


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
