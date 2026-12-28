# -*- coding: utf-8 -*-
"""经理事实层 P0 维度③④：持有人结构 + 财务利润与费用（#4165 → P5-2 #4181 补源）。

## 数据源演进

P0 落地时本地库没有定期报告数据，两块恒为 `unavailable` / `null`。#4181 新增
`fund_holder_structure`（F10 `cyrjg`）与 `fund_profit_statement`（F10 `lrfpb`）两张源表，
本模块改为读源表最新报告期；**字段契约保持不变**，`coverage` / `available` / `reason` /
`basis` 语义一致，缺数仍显式 `null` + `reason`，不填 0、不估算。

## 口径边界（别混用）

- `fees`：`fee_ratios` 的年化**费率快照**（%），不是本期实际支出；
- `actual_fees`：`fund_profit_statement` 的**本期实际计提金额**（元）；
- `trading_fee_ratio`：本期交易费用 ÷ 同报告期末净资产（%），缺分母时保持 `null` + `reason`；
- `manager_holding_ratio`：F10 无基金经理自持比例，显式 `null` + `reason`，不拿内部持有比例冒充。
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

#: 运作费率三类（fee_ratios.fee_type）
FEE_TYPES = ('management', 'custody', 'sales_service')

_HOLDER_REASON = '本地无持有人结构数据源（半年报/年报的机构与个人持有比例、经理自持、内部员工持有均未采集）'
_STATEMENT_REASON = '本地无基金定期报告财务数据（本期利润、已实现收益、公允价值变动、交易费用均未采集）'
_MANAGER_HOLDING_REASON = '天天基金 F10 未披露基金经理个人自持比例，不以内部员工持有比例代替'
_TRADING_FEE_REASON = '交易费用占净资产比需要同报告期规模数据，分母缺失或交易费用未披露'


def _holder_model():
    from app.domains.funds.models import FundHolderStructure  # noqa: PLC0415

    return FundHolderStructure


def _profit_model():
    from app.domains.funds.models import FundProfitStatement  # noqa: PLC0415

    return FundProfitStatement


def _latest(db: Session, model, fund_code: str):
    if not fund_code:
        return None
    return db.query(model).filter(model.fund_code == fund_code).order_by(model.report_date.desc()).first()


def _num(value: Any) -> Optional[float]:
    return None if value is None else float(value)


def build_holder_structure(db: Session, fund_code: Optional[str]) -> Dict[str, Any]:
    """维度③：持有人结构。无源表 ⇒ 全字段 null + `coverage=unavailable`。"""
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
    }
    row = _latest(db, _holder_model(), fund_code)
    if row is None:
        return base
    return {
        'coverage': 'available',
        'available': True,
        'period': row.report_date.isoformat(),
        'institution_ratio': _num(row.institution_ratio),
        'retail_ratio': _num(row.retail_ratio),
        'manager_holding_ratio': None,
        'employee_holding_ratio': _num(row.employee_holding_ratio),
        'reason': _MANAGER_HOLDING_REASON,
        'basis': '定期报告持有人结构（天天基金 F10 cyrjg）；内部持有比例对应内部员工持有，经理自持无源留空',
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


def build_profit_fees(db: Session, fund_code: Optional[str]) -> Dict[str, Any]:
    """维度④：财务利润与费用。

    优先读 `fund_profit_statement` 最新报告期；`fees` 与 `actual_fees` 分列，
    不把年化费率快照当成本期实际计提金额。
    """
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
        'basis': '利润与费用金额为定期报告口径（元）；fees 为年化费率快照，actual_fees 为本期实际计提，二者不混用',
    }
    if not fund_code:
        return {**base, 'reason': '无可分析的在管基金'}
    fees = _load_fees(db, fund_code)
    row = _latest(db, _profit_model(), fund_code)
    if row is None:
        coverage = 'partial' if fees['available'] else 'unavailable'
        return {
            **base,
            'coverage': coverage,
            'available': fees['available'],
            'fees': fees,
            'reason': None if fees['available'] else _STATEMENT_REASON,
        }

    trading_ratio = _trading_fee_ratio(db, row)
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
    }


__all__ = ['FEE_TYPES', 'build_holder_structure', 'build_profit_fees']
