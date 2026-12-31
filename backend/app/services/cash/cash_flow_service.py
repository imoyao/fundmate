# -*- coding: utf-8 -*-
"""资金流动：账户级 #2616 / 组合级 #2681 / 家庭级 2026-11-27（作用域解析见 `cash_flow_scope`）。

## 这个模块解决什么

账户详情页此前只有持仓与占比，用户回答不了「这个账户我一共投进去多少、取出来多少、
现在值多少、到底赚了多少」。收益率回答不了这个问题（收益率高不代表投入规模合适），
只有资金流动能回答。

## 三层事实，别混

| 指标 | 来源 | 口径 |
|---|---|---|
| 累计入金 / 出金 / 净投入 | `cashflow_layers` 的 L1（`deposit` / `withdraw`） | **自开户以来**（累计语义不随区间变） |
| 逐笔流水 / 月度柱状 | 同上，按 `start_date`~`end_date` 过滤 | 区间视图 |
| 期末市值 | `pnl_calendar.build_daily_pnl_series` 的日净资产末值 | 与收益日历同源，不另算 |
| 现金残差 | `cashflow_layers.totals['cash_residual']` | **推导值**（不是对账单） |
| 累计收益 | `期末资产 − 净投入` | 期末资产 = 期末市值 + 现金残差 |

**为什么「累计」不跟着区间走**：带着区间算「累计入金」，用户把时间切到本月就会看到
「累计入金 0」，那不是他要的「我一共投了多少」。区间只影响列表与月度柱状，累计永远自
开户以来——这一点必须在页面上写明，否则同一屏两个「累计」会打架。

**为什么净值线不含现金残差**：`pnl_calendar` 的净资产是持仓市值口径（现金不落表，见
#2616 边界）。曲线加不上它，故现金残差单列在 totals 里，页面必须注明「净值线为持仓
市值，现金残差 XX 元未计入曲线」——两线差额（净投入线 vs 净值线）不等于累计收益时，
差额恰好是现金残差 + 未实现盈亏的口径差，说清楚比强行对齐更重要。
"""

import datetime as dt
from collections import OrderedDict
from typing import Optional

from app.core.time_utils import today_shanghai
from app.services.common.cash_flow_scope import daily_series, derive_asset_totals, latest_market_value, resolve_scope
from app.services.common.scope import INCEPTION, first_investment_date
from app.services.performance import cashflow_layers

#: 缺省区间长度（天）：与 pnl-calendar 的缺省口径保持一致的量级（近一年）
DEFAULT_RANGE_DAYS = 365


def _parse_date(value: Optional[str]) -> Optional[dt.date]:
    """YYYY-MM-DD → date；None / 空串 → None。格式错抛出 ValueError（由视图层转 400）。"""
    if value in (None, ''):
        return None
    try:
        return dt.date.fromisoformat(str(value))
    except ValueError as exc:
        raise ValueError(f'日期格式应为 YYYY-MM-DD，收到 {value!r}') from exc


def _flow_payload(flow: dict) -> dict:
    """L1 流水 → 页面消费形态（金额已是元，方向用 `in` / `out` 不用符号）。"""
    direction = 'in' if flow['txn_type'] == 'deposit' else 'out'
    return {
        'date': flow['date'].isoformat(),
        'direction': direction,
        'amount': round(flow['amount'], 2),
        'asset_type': flow.get('asset_type'),
        'symbol': flow.get('symbol'),
    }


def _monthly(l1_flows: list, start: dt.date, end: dt.date) -> list:
    """按月上卷入金 / 出金（只出现在区间内的月份，缺月不补 0——补 0 会被读成「当月没动」）。"""
    buckets: 'OrderedDict[str, dict]' = OrderedDict()
    month = dt.date(start.year, start.month, 1)
    while month <= end:
        key = month.strftime('%Y-%m')
        buckets[key] = {'month': key, 'deposit': 0.0, 'withdraw': 0.0, 'net': 0.0}
        month = dt.date(month.year + (month.month == 12), (month.month % 12) + 1, 1)

    for flow in l1_flows:
        key = flow['date'].strftime('%Y-%m')
        if key not in buckets:
            continue
        if flow['txn_type'] == 'deposit':
            buckets[key]['deposit'] += flow['amount']
        else:
            buckets[key]['withdraw'] += flow['amount']

    result = []
    for item in buckets.values():
        item['deposit'] = round(item['deposit'], 2)
        item['withdraw'] = round(item['withdraw'], 2)
        item['net'] = round(item['deposit'] - item['withdraw'], 2)
        result.append(item)
    return result


