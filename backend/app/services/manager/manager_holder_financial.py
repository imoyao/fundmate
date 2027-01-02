# -*- coding: utf-8 -*-
"""经理事实层 P0 维度③④：持有人结构 + 财务利润与费用（#4165 → P5-2 #4181 → P6-1 #4194 补源）。

## 数据源演进

P0 落地时本地库没有定期报告数据，两块恒为 `unavailable` / `null`。#4181 新增
`fund_holder_structure`（F10 `cyrjg`）与 `fund_profit_statement`（F10 `lrfpb`）两张源表；
#4194 新增 `fund_periodic_report_metrics`（半年报/年报正文 §3/§7/§8），补齐持有人户数、
户均份额、经理自持区间、盈利投资者占比、本期加权平均净值利润率、份额变动与交易成交总额。
**P0 字段契约保持不变**，`coverage` / `available` / `reason` / `basis` 语义一致，
缺数仍显式 `null` + `reason`，不填 0、不估算。

## 口径边界（别混用）

- `fees`：`fee_ratios` 的年化**费率快照**（%），不是本期实际支出；
- `actual_fees`：`fund_profit_statement` 的**本期实际计提金额**（元）；
- `trading_fee_ratio`：本期交易费用 ÷ 同报告期末净资产（%），缺分母时保持 `null` + `reason`；
- `annualized_total_cost_pct`：本期费用合计（利润表「二、费用」，含管理人报酬 / 托管费 / 销售服务费 /
  交易费用 / 利息支出 / 其他费用）÷ 同报告期末净资产 × 年化系数（半年报 ×2、年报 ×1）
  （#4215）；分子 / 分母缺失或报告期非半年报 / 年报时保持 `null` + `reason`；
- `manager_holding_ratio`：定期报告仅按**万份区间**披露基金经理自持，不给精确占比，
  显式 `null` + `reason`，区间原文见 `manager_holding`，**不以员工持有冒充经理自持**；
- `weighted_avg_nav_profit_rate`（本期加权平均净值利润率，基金层面资金加权近似口径）
  与 `nav_growth_rate`（份额净值增长率，时间加权口径）分列，不互相冒充；
- 用户账户层面 XIRR 属另一口径，不在此块内。
"""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

#: 运作费率三类（fee_ratios.fee_type）
FEE_TYPES = ('management', 'custody', 'sales_service')

_HOLDER_REASON = '本地无持有人结构数据源（半年报/年报的机构与个人持有比例、经理自持、内部员工持有均未采集）'
_STATEMENT_REASON = '本地无基金定期报告财务数据（本期利润、已实现收益、公允价值变动、交易费用均未采集）'
_MANAGER_HOLDING_REASON = '基金经理个人自持比例未披露（定期报告仅按万份区间披露），不以内部员工持有比例代替'
_MANAGER_HOLDING_DASH_REASON = '定期报告 §8.4 基金经理自持区间披露为「-」（无区间或当期未持有），不折算占比、不填 0'
_TRADING_FEE_REASON = '交易费用占净资产比需要同报告期规模数据，分母缺失或交易费用未披露'
_PERIODIC_REASON = '本地无半年报/年报正文扩展指标（持有人户数、经理自持区间、盈利投资者占比、加权利润率等未采集）'
_PB_REASON = '买入/卖出/清仓/期末持仓加权 PB 与卖出兑现盈亏率需个股级历史估值与买入成本，本地仅有成交总额'
_PB_WEIGHTED_REASON = (
    '买入 / 卖出 / 清仓 / 期末持仓加权 PB 需个股级历史估值与逐笔买入成本，公开定期报告仅有成交总额与十大持仓快照'
)
_PB_REALIZED_REASON = '卖出兑现盈亏率需逐笔卖出成本，公开定期报告仅披露成交总额，未披露逐笔成本'
_TOTAL_COST_BASIS = (
    '年化总成本率 = 本期费用合计（利润表「二、费用」，含管理人报酬 / 托管费 / 销售服务费 / '
    '交易费用 / 利息支出 / 其他费用）÷ 同报告期末净资产 × 年化系数（半年报 ×2、年报 ×1）'
)
_TOTAL_COST_NO_STATEMENT = '本地无定期报告利润表，年化总成本不给值'
_TOTAL_COST_NO_EXPENSE = '利润表费用合计缺失，年化总成本不给值'
_TOTAL_COST_NO_ASSETS = '同报告期期末净资产缺失或非正，年化总成本率不给值'
_TOTAL_COST_FREQ = '报告期非半年报 / 年报，无法年化，年化总成本率不给值'


