# -*- coding: utf-8 -*-
"""经理事实层 P0 维度③④：持有人结构 + 财务利润与费用（#4165）。

## 为什么这两块大概率是 `coverage=unavailable`

本地库目前**没有**基金定期报告（半年报/年报）的持有人结构与利润表数据源：

- 持有人结构（机构占比 / 个人占比 / 经理自持 / 内部员工持有）无表、无 job；
- 财务利润（本期利润 / 已实现收益 / 公允价值变动 / 交易费用率）无表、无 job；
- 唯一能拿到的费用是 `fee_ratios` 里的管理费 / 托管费 / 销售服务费（`fund_fee_sync`
  同步，实测仅 4 只基金有该三类费率），它是**费率快照**、不是本期实际计提金额。

故本模块**不估算、不填 0**：字段显式 `null`，`coverage` 与 `reason` 如实说明缺哪一块；
费率三项齐全时给 `fees` 子块并标 `coverage=partial`。等采集链路补齐后只需改 build_*
的取数，不改字段契约。
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

#: 运作费率三类（fee_ratios.fee_type）
FEE_TYPES = ('management', 'custody', 'sales_service')

_HOLDER_REASON = '本地无持有人结构数据源（半年报/年报的机构与个人持有比例、经理自持、内部员工持有均未采集）'
_STATEMENT_REASON = '本地无基金定期报告财务数据（本期利润、已实现收益、公允价值变动、交易费用均未采集）'


def build_holder_structure() -> Dict[str, Any]:
    """维度③：持有人结构。无源表 ⇒ 全字段 null + `coverage=unavailable`。"""
    return {
        'coverage': 'unavailable',
        'available': False,
        'institution_ratio': None,
        'retail_ratio': None,
        'manager_holding_ratio': None,
        'employee_holding_ratio': None,
        'reason': _HOLDER_REASON,
        'basis': '字段口径为占基金总份额比例；数据源未接入，不得用估算或 0 回填',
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


def build_profit_fees(db: Session, fund_code: Optional[str]) -> Dict[str, Any]:
    """维度④：财务利润与费用。

    利润类字段恒为 null（无数据源）；费用只给 `fee_ratios` 的费率快照，
    不给「本期实际计提」——两者语义不同，混用会把快照当实际支出。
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
        'basis': '利润与费用金额为定期报告口径；本块仅能给费率快照，金额类字段缺源为 null',
    }
    if not fund_code:
        return {**base, 'reason': '无可分析的在管基金'}
    fees = _load_fees(db, fund_code)
    coverage = 'partial' if fees['available'] else 'unavailable'
    return {
        **base,
        'coverage': coverage,
        'available': fees['available'],
        'fees': fees,
        'reason': None if fees['available'] else _STATEMENT_REASON,
    }


__all__ = ['FEE_TYPES', 'build_holder_structure', 'build_profit_fees']
