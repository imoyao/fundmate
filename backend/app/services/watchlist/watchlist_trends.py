# -*- coding: utf-8 -*-
"""自选列表迷你走势的数据组装（`/api/watchlist/trends/`，#990 / #1864）。

## 为什么单独成模块

端点此前内联了一段「`OF.` 前缀才查 `daily_worth`」的过滤（源 CNB #1864 实测）：

    fund_symbols = [s for s in symbols if s.upper().startswith('OF.')]  # 反例：of-prefix-allow

而自选表存的是**裸 6 位码**（`core/venues.py`：OTC → 裸码，禁止加前缀），前端
传的也是裸码 ⇒ 该 filter **永远匹配不到** ⇒ `daily_worth` 一次都没查 ⇒
场外基金走势列恒为 `--`。

判据必须落在**行自己声明的场所**（`watchlist.venue` / `asset_type`）上，不能按
代码形态猜——裸 6 位码在别处是场内股票码空间（`000651` 既是格力电器也是某只
货基），按形态猜会撞号（同 `core/venues.py` 的「禁止猜交易所」）。

## 取数口径（与产品详情页 `product_trend.fetch_product_trend` 对齐）

- 场内 / 指数：`price_history.close`（未复权，与「添加后涨幅」同源）；
- 场外基金：`daily_worth`，优先 **累计净值 `acc_nav`**、缺失回退 `unit_nav`
  （单位净值遇现金分红除息跳空，画出来是假暴跌，#2171）；
- 键用**调用方传入的原样 symbol**（前端按 symbol 回查），不再拼 `OF.` 前缀。
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Iterable

from sqlalchemy.orm import Session

from app.core.symbol_utils import bare_code
from app.core.venues import OTC, venue_of_row
from app.domains.funds.models import DailyWorth
from app.domains.positions.models import Position
from app.domains.price_history.models import PriceHistory
from app.domains.watchlist.models import WatchlistItem
from app.services.common.position_scope import active_holdings

#: 单次请求 symbols 上限（端点契约，防单次请求过量）
MAX_SYMBOLS = 50
#: days 限幅（闭区间）
MIN_DAYS = 5
MAX_DAYS = 250


def _otc_symbols(db: Session, symbols: list[str]) -> set[str]:
    """挑出**场外基金** symbol：按自选 / 持仓行声明的场所判定，不按代码形态猜。

    判据优先级同 `core/venues.venue_of_row`（显式 venue > 场内货基特例 >
    asset_type 缺省）。两张表都查（自选行可能没有 venue 列值，持仓行只有
    asset_type）；任一处判成 OTC 即算——多算无害（查不到净值的 code 自然空），
    少算会让基金行又回到「恒 `--`」。
    """
    if not symbols:
        return set()
    out: set[str] = set()
    rows = (
        db.query(WatchlistItem.symbol, WatchlistItem.asset_type, WatchlistItem.venue)
        .filter(WatchlistItem.symbol.in_(symbols))
        .all()
    )
    for symbol, asset_type, venue in rows:
        if venue_of_row(symbol, asset_type, venue) == OTC:
            out.add(symbol)
    for symbol, asset_type in (
        active_holdings(db.query(Position.symbol, Position.asset_type)).filter(Position.symbol.in_(symbols)).all()
    ):
        if venue_of_row(symbol, asset_type) == OTC:
            out.add(symbol)
    return out


def build_trends(db: Session, symbols: Iterable[str], days: int) -> dict[str, list[float]]:
    """批量取近 ``days`` 日价序列，返回 ``{symbol: [值, …]}``（时间升序）。

    无数据的 symbol 不出现在返回字典中（前端据此降级 `--`）；
    取不到价的点跳过（不填 0，0 会被画成「跌到底」）。
    """
    symbols = [s for s in symbols if s][:MAX_SYMBOLS]
    if not symbols:
        return {}
    start = date.today() - timedelta(days=days)

    rows = (
        db.query(PriceHistory.symbol, PriceHistory.close)
        .filter(PriceHistory.symbol.in_(symbols), PriceHistory.trade_date >= start)
        .order_by(PriceHistory.symbol.asc(), PriceHistory.trade_date.asc())
        .all()
    )
    trends: dict[str, list[float]] = {}
    for symbol, close in rows:
        if close is None:
            continue
        trends.setdefault(symbol, []).append(round(close, 4))

    # 场外基金：daily_worth 的 fund_code 是**裸 6 位码**（入库侧没有 OF. 前缀）
    otc = _otc_symbols(db, symbols)
    code_to_symbol: dict[str, str] = {}
    for symbol in otc:
        code = bare_code(symbol)
        if code:
            code_to_symbol[code] = symbol
    if not code_to_symbol:
        return trends

    nav_rows = (
        db.query(DailyWorth.fund_code, DailyWorth.acc_nav, DailyWorth.unit_nav)
        .filter(DailyWorth.fund_code.in_(list(code_to_symbol)), DailyWorth.date >= start)
        .order_by(DailyWorth.fund_code.asc(), DailyWorth.date.asc())
        .all()
    )
    for fund_code, acc_nav, unit_nav in nav_rows:
        value = acc_nav if acc_nav is not None else unit_nav
        if value is None:
            continue
        trends.setdefault(code_to_symbol[fund_code], []).append(round(float(value), 4))
    return trends