def _net_worth_series(days: list, inception_flows: list, start: dt.date) -> list:
    """日净资产 + 累计净投入阶梯线（同一天多条流水先合并，避免同 x 多点）。

    `cumulative` 必须带上**区间起点之前**的累计净投入：旧实现从 0 起只累加窗口内
    流水，切到近一年时阶梯线从 0 起步，而 `totals.net_invested` 是「自开户以来」
    的累计值——同一屏两个「累计」打架，全周期复盘更是完全失真。
    """
    by_day: dict = {}
    for flow in inception_flows:
        delta = flow['amount'] if flow['txn_type'] == 'deposit' else -flow['amount']
        by_day[flow['date']] = by_day.get(flow['date'], 0.0) + delta

    cumulative = sum(delta for day, delta in by_day.items() if day < start)
    series = []
    for day in days:
        day_date = dt.date.fromisoformat(day['date'])
        cumulative += by_day.get(day_date, 0.0)
        series.append(
            {
                'date': day['date'],
                'net_worth': day.get('net_worth'),
                'cum_net_invested': round(cumulative, 2),
                'state': day.get('state'),
            }
        )
    return series


def build_cash_flow(
    db,
    family_id: int,
    *,
    ledger_id: Optional[int] = None,
    portfolio_id: Optional[int] = None,
    scope: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
) -> dict:
    """资金流动汇总（家庭级 / 账户级 / 组合级，口径见 `docs/spec/cashflow-layers.md`）。

    Args:
        ledger_id: 账户级口径；必须属于当前家庭（跨家庭 `ValueError`，不泄漏存在性）。
        portfolio_id: 组合级口径（#2681）；成员账本集合的唯一出口
            `services/common/scope.member_ledger_ids`（含组合存在性 / 归属校验）。
        scope: 显式作用域 `ledger` / `family` / `portfolio`（2026-11-27 加家庭级；家庭级只能
            这样请求，缺省时按传入的 id 推断以兼容旧调用点）。自洽校验在 `cash_flow_scope`。
        start_date / end_date: 区间视图（逐笔流水 / 月度柱状 / 净值曲线）；累计指标不受影响。
            缺省 end = 今日（上海），start = end − 365 天。
            `start_date='inception'` ⇒ 起点为作用域内最早一笔资金流水（含入金），
            即「投资以来」全周期；无流水时回落到缺省 365 天。

    作用域三选一（三级对照表见 `cash_flow_scope` 模块 docstring）：同传 `ledger_id` 与
    `portfolio_id` 抛 `ValueError`；两个都不传且没给 `scope=family` 也抛——**不设隐式默认**。

    ## 组合级为什么要一次传入全部成员账本

    `cashflow_layers.pair_internal_transfers` 识别「家庭内账户互转」的条件之一是
    **两笔分属集合内不同账户**：单账户调用天然配不上（A 的出金在 A 的集合里没有对手），
    所以账户级是「各记各的」；组合级一次传全集，A→B 的划转被配对剔除、净额为 0。
    两者并不矛盾——正是这一点让「Σ 账户 ≡ 组合」成立（账户级各记 −1 万 / +1 万，
    相加为 0，等于组合级的抵消结果）。

    组合级净值曲线走 `performance.twr.build_portfolio_daily_pnl_series`（Σ 成员日序列，
    None 传播：任一成员某日缺数据 ⇒ 组合该日整体置缺），与 TWR 组合口径同源，
    不在这里另写一套合并。

    返回（金额均为元）::

        {'scope': 'ledger'|'family'|'portfolio', 'ledger_id', 'portfolio_id', 'start_date',
         'end_date', 'first_txn_date',
         'totals': {'deposit','withdraw','net_invested','cash_residual',
                    'market_value','end_asset','total_return','has_deposit_record'},
         'external_flows': [{'date','direction','amount','asset_type','symbol'}],
         'monthly': [{'month','deposit','withdraw','net'}],
         'net_worth_series': [{'date','net_worth','cum_net_invested','state'}]}
    """
    # 三级作用域解析（含 id 自洽校验 / 账户归属 / 组合成员集合）全部在 cash_flow_scope，
    # 本函数只消费结果：`member_ids` 是流水聚合的集合口径。
    scope_name, member_ids = resolve_scope(db, family_id, ledger_id=ledger_id, portfolio_id=portfolio_id, scope=scope)

    end = _parse_date(end_date) or today_shanghai()
    # 「投资以来」起点按作用域解析一次，既用于区间左界也回带给前端：
    # 前端不必先发一次请求拿 first_txn_date 再发第二次（冷启动鸡生蛋）。
    inception_start = first_investment_date(db, family_id, ledger_id=ledger_id, portfolio_id=portfolio_id)
    if start_date == INCEPTION:
        start = (
            dt.date.fromisoformat(inception_start) if inception_start else end - dt.timedelta(days=DEFAULT_RANGE_DAYS)
        )
    else:
        start = _parse_date(start_date) or (end - dt.timedelta(days=DEFAULT_RANGE_DAYS))
    if start > end:
        raise ValueError('start_date 不能晚于 end_date')

    # 累计口径：自开户以来（只截到 end）。`include_cash_equivalents=True`：L1 是**外部
    # 资金流**，入金不该因为记在「现金 / 货基」账户上被丢掉（默认 False 是给 XIRR 的）。
    inception = cashflow_layers.build_layers(
        db, member_ids, family_id=family_id, end_date=end, include_cash_equivalents=True
    )
    # 区间口径：列表与月度柱状
    ranged = cashflow_layers.build_layers(
        db, member_ids, family_id=family_id, start_date=start, end_date=end, include_cash_equivalents=True
    )

    totals_raw = inception['totals']
    # 内部互转（组合级才会命中）：totals 已经剔除，逐笔 / 月度 / 曲线也必须同样剔除，
    # 否则出现「列表 2 笔、总额只算 1 笔」的对不上（#2681）。
    inception_l1 = [flow for flow in inception['l1'] if not flow.get('internal_transfer')]
    ranged_l1 = [flow for flow in ranged['l1'] if not flow.get('internal_transfer')]
    has_deposit = any(flow['txn_type'] == 'deposit' for flow in inception_l1)

    # 家庭级 / 账户级同走 pnl_calendar（家庭级就是 ledger_id=None），组合级 Σ 成员
    series = daily_series(
        db,
        family_id,
        scope_name,
        ledger_id=ledger_id,
        portfolio_id=portfolio_id,
        start_date=start.isoformat(),
        end_date=end.isoformat(),
    )

    days = series.get('days') or []
    market_value = latest_market_value(days)

    # 现金残差 / 期末资产 / 累计收益按作用域分档（家庭级不推导现金残差，见 cash_flow_scope）
    derived = derive_asset_totals(scope_name, totals_raw, market_value)

    return {
        'scope': scope_name,
        'ledger_id': ledger_id,
        'portfolio_id': portfolio_id,
        'start_date': start.isoformat(),
        'end_date': end.isoformat(),
        'first_txn_date': inception_start,
        'totals': {
            'deposit': float(totals_raw['deposit']),
            'withdraw': float(totals_raw['withdraw']),
            'net_invested': derived['net_invested'],
            # 推导值：缺流水会偏，页面须注明「推导」；家庭级为 null（不推导）
            'cash_residual': derived['cash_residual'],
            'market_value': round(market_value, 2),
            'end_asset': derived['end_asset'],
            'total_return': derived['total_return'],
            # 没有入金流水 ⇒ 净投入恒 0，页面不能把「0」当成「没赚钱」，要提示补录
            'has_deposit_record': has_deposit,
        },
        'external_flows': [_flow_payload(flow) for flow in ranged_l1],
        'monthly': _monthly(ranged_l1, start, end),
        'net_worth_series': _net_worth_series(days, inception_l1, start),
        'coverage': {
            'has_any_price': series.get('has_any_price'),
            'days': len(days),
            'missing_nav_days': sum(1 for day in days if day.get('net_worth') is None),
            'amount_unit': 'yuan',
            'cash_residual_is_derived': scope_name != 'family',
        },
    }


def build_ledger_cash_flow(
    db,
    family_id: int,
    ledger_id: int,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
) -> dict:
    """账户级薄包装（保留旧调用点 / 旧测试的入口，实现已并到 :func:`build_cash_flow`）。"""
    return build_cash_flow(db, family_id, ledger_id=ledger_id, start_date=start_date, end_date=end_date)