def _model(name: str):
    from app.domains.funds import models  # noqa: PLC0415

    return getattr(models, name)


def _latest(db: Session, model, fund_code: str, report_date: Optional[date] = None):
    if not fund_code:
        return None
    query = db.query(model).filter(model.fund_code == fund_code)
    if report_date is not None:
        query = query.filter(model.report_date == report_date)
    return query.order_by(model.report_date.desc()).first()


def _num(value: Any) -> Optional[float]:
    return None if value is None else float(value)


def _iso(value: Any) -> Optional[str]:
    return value.isoformat() if hasattr(value, 'isoformat') else None


def _first(*values: Any) -> Any:
    return next((v for v in values if v is not None), None)


def _manager_holding(row) -> Optional[Dict[str, Any]]:
    """定期报告 §8.4 的基金经理自持区间（万份），开放区间上限为 `None`。"""
    if row is None or not row.manager_holding_range or row.manager_holding_range == '-':
        return None
    return {
        'period': _iso(row.report_date),
        'range_text': row.manager_holding_range,
        'unit': '万份',
        'lower_wan': _num(row.manager_holding_lower_wan),
        'upper_wan': _num(row.manager_holding_upper_wan),
        'manager_name': row.manager_name,
        'source': '定期报告持有份额区间表',
        'art_code': row.art_code,
        'reason': None,
    }


def _value(row, key: str) -> Any:
    return None if row is None else getattr(row, key, None)


def _holder_extras(p_row, period: date) -> Dict[str, Any]:
    """定期报告正文 §8 扩展字段（`p_row` 为 None 时全 null）。"""
    exec_range = _value(p_row, 'executive_holding_range')
    return {
        'holder_accounts': _value(p_row, 'holder_accounts'),
        'avg_shares_per_account': _num(_value(p_row, 'avg_shares_per_account')),
        'employee_shares': _num(_value(p_row, 'employee_shares')),
        'profitable_investor_ratio': _num(_value(p_row, 'profitable_investor_ratio')),
        'manager_holding': _manager_holding(p_row),
        'executive_holding': (
            {'period': period.isoformat(), 'range_text': exec_range, 'unit': '万份'} if exec_range else None
        ),
        'periodic_source': (
            {
                'art_code': _value(p_row, 'art_code'),
                'report_title': _value(p_row, 'report_title'),
                'parse_version': _value(p_row, 'parse_version'),
            }
            if p_row is not None
            else None
        ),
    }


def _aligned(row, period: date):
    return row if row is not None and row.report_date == period else None


def build_holder_structure(db: Session, fund_code: Optional[str]) -> Dict[str, Any]:
    """维度③：持有人结构，按报告期对齐 F10 `cyrjg` 与定期报告正文扩展指标。"""
    base: Dict[str, Any] = {
        'coverage': 'unavailable',
        'available': False,
        'period': None,
        'institution_ratio': None,
        'retail_ratio': None,
        'manager_holding_ratio': None,
        'employee_holding_ratio': None,
        'reason': _HOLDER_REASON,
        'basis': '字段口径为占基金总份额比例；数据源未接入，不得用估算或 0 回填',
        'holder_accounts': None,
        'avg_shares_per_account': None,
        'employee_shares': None,
        'profitable_investor_ratio': None,
        'manager_holding': None,
        'manager_holding_reason': _MANAGER_HOLDING_REASON,
        'executive_holding': None,
        'periodic_source': None,
    }
    if not fund_code:
        return base

    holder_row = _latest(db, _model('FundHolderStructure'), fund_code)
    periodic_row = _latest(db, _model('FundPeriodicReportMetrics'), fund_code)
    dates = [r.report_date for r in (holder_row, periodic_row) if r is not None]
    if not dates:
        return base
    period = max(dates)
    h_row, p_row = _aligned(holder_row, period), _aligned(periodic_row, period)
    institution = _first(_value(p_row, 'institution_share_ratio'), _value(h_row, 'institution_ratio'))
    retail = _first(_value(p_row, 'retail_share_ratio'), _value(h_row, 'retail_ratio'))
    employee_ratio = _first(_value(p_row, 'employee_share_ratio'), _value(h_row, 'employee_holding_ratio'))
    extras = _holder_extras(p_row, period)
    has_extras = any(v is not None for k, v in extras.items() if k != 'periodic_source')
    complete_ratio = institution is not None and retail is not None
    has_ratio = institution is not None or retail is not None
    coverage = 'available' if complete_ratio else ('partial' if has_ratio or has_extras else 'unavailable')
    holding_reason = (
        _MANAGER_HOLDING_DASH_REASON
        if p_row is not None and _value(p_row, 'manager_holding_range') == '-'
        else _MANAGER_HOLDING_REASON
    )
    return {
        **base,
        'coverage': coverage,
        'available': coverage != 'unavailable',
        'period': period.isoformat(),
        'institution_ratio': _num(institution),
        'retail_ratio': _num(retail),
        'employee_holding_ratio': _num(employee_ratio),
        'reason': _HOLDER_REASON if coverage == 'unavailable' else holding_reason,
        'manager_holding_reason': holding_reason,
        'basis': '持有人比例/内部员工持有来自定期报告 F10 cyrjg 与正文 §8.1/§8.3；经理自持仅披露万份区间，不折算占比',
        **extras,
    }


