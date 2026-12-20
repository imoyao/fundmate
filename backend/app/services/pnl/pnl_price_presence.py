# -*- coding: utf-8 -*-
"""取价窗口的存在性诊断：`no_price_ids` / `latest_price_date` / `coverage`（#1926 → 拆出）。

## 为什么单独成文件

`pnl_calendar.py` 的体量被 `scripts/guard_service_size.py` 冻结（只减不增），
D98 现金腿接线需要几个行的预算，故把这三只**与日循环无关**的诊断函数搬到本叶子：
它们只依赖 models 与 `core.venues`，**不** import `pnl_calendar`（后者 import 本模块，
单向依赖）。`pnl_calendar` 仍以原名再导出，调用方（`today_pnl` / 测试）不用改。
"""

from __future__ import annotations

import datetime as dt
from typing import Dict, List, Optional, Tuple

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.venues import EXCHANGE, OTC, venue_of_row
from app.domains.funds.models import DailyWorth
from app.domains.positions.models import Position
from app.domains.price_history.models import PriceHistory


def _price_code_sets(decision_positions: List[Position]) -> Tuple[set, set]:
    """按场所拆出要查的基金代码 / 场内代码（判定集是家庭级全量）。"""
    otc_codes: set = set()
    ex_symbols: set = set()
    for p in decision_positions:
        symbol = (p.symbol or '').strip()
        if not symbol:
            continue
        venue = venue_of_row(symbol, p.asset_type)
        if venue == OTC:
            otc_codes.add(symbol)
        elif venue == EXCHANGE:
            ex_symbols.add(symbol)
    return otc_codes, ex_symbols


def _price_presence(
    db: Session,
    decision_positions: List[Position],
    start: dt.date,
    end: dt.date,
) -> Tuple[set, Optional[dt.date]]:
    """`(整段无价格序列的持仓 id 集合, 区间内最新价格日)`。

    窗口 = `[start - 1, end]`，与现算取价的 `scan_start..end` **逐字一致**——
    `no_price_ids` 的语义是「这段窗口内有无价格序列」，窗口一变答案就变。

    **为什么不复用 `price_series` 推导**（#1926）：物化读只取尾段的价格行，
    前段的 `price_series` 对它是空的；拿它推会让同一个问题在「缓存命中」与
    「缓存未命中」时给出不同答案。等价性是一行恒等式::

        bool(fund_nav.get(code))  ⟺  该代码在窗口内有行  ⟺  MAX(date) 组存在

    只回 `code -> MAX(date)` 一行/代码，走 `(fund_code, date)` / `(symbol, trade_date)`
    唯一索引，成本 O(代码数) 而非 O(代码数 × 天数)——所以缓存全命中时，
    `coverage` / `latest_price_date` 这两个区间级字段仍能廉价算出来，
    不必为了诊断字段把全量价格行再拉一遍。
    """
    decision_start = start - dt.timedelta(days=1)
    otc_codes, ex_symbols = _price_code_sets(decision_positions)

    otc_latest: Dict[str, dt.date] = {}
    if otc_codes:
        otc_latest = dict(
            db.query(DailyWorth.fund_code, func.max(DailyWorth.date))
            .filter(
                DailyWorth.fund_code.in_(otc_codes),
                DailyWorth.date >= decision_start,
                DailyWorth.date <= end,
            )
            .group_by(DailyWorth.fund_code)
            .all()
        )
    ex_latest: Dict[str, dt.date] = {}
    if ex_symbols:
        ex_latest = dict(
            db.query(PriceHistory.symbol, func.max(PriceHistory.trade_date))
            .filter(
                PriceHistory.symbol.in_(ex_symbols),
                PriceHistory.trade_date >= decision_start,
                PriceHistory.trade_date <= end,
            )
            .group_by(PriceHistory.symbol)
            .all()
        )

    no_price_ids: set = set()
    latest: Optional[dt.date] = None
    for p in decision_positions:
        symbol = (p.symbol or '').strip()
        venue = venue_of_row(symbol, p.asset_type)
        if venue == OTC:
            matched = otc_latest.get(symbol)
        elif venue == EXCHANGE:
            matched = ex_latest.get(symbol)
        else:
            matched = None
        if matched is None:
            no_price_ids.add(p.id)
        elif latest is None or matched > latest:
            latest = matched
    return no_price_ids, latest


def _coverage(positions: List[Position], no_price_ids: set) -> dict:
    """按本作用域自己的持仓报覆盖率（`no_price_ids` 是家庭级全集，须按持仓过滤）。"""
    unpriced = sum(1 for p in positions if p.id in no_price_ids)
    return {
        'total_positions': len(positions),
        'priced_positions': len(positions) - unpriced,
        'unpriced_positions': unpriced,
    }


__all__ = ['_coverage', '_price_code_sets', '_price_presence']
