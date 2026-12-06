# -*- coding: utf-8 -*-
"""卖出前兜底：**导入一批成交单时**，判断「场内没有这笔份额，是不是从场外转来的」。

设计依据：``docs/working-notes/lof-arbitrage-entry-flow-2026-12-06.md`` §4（D152 第 4 点）。

## 为什么落在「导入」而不是「手动卖出表单」

手动卖出的入口在 ``position_sell_command.prepare_sell``：持仓不存在直接
``raise ValueError('指定的持仓不存在')``，且表单 ``form.positionId`` 是必填项——
**用户选不到持仓就提交不出去**，所以「卖出份额 > 场内可解释份额」在那里没有触发点。
孤儿卖出只在导入路径产生（``process_orphan_sell_or_withdraw``），真库那笔
161715（4556）就是从交割单导入时变成孤儿的。故兜底只能放在提交之前的那一步：
预览行确认前先问一句，确认后**先走真实转托管**再落卖出。

## 判据：四道门全部是必要条件，没有一道是充分条件

| # | 门 | 口径 |
|---|---|---|
| 1 | 场内确有挂牌 | :func:`~app.services.lof_transfer_todo.exchange_tradable_codes`（与 P1 同一函数） |
| 2 | 场外有余额 | 同 `ledger_id`、`venue=OTC`、`quantity>0`（净额） |
| 3 | 同码 | `strip_exchange_prefix(sell.symbol) == position.symbol`（不能用 `symbol_identity`：
它按设计把场内/场外当两个身份） |
| 4 | 时序 | 场外最近买入日 + 转托管在途（T+2）≤ 卖出日 |

再按**缺口**收窄：

    缺口 = 本次卖出份额 − 场内可解释份额

``缺口 ≤ 0`` ⇒ 正常场内卖出（不提示，否则误伤每笔正常卖出）；
``缺口 > 0`` 且四门有一门不过 ⇒ 不提示（仍然落孤儿，与既有行为一致）；
``缺口 > 0`` 且四门全过 ⇒ 给一条 proposal，前端确认后才补腿。

## 场内可解释份额为什么取「当前净额 + 批内先前买入」

设计原文写的是「场内该标的历史非成组买入之和（含已清仓）」。实测不能这么取：
卖过一轮的标的，历史买入之和仍等于最初那批，于是第二轮卖出会被算成「已解释」
而不提示——但那一轮份额早被卖掉了。改用**当前场内净额**（同账本同码持仓），
再加上同一批里排在它之前的买入（尚未落库、但确实已成交），才是「这批卖出在场内
能解释多少份额」的真实口径。

## 不做的事

- 不自动补腿：四门全过也不是充分条件——「场外 390 份是长期底仓、场内另买了 390 份
  但那天忘了记」同样满足四门。补腿会把一笔真实买入抹成转托管（成本平移、场所改写、
  现金流曲线说谎）。产出只能是「确认框 + 预填日期」。
- 不猜日期：转托管日期由用户确认，缺省取卖出前一个交易日（**可改**）。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Optional

from sqlalchemy import and_
from sqlalchemy.orm import Session

from app.core.money import Money
from app.core.symbol_utils import normalize_by_venue, strip_exchange_prefix
from app.core.time_utils import today_shanghai
from app.core.trading_calendar import CalendarCoverageError, is_trading_day, next_trading_day
from app.core.venues import EXCHANGE, OTC, venue_of_row
from app.domains.positions.models import Position
from app.services.lof_transfer_todo import (
    TRANSFER_LEAD_TRADING_DAYS,
    exchange_tradable_codes,
    latest_otc_buy_dates,
)

#: 只兜底「卖出」：买入 / 分红 / 转托管本身不会因缺份额变孤儿。
SELL_OP_TYPES = frozenset({'sell'})

#: 场内对这只标的**一笔买入都没有**——缺口整段都是场外来的（161715 就是这类）。
REASON_NO_BUY = 'no_exchange_buy'
#: 场内买过但不够——缺口可能漏记买入、也可能场外转入，必须让用户二选一。
REASON_PARTIAL = 'insufficient_exchange_buy'


@dataclass(frozen=True)
class _Row:
    """一批提交行里的**场内口径**行（卖出 / 买入都要，批内先买后卖要算进已解释份额）。"""

    index: int
    code: str
    name: str
    ledger_id: int
    op: str
    quantity: float
    day: date


def evaluate_sell_gaps(
    db: Session,
    family_id: int,
    rows: list,
    *,
    today: Optional[date] = None,
    visible_ledger_ids: Optional[set[int]] = None,
) -> dict:
    """返回 ``{'proposals': [...], 'as_of': 'YYYY-MM-DD'}``；无候选时 proposals 为空。

    只读：本函数不写库，也不改任何持仓——它回答的是「要不要问用户一句」。
    """
    day = today or today_shanghai()
    parsed = _parse_rows(rows, visible_ledger_ids)
    sells = [row for row in parsed if row.op in SELL_OP_TYPES]
    if not sells:
        return {'proposals': [], 'as_of': day.isoformat()}
    codes = {row.code for row in sells}
    tradable = exchange_tradable_codes(db, family_id, codes)
    held = _exchange_held(db, family_id, sells)
    otc = _otc_sources(db, family_id, sells)
    last_buys = latest_otc_buy_dates(db, family_id, codes)
    proposals = []
    for row in sells:
        item = _proposal_for(row, tradable, held, otc, last_buys, parsed, day)
        if item:
            proposals.append(item)
    return {'proposals': proposals, 'as_of': day.isoformat()}


def _parse_rows(rows: list, visible_ledger_ids: Optional[set[int]]) -> list[_Row]:
    """把「已提交的行」摘成场内口径候选（买入也留，用于算批内已解释份额）。

    场内口径的判据：行上 ``type='etf'``（券商交割单原样）**或**代码带 ``SZ/SH`` 前缀。
    两者都没有的卖出按场外赎回处理——它们本来就该落到 ``fund`` 持仓上。
    """
    out: list[_Row] = []
    for index, raw in enumerate(rows or []):
        if not isinstance(raw, dict):
            continue
        op = raw.get('op_type') or ''
        if op not in ('sell', 'buy'):
            continue
        ledger_id = raw.get('ledger_id')
        if not ledger_id or (visible_ledger_ids is not None and int(ledger_id) not in visible_ledger_ids):
            continue
        symbol = str(raw.get('symbol') or '')
        code = strip_exchange_prefix(symbol)
        if not (len(code) == 6 and code.isdigit()):
            continue
        exchange_row = symbol != code or (raw.get('type') or '') == 'etf'
        if not exchange_row:
            continue
        day = _as_date(raw.get('trade_date') or raw.get('confirm_date'))
        if not day:
            continue
        quantity = _to_float(raw.get('quantity'))
        if quantity <= 0:
            continue
        out.append(
            _Row(
                index=index,
                code=code,
                name=str(raw.get('name') or ''),
                ledger_id=int(ledger_id),
                op=op,
                quantity=quantity,
                day=day,
            )
        )
    return out


def _proposal_for(
    row: _Row,
    tradable: set[str],
    held: dict[tuple[int, str], int],
    otc: dict[tuple[int, str], Position],
    last_buys: dict[str, date],
    batch: list[_Row],
    today: date,
) -> Optional[dict]:
    """四道门 + 缺口收窄。返回 None = 不该问用户（正常卖出 / 不可能是转托管）。"""
    if row.code not in tradable:  # 门 1：场内可交易
        return None
    source = otc.get((row.ledger_id, row.code))  # 门 2 + 门 3：同账本、同码、有余额
    if source is None:
        return None
    explainable = _units_to_shares(held.get((row.ledger_id, row.code), 0)) + _prior_batch_buys(batch, row)
    gap = row.quantity - explainable
    if gap <= 0:
        return None
    last_buy = last_buys.get(row.code)  # 门 4：时序上可能已经转过来
    if not last_buy or not _transfer_window_passed(last_buy, row.day):  # 门 4：时序上可能已经转过来
        return None
    available = _units_to_shares(source.quantity or 0)
    return {
        'index': row.index,
        'symbol': row.code,
        'exchange_symbol': normalize_by_venue(row.code, EXCHANGE)[0] or row.code,
        'name': source.name or row.name,
        'ledger_id': row.ledger_id,
        'sell_date': row.day.isoformat(),
        'sell_quantity': row.quantity,
        'gap': round(gap, 4),
        'otc_position_id': source.id,
        'otc_quantity': round(available, 4),
        'transfer_quantity': round(min(gap, available), 4),
        'short_by': round(max(0.0, gap - available), 4),
        'reason': REASON_NO_BUY if explainable <= 0 else REASON_PARTIAL,
        'suggested_transfer_date': _suggest_transfer_date(row.day).isoformat(),
        'today': today.isoformat(),
    }


def _prior_batch_buys(batch: list[_Row], row: _Row) -> float:
    """同一批里排在**这条卖出之前**的同码买入（未落库，但确实已成交）。"""
    return sum(
        other.quantity
        for other in batch
        if other.op == 'buy' and other.code == row.code and other.ledger_id == row.ledger_id and other.index < row.index
    )


def _exchange_held(db: Session, family_id: int, sells: list[_Row]) -> dict[tuple[int, str], int]:
    """当前场内净额（最小单位），键 = (账本, 裸码)。"""
    ledgers = {row.ledger_id for row in sells}
    codes = {row.code for row in sells}
    positions = (
        db.query(Position).filter(and_(Position.family_id == family_id, Position.ledger_id.in_(list(ledgers)))).all()
    )
    held: dict[tuple[int, str], int] = {}
    for position in positions:
        if venue_of_row(position.symbol, position.asset_type) != EXCHANGE:
            continue
        code = strip_exchange_prefix(position.symbol or '')
        if code in codes:
            key = (int(position.ledger_id), code)
            held[key] = held.get(key, 0) + int(position.quantity or 0)
    return held


def _otc_sources(db: Session, family_id: int, sells: list[_Row]) -> dict[tuple[int, str], Position]:
    """同账本、同码、有余额的场外持仓（门 2 + 门 3），每个 (账本, 码) 取一行。"""
    ledgers = {row.ledger_id for row in sells}
    codes = {row.code for row in sells}
    positions = (
        db.query(Position).filter(and_(Position.family_id == family_id, Position.ledger_id.in_(list(ledgers)))).all()
    )
    out: dict[tuple[int, str], Position] = {}
    for position in positions:
        if (position.quantity or 0) <= 0:
            continue
        if venue_of_row(position.symbol, position.asset_type) != OTC:
            continue
        code = strip_exchange_prefix(position.symbol or '')
        if code in codes:
            out.setdefault((int(position.ledger_id), code), position)
    return out


def _transfer_window_passed(last_buy: date, sell_day: date) -> bool:
    """场外份额到账 + 转托管受理的窗口是否早于卖出日（门 4）。

    日历未覆盖时返回 False——**不猜**：判不出来就当不支持，宁可少提示也不编时序。
    """
    try:
        ready = next_trading_day(last_buy, delta_days=TRANSFER_LEAD_TRADING_DAYS)
    except CalendarCoverageError:
        return False
    return ready <= sell_day


def _suggest_transfer_date(sell_day: date) -> date:
    """缺省到账日 = 卖出日**前一个交易日**（可改）。两腿同日，早于卖出即可。"""
    probe = sell_day
    for _ in range(10):
        probe = date.fromordinal(probe.toordinal() - 1)
        if is_trading_day(probe):
            return probe
    return date.fromordinal(sell_day.toordinal() - 1)


def _units_to_shares(units: int) -> float:
    return Money.min_unit_to_shares(int(units or 0))


def _to_float(value) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _as_date(value) -> Optional[date]:
    if value is None:
        return None
    if hasattr(value, 'date'):
        return value.date()
    if isinstance(value, str):
        from datetime import datetime

        try:
            return datetime.strptime(value[:10], '%Y-%m-%d').date()
        except ValueError:
            return None
    return value if isinstance(value, date) else None


__all__ = [
    'REASON_NO_BUY',
    'REASON_PARTIAL',
    'SELL_OP_TYPES',
    'evaluate_sell_gaps',
]