def _load_fees(db: Session, fund_code: str) -> Dict[str, Any]:
    """读管理费 / 托管费 / 销售服务费（`fee_ratios` 存小数，出口转百分数）。"""
    from app.domains.funds.models import FeeRatio  # noqa: PLC0415

    rows = (
        db.query(FeeRatio.fee_type, FeeRatio.rate, FeeRatio.updated_at)
        .filter(FeeRatio.fund_code == fund_code, FeeRatio.fee_type.in_(FEE_TYPES))
        .all()
    )
    by_type: Dict[str, Any] = {}
    latest_ts = None
    for fee_type, rate, updated_at in rows:
        if rate is None:
            continue
        by_type[fee_type] = float(rate) * 100.0
        if updated_at is not None and (latest_ts is None or updated_at > latest_ts):
            latest_ts = updated_at
    management = by_type.get('management')
    custody = by_type.get('custody')
    sales = by_type.get('sales_service')
    complete = None not in (management, custody, sales)
    return {
        'available': bool(by_type),
        'complete': complete,
        'management_fee_pct': None if management is None else round(management, 4),
        'custody_fee_pct': None if custody is None else round(custody, 4),
        'sales_service_fee_pct': None if sales is None else round(sales, 4),
        'total_operating_fee_pct': round(management + custody + sales, 4) if complete else None,
        'snapshot_at': latest_ts.isoformat() if latest_ts is not None else None,
        'reason': None if complete else '管理费/托管费/销售服务费三项未齐全，合计年化费率不给值',
    }


def _trading_fee_ratio(db: Session, row) -> Optional[float]:
    """交易费用 ÷ 同报告期期末净资产（%）；缺分母则不估算。"""
    if row.trading_fee is None:
        return None
    from app.domains.funds.models import FundScaleHistory  # noqa: PLC0415

    scale = (
        db.query(FundScaleHistory.net_assets)
        .filter(FundScaleHistory.fund_code == row.fund_code, FundScaleHistory.report_date == row.report_date)
        .first()
    )
    if scale is None or scale[0] is None or float(scale[0]) <= 0:
        return None
    return round(float(row.trading_fee) / (float(scale[0]) * 1e8) * 100.0, 4)


def _net_assets_yi(db: Session, fund_code: str, report_date: date) -> Optional[float]:
    from app.domains.funds.models import FundScaleHistory  # noqa: PLC0415

    value = (
        db.query(FundScaleHistory.net_assets)
        .filter(FundScaleHistory.fund_code == fund_code, FundScaleHistory.report_date == report_date)
        .scalar()
    )
    return None if value is None else float(value)


