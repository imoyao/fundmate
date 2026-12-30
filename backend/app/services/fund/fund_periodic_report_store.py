# -*- coding: utf-8 -*-
"""基金定期报告正文扩展指标的**唯一写入口**（P6-1 #4194）。

按 `(fund_code, report_date)` 覆盖式 upsert，与 `fund_holder_profit_store` 同口径：
单只提交让失败不拖垮整批；比例 %、区间 万份、金额 元均按报告原文落库，不换算、
不填 0、不估算。解析器未给出的字段写 `None`，覆盖旧值时同步清空。
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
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


def _same_value(stored: Any, incoming: Any) -> bool:
    """SQLite Numeric 回读为 Decimal，与解析出的 float 比较时按数值等价。"""
    if isinstance(stored, Decimal) and isinstance(incoming, (int, float)):
        return float(stored) == float(incoming)
    return stored == incoming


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


#: 同花顺轻通道只补这两项报告截止日比例，不碰正文已解析的其它字段。
_THs_FILL_FIELDS = ('institution_share_ratio', 'retail_share_ratio')
_THs_SOURCE = 'ths_f10_holder'


def fill_periodic_report_holder_ratio(
    db: Session, fund_code: str, rows: Iterable[Dict[str, Any]], *, commit: bool = True
) -> Tuple[int, int]:
    """用同花顺机构/个人比例补定期报告指标表的空位，返回 `(inserted, updated)`。

    与 `save_periodic_report_metrics` 的**覆盖式**语义不同，本函数是**补空式**：
    - 已有同报告期行：只填当前为 `None` 的比例字段，不覆盖正文解析值，也不改 `source` / `art_code`；
    - 无同报告期行：新建仅含这两项比例的行，标注 `source='ths_f10_holder'`，其余字段显式 `NULL`；
    - 缺失值保持 `None`，不填 0、不估算；重复调用无副作用。
    """
    dedup: Dict[date, Dict[str, Any]] = {}
    for item in rows:
        if item.get('report_date'):
            dedup[_as_date(item['report_date'])] = item
    inserted = updated = 0
    for report_date, item in dedup.items():
        values = {field: item.get(field) for field in _THs_FILL_FIELDS}
        if all(value is None for value in values.values()):
            continue
        row = (
            db.query(FundPeriodicReportMetrics)
            .filter(
                FundPeriodicReportMetrics.fund_code == fund_code, FundPeriodicReportMetrics.report_date == report_date
            )
            .first()
        )
        if row is None:
            db.add(
                FundPeriodicReportMetrics(
                    fund_code=fund_code,
                    report_date=report_date,
                    source=_THs_SOURCE,
                    **values,
                )
            )
            inserted += 1
        else:
            changed = False
            for field, value in values.items():
                if value is not None and getattr(row, field) is None:
                    setattr(row, field, value)
                    changed = True
            if changed:
                updated += 1
        db.flush()
    if commit:
        db.commit()
    return inserted, updated


#: 证监会 PDF 通道（#4222）：只补空位，绝不用 PDF 解析值覆盖东财正文已解析值；
#: 同花顺轻通道留下的「占比占位行」则升级为完整正文指标行。
_CSRC_SOURCE = 'csrc_eid_pdf'
_THS_SOURCE = 'ths_f10_holder'
_FILLABLE_FIELDS = tuple(f for f in _FIELDS if f not in ('source', 'art_code', 'report_title', 'parse_version'))
_META_FIELDS = ('art_code', 'report_title', 'parse_version')


def _merge_csrc_row(row: FundPeriodicReportMetrics, item: Dict[str, Any], values: Dict[str, Any]) -> bool:
    """同报告期已有行：`em_notice_report` 只补空；`ths/csrc` 行按正文合计口径自洽。"""
    changed = False
    authoritative = row.source in (_THS_SOURCE, _CSRC_SOURCE)
    for field, value in values.items():
        if value is None:
            continue
        stored = getattr(row, field)
        if stored is not None and not (authoritative and not _same_value(stored, value)):
            continue
        setattr(row, field, value)
        changed = True
    if authoritative:
        for field in _META_FIELDS:
            value = item.get(field)
            if value is not None and not _same_value(getattr(row, field), value):
                setattr(row, field, value)
                changed = True
        if row.source != _CSRC_SOURCE:
            row.source = _CSRC_SOURCE
            changed = True
    return changed


def save_csrc_periodic_report_metrics(
    db: Session, fund_code: str, rows: Iterable[Dict[str, Any]], *, commit: bool = True
) -> Tuple[int, int]:
    """用证监会 PDF 解析行**补空式**写入定期报告指标表，返回 `(inserted, updated)`。

    - 无同报告期行：新建 `source='csrc_eid_pdf'` 的完整行，缺失字段显式 `None`；
    - 已有 `em_notice_report` 行：仅填当前为 `None` 的指标字段，保留原 `source` /
      `art_code` / `report_title` / `parse_version`；
    - 已有 `ths_f10_holder` 占比占位行：同花顺占比为「主份额类别」口径，与正文
      A+C 合计不可混用，故升级为 `csrc_eid_pdf` 正文行时以解析值替换占位比例，
      并补上 `art_code` / `report_title` / `parse_version`；
    - 重复调用无副作用，缺失不填 0、不估算。
    """
    dedup: Dict[date, Dict[str, Any]] = {}
    for item in rows:
        if item.get('report_date'):
            dedup[_as_date(item['report_date'])] = item
    inserted = updated = 0
    for report_date, item in dedup.items():
        values = {field: item.get(field) for field in _FILLABLE_FIELDS}
        row = (
            db.query(FundPeriodicReportMetrics)
            .filter(
                FundPeriodicReportMetrics.fund_code == fund_code, FundPeriodicReportMetrics.report_date == report_date
            )
            .first()
        )
        if row is None:
            if all(value is None for value in values.values()):
                continue
            meta = {field: item.get(field) for field in _META_FIELDS}
            db.add(
                FundPeriodicReportMetrics(
                    fund_code=fund_code,
                    report_date=report_date,
                    source=_CSRC_SOURCE,
                    **meta,
                    **values,
                )
            )
            inserted += 1
        else:
            if _merge_csrc_row(row, item, values):
                updated += 1
        db.flush()
    if commit:
        db.commit()
    return inserted, updated


__all__ = ['save_periodic_report_metrics', 'fill_periodic_report_holder_ratio', 'save_csrc_periodic_report_metrics']
