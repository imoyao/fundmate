# -*- coding: utf-8 -*-
"""场外基金确认日计算的服务编排（#3592）。

视图只做 HTTP 编排：把「判定 QDII → 调日期工具 → 反推实际净值日」这段业务规则
收在本模块，避免 `utils/views.py` 顶穿视图厚度基线（lines 107 / max_func 38）。
"""

from __future__ import annotations

from datetime import date

from app.core.trading_calendar import next_trading_day
from app.core.utils import get_confirm_date
from app.services.common.qdii_classifier import resolve_qdii_fund_types
from app.services.fund.fund_utils import normalize_fund_code


def compute_fund_confirm_dates(
    db,
    trade_date: date,
    *,
    symbol: str = '',
    explicit_fund_type: str = '',
    is_after_15: bool = False,
) -> dict[str, str]:
    """返回 ``{'actual_trade_date', 'confirm_date', 'fund_type'}``。

    fund_type 判定：显式指定优先；否则按 symbol 查 funds 官方简称（#3592）。
    两者都缺时按 domestic（保持旧行为，不猜）。
    """
    fund_type = explicit_fund_type or 'domestic'
    if not explicit_fund_type and symbol:
        code = normalize_fund_code(symbol)
        fund_type = 'qdii' if resolve_qdii_fund_types([code], db).get(code) else 'domestic'

    confirm_date = get_confirm_date(trade_date, fund_type=fund_type, is_after_15=is_after_15)

    # 实际净值日（用于拉净值）：15:00 后顺延一开盘日；否则就是交易日。
    actual_trade_date = next_trading_day(trade_date) if is_after_15 else trade_date

    return {
        'actual_trade_date': actual_trade_date.isoformat(),
        'confirm_date': confirm_date.isoformat(),
        'fund_type': fund_type,
    }