def _annualized_total_cost(db: Session, row) -> Dict[str, Any]:
    """年化总成本率：本期费用合计 ÷ 同报告期末净资产 × 年化系数（#4215）。"""
    if row is None:
        return {
            'period': None,
            'total_expense_yuan': None,
            'net_assets_yi': None,
            'annualization_factor': None,
            'annualized_total_cost_pct': None,
            'basis': _TOTAL_COST_BASIS,
            'reason': _TOTAL_COST_NO_STATEMENT,
        }
    period = row.report_date
    expenses = _num(row.total_expenses)
    assets = _net_assets_yi(db, row.fund_code, period)
    factor = 2.0 if period.month == 6 else (1.0 if period.month == 12 else None)
    pct = None
    reason = None
    if factor is None:
        reason = _TOTAL_COST_FREQ
    elif expenses is None:
        reason = _TOTAL_COST_NO_EXPENSE
    elif assets is None or assets <= 0:
        reason = _TOTAL_COST_NO_ASSETS
    else:
        pct = round(expenses / (assets * 1e8) * 100.0 * factor, 4)
    return {
        'period': period.isoformat(),
        'total_expense_yuan': expenses,
        'net_assets_yi': assets,
        'annualization_factor': factor,
        'annualized_total_cost_pct': pct,
        'basis': _TOTAL_COST_BASIS,
        'reason': reason,
    }


def _scale_decomposition(db: Session, fund_code: str, statement_row, periodic_row) -> Optional[Dict[str, Any]]:
    """期初净资产 → 本期利润 → 净申赎倒轧 → 期末净资产，附份额申赎明细。"""
    if statement_row is None and periodic_row is None:
        return None
    period = statement_row.report_date if statement_row is not None else periodic_row.report_date
    p_row = periodic_row if periodic_row is not None and periodic_row.report_date == period else None
    begin_yi = _net_assets_yi(db, fund_code, date(period.year - 1, 12, 31))
    end_yi = _net_assets_yi(db, fund_code, period)
    profit = statement_row.net_profit if statement_row is not None else None
    net_subscription_yi = None
    if None not in (begin_yi, end_yi, profit):
        net_subscription_yi = round(end_yi - begin_yi - float(profit) / 1e8, 4)
    sub = _num(p_row and p_row.subscribe_shares)
    red = _num(p_row and p_row.redeem_shares)
    net_shares = round(sub - red, 2) if None not in (sub, red) else None
    return {
        'period': period.isoformat(),
        'begin_net_assets_yi': begin_yi,
        'end_net_assets_yi': end_yi,
        'period_profit_yuan': _num(profit),
        'net_subscription_implied_yi': net_subscription_yi,
        'begin_shares': _num(p_row and p_row.begin_shares),
        'subscribe_shares': sub,
        'redeem_shares': red,
        'end_shares': _num(p_row and p_row.end_shares),
        'net_share_change': net_shares,
        'basis': '净资产单位亿元、利润单位元；净申赎为「期末净资产−期初净资产−本期利润」倒轧值（含分红等其他权益变动影响），非直接披露',
        'reason': None if net_subscription_yi is not None else '期初/期末净资产或本期利润缺失，无法给出净申赎倒轧值',
    }


def _trading_discipline(db: Session, periodic_row) -> Optional[Dict[str, Any]]:
    """定期报告 §7.3 成交总额与年化单边换手（分母缺失显式留空）。"""
    if periodic_row is None or (periodic_row.stock_buy_cost is None and periodic_row.stock_sell_income is None):
        return None
    buy = _num(periodic_row.stock_buy_cost)
    sell = _num(periodic_row.stock_sell_income)
    period = periodic_row.report_date
    years = 0.5 if period.month == 6 else 1.0
    assets = _net_assets_yi(db, periodic_row.fund_code, period)
    turnover = None
    if assets and assets > 0 and None not in (buy, sell):
        turnover = round(min(buy, sell) / (assets * 1e8 * years) * 100.0, 2)
    return {
        'period': period.isoformat(),
        'stock_buy_cost': buy,
        'stock_sell_income': sell,
        'annualized_side_turnover_pct': turnover,
        'weighted_pb': None,
        'sell_realized_pnl_rate': None,
        'basis': '成交总额来自定期报告 §7.3；年化单边换手 = min(买入成本, 卖出收入) ÷ (期末净资产 × 报告期年数)',
        'reason': None if turnover is not None else '同报告期期末净资产或买入/卖出成交总额缺失，年化单边换手不给值',
        'unavailable_reason': _PB_REASON,
        'field_reasons': {
            'weighted_pb': _PB_WEIGHTED_REASON,
            'sell_realized_pnl_rate': _PB_REALIZED_REASON,
        },
    }


