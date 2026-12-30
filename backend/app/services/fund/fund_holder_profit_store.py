# -*- coding: utf-8 -*-
"""持有人结构与利润表的**唯一写入口**（P5-2 #4181）。

与 `fund_scale_history_store.save_scale_history` 同口径：按 `(fund_code, report_date)`
覆盖式 upsert，重复跑无副作用；每次只提交一只基金，让单只失败不回滚已成功的那批。
金额单位为元、比例单位为百分数，均按上游原文落库，不做换算、不填 0。
"""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, Iterable, Tuple

from sqlalchemy.orm import Session

from app.domains.funds.models import FundHolderStructure, FundProfitStatement

_HOLDER_FIELDS = (
    'institution_ratio',
    'retail_ratio',
    'employee_holding_ratio',
    'total_shares_yi',
)
_PROFIT_FIELDS = (
    'total_income',
    'investment_income',
    'fair_value_change',
    'total_expenses',
    'management_fee',
    'custody_fee',
    'sales_service_fee',
    'trading_fee',
    'total_profit',
    'income_tax',
    'net_profit',
)


def _as_date(value: Any) -> date:
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def _upsert(
    db: Session,
    model,
    fund_code: str,
    rows: Iterable[Dict[str, Any]],
    fields: Tuple[str, ...],
    source: str,
    commit: bool,
) -> Tuple[int, int]:
    # 上游按年份拉取时相邻年份会重叠报告期；先按报告期去重（保留最后一条），
    # 再逐条 flush，避免同批重复键撞唯一索引。
    dedup: Dict[date, Dict[str, Any]] = {}
    for item in rows:
        dedup[_as_date(item['report_date'])] = item
    inserted = updated = 0
    for report_date, item in dedup.items():
        row = db.query(model).filter(model.fund_code == fund_code, model.report_date == report_date).first()
        values = {field: item.get(field) for field in fields}
        if row is None:
            db.add(model(fund_code=fund_code, report_date=report_date, source=source, **values))
            inserted += 1
        else:
            for field, value in values.items():
                setattr(row, field, value)
            row.source = source
            updated += 1
        db.flush()
    if commit:
        db.commit()
    return inserted, updated


def save_holder_structure(
    db: Session, fund_code: str, rows: Iterable[Dict[str, Any]], *, commit: bool = True
) -> Tuple[int, int]:
    """按 `(fund_code, report_date)` 幂等写入持有人结构。"""
    return _upsert(db, FundHolderStructure, fund_code, rows, _HOLDER_FIELDS, 'em_f10_cyrjg', commit)


def save_profit_statement(
    db: Session, fund_code: str, rows: Iterable[Dict[str, Any]], *, commit: bool = True
) -> Tuple[int, int]:
    """按 `(fund_code, report_date)` 幂等写入利润表。"""
    return _upsert(db, FundProfitStatement, fund_code, rows, _PROFIT_FIELDS, 'em_f10_lrfpb', commit)


__all__ = ['save_holder_structure', 'save_profit_statement']
