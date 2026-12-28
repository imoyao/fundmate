# -*- coding: utf-8 -*-
"""基金定期报告正文扩展指标的**唯一写入口**（P6-1 #4194）。

按 `(fund_code, report_date)` 覆盖式 upsert，与 `fund_holder_profit_store` 同口径：
单只提交让失败不拖垮整批；比例 %、区间 万份、金额 元均按报告原文落库，不换算、
不填 0、不估算。解析器未给出的字段写 `None`，覆盖旧值时同步清空。
"""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, Iterable, Tuple

from sqlalchemy.orm import Session

from app.domains.funds.models import FundPeriodicReportMetrics

_FIELDS = (
    'holder_accounts',
    'avg_shares_per_account',
    'institution_shares',
    'retail_shares',
    'institution_share_ratio',
    'retail_share_ratio',
    'employee_shares',
    'employee_share_ratio',
    'executive_holding_range',
    'manager_holding_range',
    'manager_holding_lower_wan',
    'manager_holding_upper_wan',
    'manager_name',
    'profitable_investor_ratio',
    'weighted_avg_nav_profit_rate',
    'nav_growth_rate',
    'begin_shares',
    'subscribe_shares',
    'redeem_shares',
    'end_shares',
    'stock_buy_cost',
    'stock_sell_income',
    'source',
    'art_code',
    'report_title',
    'parse_version',
)
_SOURCE = 'em_notice_report'


def _as_date(value: Any) -> date:
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def save_periodic_report_metrics(
    db: Session, fund_code: str, rows: Iterable[Dict[str, Any]], *, commit: bool = True
) -> Tuple[int, int]:
    """按 `(fund_code, report_date)` 幂等写入；返回 `(inserted, updated)`。"""
    dedup: Dict[date, Dict[str, Any]] = {}
    for item in rows:
        if item.get('report_date'):
            dedup[_as_date(item['report_date'])] = item
    inserted = updated = 0
    for report_date, item in dedup.items():
        values = {field: item.get(field) for field in _FIELDS}
        values['source'] = _SOURCE
        row = (
            db.query(FundPeriodicReportMetrics)
            .filter(
                FundPeriodicReportMetrics.fund_code == fund_code, FundPeriodicReportMetrics.report_date == report_date
            )
            .first()
        )
        if row is None:
            db.add(FundPeriodicReportMetrics(fund_code=fund_code, report_date=report_date, **values))
            inserted += 1
        else:
            for field, value in values.items():
                setattr(row, field, value)
            updated += 1
        db.flush()
    if commit:
        db.commit()
    return inserted, updated


__all__ = ['save_periodic_report_metrics']
