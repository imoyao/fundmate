# -*- coding: utf-8 -*-
"""指数官方估值（中证口径）的「最近一条非空值」读取。

## 为什么单独成模块

``index_profile.py`` 在 services 体量基线里是冻结的（177 行 / max_func 70 /
max_cc 19，只减不增）。2026-12-18 实测发现「只取最新一行」会把有值读成空：

    沪深300 最新行（source=csindex+htbr）pe_1 / dividend_yield_1 为空，
    而前一日中证官方两列有值 → 详情页 PE 与股息率从数字变成「—」。

修法是**逐字段回落最近一条非空行**，但若内联进 ``build_index_profile``，
行数与圈复杂度双双超基线。故把这段读路径下沉到本模块，主函数只留一次调用。

## 口径纪律

- 只认中证官方列 ``pe_1`` / ``dividend_yield_1``；华泰增强列（``pe_ttm`` /
  ``dividend_ratio``）是另一套口径，**不可顶替**（分位已按乐咕口径单算）。
- 两列可能落在不同日期：返回的 ``valuation_date`` 取两者中**较早**的日期，
  避免用较新日期把旧值说成当日值。
- 一行都没有时三项全 ``None``，由前端降级「—」，不编造占位。
"""

from __future__ import annotations

from typing import Any, Optional, Tuple

from sqlalchemy.orm import Session

from app.domains.indices.models import IndexValuation


def _latest_with(db: Session, code: str, column: Any) -> Optional[IndexValuation]:
    """该指数在 ``column`` 非空的前提下最新的一行（无则 None）。"""
    return (
        db.query(IndexValuation)
        .filter(IndexValuation.index_code == code, column.isnot(None))
        .order_by(IndexValuation.trade_date.desc())
        .first()
    )


def latest_official_valuation(db: Session, code: str) -> Tuple[Optional[float], Optional[float], Optional[str]]:
    """返回 ``(pe, dividend_yield, valuation_date)``，逐字段回落最近非空行。

    Args:
        db: market 域会话（``index_valuations`` 属 market 域）。
        code: 裸 6 位指数码。
    """
    pe_row = _latest_with(db, code, IndexValuation.pe_1)
    dy_row = _latest_with(db, code, IndexValuation.dividend_yield_1)

    pe = float(pe_row.pe_1) if pe_row is not None and pe_row.pe_1 is not None else None
    dividend_yield = (
        float(dy_row.dividend_yield_1) if dy_row is not None and dy_row.dividend_yield_1 is not None else None
    )
    dates = [r.trade_date for r in (pe_row, dy_row) if r is not None and r.trade_date is not None]
    valuation_date = min(dates).isoformat() if dates else None
    return pe, dividend_yield, valuation_date


__all__ = ['latest_official_valuation']
