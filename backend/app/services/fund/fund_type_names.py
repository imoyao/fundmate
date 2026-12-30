# -*- coding: utf-8 -*-
"""基金小类名批量查表（`funds.fund_type_id → fund_types.name`，自选行 `fund_type`，源 CNB #1864）。

## 为什么需要它

自选列表行只下发 `type_label`（= `TYPE_LABELS[asset_type]`），基金行的值恒是
**大类**「基金」——用户看不出是股票型 / 混合型 / 指数型（#1864 用户反馈）。
小类名在 `funds → fund_types`（**同属 market 域**，可同语句 join），与「持仓聚合页的
类型筛选 Tab」是同一份数据（`position_aggregation.fund_types_by_symbol` 同口径）。

## 边界

- 只读、无副作用；名录未收录该基金 / `fund_type_id` 为空时**不出键**（调用方保持
  `None`，前端回退大类标签——不编造第二套映射，也绝不猜「6 位码 = 基金」）；
- 入参是**裸 6 位码**（`funds.fund_code` 的存储形态），带前缀的 symbol 须先 `bare_code`；
- 单条 IN 查询，按批查齐（调用方传整页 / 整组 codes）。
"""

from __future__ import annotations

from typing import Iterable

from sqlalchemy.orm import Session

from app.core.symbol_utils import bare_code
from app.domains.funds.models import Fund, FundType


def lookup_fund_type_names(db: Session, codes: Iterable[str]) -> dict[str, str]:
    """批量取「基金代码 → 小类名」（未收录的不出键）。"""
    bare = sorted({bare_code(c) for c in codes if c and bare_code(c)})
    if not bare:
        return {}
    rows = (
        db.query(Fund.fund_code, FundType.name)
        .join(FundType, Fund.fund_type_id == FundType.id)
        .filter(Fund.fund_code.in_(bare), FundType.name.isnot(None))
        .all()
    )
    return {code: name for code, name in rows if name}


__all__ = ['lookup_fund_type_names']