def build_profit_fees(db: Session, fund_code: Optional[str]) -> Dict[str, Any]:
    """维度④：财务利润与费用，含定期报告正文扩数（资金加权 vs 时间加权分列）。"""
    base: Dict[str, Any] = {
        'coverage': 'unavailable',
        'available': False,
        'period': None,
        'period_profit': None,
        'realized_profit': None,
        'fair_value_change': None,
        'trading_fee_ratio': None,
        'statement_reason': _STATEMENT_REASON,
        'fees': None,
        'actual_fees': None,
        'reason': None,
        'basis': '利润与费用金额为定期报告口径（元）；fees 为年化费率快照，actual_fees 为本期实际计提，二者不混用',
        'annualized_total_cost_pct': None,
        'annualized_total_cost': None,
        'weighted_avg_nav_profit_rate': None,
        'nav_growth_rate': None,
        'return_caliber_note': '本期加权平均净值利润率为基金层面持有人资金加权近似口径；份额净值增长率为时间加权口径，二者分列不混用；用户账户 XIRR 另属账户口径',
        'scale_decomposition': None,
        'trading_discipline': None,
        'periodic_source': None,
    }
    if not fund_code:
        return {**base, 'reason': '无可分析的在管基金'}
    fees = _load_fees(db, fund_code)
    row = _latest(db, _model('FundProfitStatement'), fund_code)
    periodic_row = _latest(db, _model('FundPeriodicReportMetrics'), fund_code)
    aligned_periodic = (
        _latest(db, _model('FundPeriodicReportMetrics'), fund_code, row.report_date)
        if row is not None
        else periodic_row
    )
    if row is None:
        periodic_ok = aligned_periodic is not None and any(
            getattr(aligned_periodic, key) is not None
            for key in ('weighted_avg_nav_profit_rate', 'nav_growth_rate', 'stock_buy_cost', 'stock_sell_income')
        )
        coverage = 'partial' if (fees['available'] or periodic_ok) else 'unavailable'
        total_cost = _annualized_total_cost(db, None)
        return {
            **base,
            'coverage': coverage,
            'available': fees['available'] or periodic_ok,
            'fees': fees,
            'reason': _STATEMENT_REASON if coverage == 'unavailable' else None,
            'statement_reason': _STATEMENT_REASON,
            'annualized_total_cost_pct': total_cost['annualized_total_cost_pct'],
            'annualized_total_cost': total_cost,
            'weighted_avg_nav_profit_rate': _num(aligned_periodic and aligned_periodic.weighted_avg_nav_profit_rate),
            'nav_growth_rate': _num(aligned_periodic and aligned_periodic.nav_growth_rate),
            'scale_decomposition': _scale_decomposition(db, fund_code, None, aligned_periodic),
            'trading_discipline': _trading_discipline(db, aligned_periodic),
            'periodic_source': (
                {'art_code': aligned_periodic.art_code, 'report_title': aligned_periodic.report_title}
                if aligned_periodic
                else None
            ),
        }

    trading_ratio = _trading_fee_ratio(db, row)
    total_cost = _annualized_total_cost(db, row)
    actual = {
        'period': row.report_date.isoformat(),
        'unit': 'CNY',
        'management_fee': _num(row.management_fee),
        'custody_fee': _num(row.custody_fee),
        'sales_service_fee': _num(row.sales_service_fee),
        'trading_fee': _num(row.trading_fee),
    }
    return {
        **base,
        'coverage': 'available',
        'available': True,
        'period': row.report_date.isoformat(),
        'period_profit': _num(row.net_profit),
        'realized_profit': _num(row.investment_income),
        'fair_value_change': _num(row.fair_value_change),
        'trading_fee_ratio': trading_ratio,
        'statement_reason': None,
        'fees': fees,
        'actual_fees': actual,
        'reason': _TRADING_FEE_REASON if trading_ratio is None else None,
        'annualized_total_cost_pct': total_cost['annualized_total_cost_pct'],
        'annualized_total_cost': total_cost,
        'weighted_avg_nav_profit_rate': _num(aligned_periodic and aligned_periodic.weighted_avg_nav_profit_rate),
        'nav_growth_rate': _num(aligned_periodic and aligned_periodic.nav_growth_rate),
        'scale_decomposition': _scale_decomposition(db, fund_code, row, aligned_periodic),
        'trading_discipline': _trading_discipline(db, aligned_periodic),
        'periodic_source': (
            {'art_code': aligned_periodic.art_code, 'report_title': aligned_periodic.report_title}
            if aligned_periodic
            else None
        ),
    }


__all__ = ['FEE_TYPES', 'build_holder_structure', 'build_profit_fees']
