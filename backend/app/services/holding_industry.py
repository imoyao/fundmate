# -*- coding: utf-8 -*-
"""持仓行逐股补申万一级行业（详情页持仓明细 / 经理前十大重仓共用）。

复用 ``product_industry_profile._load_sw1``（同一张 sw1 读取，勿另写一份）：
- 只补 ``industry_code`` / ``industry_name``，不改既有字段；
- 无映射（港股 / 北交所 / 海外 / 未覆盖）置 ``None``，**不猜行业**；
- ``stock_code`` 查询前统一走 ``bare_code`` 归一（与穿透聚合同口径，裸码/带前缀均可命中）。
"""

from __future__ import annotations

from typing import Any, Dict, List

from sqlalchemy.orm import Session

from app.core.symbol_utils import bare_code
from app.services.product.product_industry_profile import _load_sw1


def attach_sw1_industry(db: Session, rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """原地给持仓行补 ``industry_code`` / ``industry_name``（申万一级），返回同一列表。"""
    if not rows:
        return rows
    codes = [bare_code(str(r.get('stock_code') or '')) for r in rows]
    mapping = _load_sw1(db, codes)
    for row, code in zip(rows, codes):
        mapped = mapping.get(code) if code else None
        row['industry_code'] = mapped[0] if mapped else None
        row['industry_name'] = (mapped[1] or None) if mapped else None
    return rows
