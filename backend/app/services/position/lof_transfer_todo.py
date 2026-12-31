# -*- coding: utf-8 -*-
"""LOF 套利 / 转托管的「待办」派生——**不建表**，全部由持仓 + 流水 + 证券名录推出。

设计依据：``docs/working-notes/lof-arbitrage-entry-flow-2026-12-06.md``。

## 为什么派生而不是建一张「套利单」

三种状态（待转托管 / 待卖出 / 已完结）都能从已有事实推出来：

    场外有余额 + 场内可交易 + 场内有痕迹或刚买过  → 待转托管
    场内行有余额 + 有 transfer 转入腿             → 待卖出
    两行皆 0                                     → 已完结（不出现在待办里）

建实体等于多一个会跟账务漂移的「真源」——转托管腿被手工删掉、持仓被重建、
导入覆盖之后，单子还在、账已经变了。派生没有这个窗口。

## 「场内可交易」这道门必须先过（实测 2026-12-06）

只按「场外有余额 + 场内无同码行」判，本机真库命中 **220 条**——等于把每一只
场外基金都列成待办，因为绝大多数基金**根本没有场内形态**。加一道「场内可交易」
门后：

| 判据 | 命中 |
|---|---|
| 场外有余额 + 场内无同码行 | 220 |
| 再加 `15x/16x` 深市基金代码段 | 4（含 3 只长期场外持有的 LOF） |
| 再加「场内有痕迹」（名录有场内行 / 场内有流水） | **1**（161715） |

故判据分三层，第三层是「意图」，不是「能力」：同一只 LOF 既可能拿来套利，
也可能就是场外长期持有——没有场内痕迹、也不是刚买的那批，提示它只会变成噪音。

## 为什么「刚买过」也算一层

首次套利时该代码**还没有任何场内痕迹**（第一批份额就等着转过去），只靠痕迹会漏。
故 ``last_buy_date`` 在 :data:`FRESH_BUY_DAYS` 内同样入围，并给出
``estimated_ready_date``（场外份额到账 + 转托管受理，按交易日历顺延）。

## 净额逐笔扣减

待办份额直接取**持仓行当前数量**——转托管两腿落库时转出腿已扣减场外行，
故「持仓剩余」天然就是净额；不做「有这只基金就提示一次」的布尔判据，
第二轮套利不会被第一轮余额带偏。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from typing import Iterable, Optional

from sqlalchemy import and_, func
from sqlalchemy.orm import Session

from app.core.money import Money
from app.core.symbol_utils import normalize_by_venue, strip_exchange_prefix
from app.core.time_utils import today_shanghai
from app.core.trading_calendar import CalendarCoverageError, next_trading_day
from app.core.venues import EXCHANGE, OTC, venue_of_row
from app.domains.ledgers.models import Ledger
from app.domains.positions.models import Position
from app.domains.securities.models import Security
from app.domains.transactions.models import Transaction

#: 深市 ETF / LOF 代码段（与 `core.symbol_utils.market_of_cn_a_code` 同口径）。
#: 只认 `15x/16x`：沪市 `51x` 段里既有场内 ETF（510300）也有场外基金（519771），
#: 代码段本身不足以判定，必须由证券名录补证（见 :func:`_listed_codes`）。
SZ_FUND_PREFIXES = ('15', '16')

#: 场外份额到账 + 转托管受理的预计在途（交易日）：T+1 份额可用、T+2 场内可用。
TRANSFER_LEAD_TRADING_DAYS = 2

#: 「刚买过」窗口（自然日）：超出这个天数仍无场内痕迹，视为场外长期持有、不提示。
FRESH_BUY_DAYS = 30

_TRANSFER_LEG_LIKE = '%"transfer"%'

PENDING_REASON_NEW_BUY = 'new_buy'
PENDING_REASON_EXCHANGE_TRACE = 'exchange_trace'


@dataclass(frozen=True)
class _OtcRow:
    """场外候选行（派生过程中的中间态，避免函数间传一长串参数）。"""

    position: Position
    code: str
    shares: float
    last_buy: Optional[date]
    has_trace: bool
    today: date

    @property
    def is_fresh(self) -> bool:
        """最近一次场外买入是否仍在「套利窗口」内（超过 30 天的老仓不编预计日期）。"""
        if not self.last_buy:
            return False
        return (self.today - self.last_buy).days <= FRESH_BUY_DAYS

    @property
    def reason(self) -> Optional[str]:
        if self.is_fresh:
            return PENDING_REASON_NEW_BUY
        return PENDING_REASON_EXCHANGE_TRACE if self.has_trace else None


def build_lof_transfer_todos(
    db: Session,
    family_id: int,
    *,
    ledger_id: Optional[int] = None,
    visible_ledger_ids: Optional[Iterable[int]] = None,
    today: Optional[date] = None,
) -> dict:
    """返回 ``{'pending_transfer': [...], 'ready_to_sell': [...]}``。

    ``ledger_id`` 与 ``visible_ledger_ids`` 是两回事：前者是用户在本页选的账户，
    后者是权限可见集合（``position_scope``），交集才可出。
    """
    day = today or today_shanghai()
    positions = _load_positions(db, family_id, ledger_id, visible_ledger_ids)
    pending = _pending_transfer_items(db, family_id, positions, day)
    ready = _ready_to_sell_items(db, family_id, positions)
    return {
        'pending_transfer': pending,
        'ready_to_sell': ready,
        'as_of': day.isoformat(),
    }


def _load_positions(
    db: Session,
    family_id: int,
    ledger_id: Optional[int],
    visible_ledger_ids: Optional[Iterable[int]],
) -> list[Position]:
    """一次取全家庭持仓（几百行量级），后续全在内存分流——避免每条待办一次查询。"""
    q = db.query(Position).filter(Position.family_id == family_id)
    if ledger_id:
        q = q.filter(Position.ledger_id == int(ledger_id))
    if visible_ledger_ids is not None:
        allowed = [int(i) for i in visible_ledger_ids]
        if not allowed:
            return []
        q = q.filter(Position.ledger_id.in_(allowed))
    return q.all()


def _pending_transfer_items(db: Session, family_id: int, positions: list[Position], day: date) -> list[dict]:
    """场外份额 → 场内：三层判据（可交易 / 有余额 / 有意图）。"""
    otc_rows = [p for p in positions if _is_otc_holding(p)]
    if not otc_rows:
        return []
    codes = {strip_exchange_prefix(p.symbol) for p in otc_rows}
    listed = _listed_codes(db, codes)
    traded = _exchange_traded_codes(db, family_id, codes)
    last_buys = _last_buy_dates(db, family_id, codes)
    tradable = exchange_tradable_codes(db, family_id, codes)

    ledger_names = _ledger_names(db, {p.ledger_id for p in otc_rows})
    items = []
    for position in otc_rows:
        code = strip_exchange_prefix(position.symbol)
        if code not in tradable:
            continue
        row = _OtcRow(
            position=position,
            code=code,
            shares=Money.min_unit_to_shares(position.quantity or 0),
            last_buy=last_buys.get(code),
            has_trace=code in listed or code in traded,
            today=day,
        )
        if not row.reason:
            # 能力上可转、但既没新买入也没场内痕迹 ⇒ 场外长期持有，提示即噪音。
            continue
        items.append(_pending_payload(row, ledger_names, day))
    items.sort(key=lambda it: (it['reason'] != PENDING_REASON_NEW_BUY, -(it['quantity'] or 0)))
    return items


def exchange_tradable_codes(db: Session, family_id: int, codes: set[str]) -> set[str]:
    """「这个代码场内真的能交易」——P1 待办与 P4 卖出兜底**共用**的同一道门。

    设计 §4.2：两个消费端必须是同一个函数。拆成两份实现时，总有一份先漏掉这道门，
    于是每只场外基金都被列成待办（2026-12-06 实测 220 条）。

    三源取并集，缺一不可：
    - `15x/16x` 深市基金段（代码段本身可判定）；
    - 证券名录里有场内基金形态的行（``SZ161715``）；
    - 场内有 ``asset_type='etf'`` 流水（比名录更硬的「用过场内」）。
    """
    if not codes:
        return set()
    listed = _listed_codes(db, codes)
    traded = _exchange_traded_codes(db, family_id, codes)
    return {code for code in codes if code[:2] in SZ_FUND_PREFIXES} | listed | traded


def latest_otc_buy_dates(db: Session, family_id: int, codes: set[str]) -> dict[str, date]:
    """各代码**最近一次场外买入**日（裸码口径）。P4 用它过「时序」那道门。"""
    return _last_buy_dates(db, family_id, codes)


def _is_otc_holding(position: Position) -> bool:
    """场外、有余额、挂了账户、代码是 6 位纯数字——转托管的前提条件（不含「意图」）。"""
    if (position.quantity or 0) <= 0 or not position.ledger_id:
        return False
    if venue_of_row(position.symbol, position.asset_type) != OTC:
        return False
    code = strip_exchange_prefix(position.symbol or '')
    return len(code) == 6 and code.isdigit()


def _pending_payload(row: _OtcRow, ledger_names: dict[int, str], day: date) -> dict:
    position = row.position
    ready_on, estimated = _transfer_dates(row, day)
    return {
        'position_id': position.id,
        'symbol': position.symbol,
        'name': position.name,
        'exchange_symbol': normalize_by_venue(row.code, EXCHANGE)[0] or row.code,
        'quantity': row.shares,
        'ledger_id': position.ledger_id,
        'ledger_name': ledger_names.get(int(position.ledger_id), '') if position.ledger_id else '',
        'last_buy_date': row.last_buy.isoformat() if row.last_buy else None,
        'estimated_ready_date': estimated,
        'transferable_now': ready_on is not None and ready_on <= day,
        'reason': row.reason,
    }


def _transfer_dates(row: _OtcRow, day: date) -> tuple[Optional[date], Optional[str]]:
    """返回 ``(预计可转日, 给前端展示的日期串)``。

    - 老仓：到账日早已过去，「预计」是假精度 ⇒ 不出日期，只出 ``transferable_now``；
    - 刚买：按交易日历算到账日；**已过**则不给日期（前端显示「已可转」而不是过期日期），
      未到则下发日期用于「预计 X 可转」。
    """
    if not row.is_fresh or not row.last_buy:
        return day, None
    try:
        target = next_trading_day(row.last_buy, delta_days=TRANSFER_LEAD_TRADING_DAYS)
    except CalendarCoverageError:
        # 日历未覆盖目标年份 ⇒ 不给日期（本卡不因日历缺口而报错，但也不编日期）
        return day, None
    return target, (target.isoformat() if target > day else None)


def _ready_to_sell_items(db: Session, family_id: int, positions: list[Position]) -> list[dict]:
    """已转场内、尚未卖出的份额：靠持仓余额判「未卖」，靠 transfer 转入腿判「转来的」。"""
    exchange_rows = [p for p in positions if (p.quantity or 0) > 0 and venue_of_row(p.symbol, p.asset_type) == EXCHANGE]
    if not exchange_rows:
        return []
    legs = _transfer_in_legs(db, family_id, {p.symbol for p in exchange_rows})
    if not legs:
        return []
    ledger_names = _ledger_names(db, {p.ledger_id for p in exchange_rows})
    items = []
    for position in exchange_rows:
        leg = legs.get(position.symbol)
        if not leg:
            continue
        items.append(
            {
                'position_id': position.id,
                'symbol': position.symbol,
                'name': position.name,
                'quantity': Money.min_unit_to_shares(position.quantity or 0),
                'ledger_id': position.ledger_id,
                'ledger_name': ledger_names.get(int(position.ledger_id), '') if position.ledger_id else '',
                'transferred_on': leg.get('day'),
                'group_no': leg.get('group_no'),
            }
        )
    return items


def _transfer_in_legs(db: Session, family_id: int, symbols: set[str]) -> dict[str, dict]:
    """转入腿（``asset_type='etf'`` 的 transfer buy）按 symbol 索引，取最近一条。"""
    rows = (
        db.query(Transaction)
        .filter(
            and_(
                Transaction.family_id == family_id,
                Transaction.link_group_id.isnot(None),
                Transaction.extra.like(_TRANSFER_LEG_LIKE),
                Transaction.asset_type == 'etf',
                Transaction.symbol.in_(list(symbols)),
            )
        )
        .order_by(Transaction.trade_date.desc(), Transaction.id.desc())
        .all()
    )
    out: dict[str, dict] = {}
    for txn in rows:  # 已按日期倒序，首次出现即最近一条
        out.setdefault(
            txn.symbol,
            {
                'day': (_as_date(txn.trade_date) or date.min).isoformat() if txn.trade_date else None,
                'group_no': _group_no_of(txn),
            },
        )
    return out


def _group_no_of(txn: Transaction) -> Optional[str]:
    """组号存在 ``extra.transfer.group_no``；解析失败返回 None（不猜）。"""
    try:
        payload = json.loads(txn.extra or '{}')
    except (TypeError, ValueError):
        return None
    leg = payload.get('transfer') if isinstance(payload, dict) else None
    return leg.get('group_no') if isinstance(leg, dict) else None


def _listed_codes(db: Session, codes: set[str]) -> set[str]:
    """证券名录里**有场内基金形态**的代码（``SZ161715`` / ``SH510300``）。

    `securities` 的行由导入 / 搜索建立，故它反映的是「这只标的在场内被见过」——
    正是本判据要的「意图」证据；不是「该代码场内是否存在」的权威名录（后者需要
    交易所全量清单，本设计不引入）。

    **必须再按 `type` 收一次**：`SZ002165` 既是股票（深市 002 段）也可能与某只场外
    基金同码，只按 symbol 前缀匹配会让「买过同码股票」凭空变成「这只基金用过场内」
    （2026-12-06 实测：002165 汇添富达欣 / 000620 易方达现金增利因此被误列）。
    """
    if not codes:
        return set()
    candidates = [f'{prefix}{code}' for code in codes for prefix in ('SZ', 'SH')]
    rows = (
        db.query(Security.symbol).filter(and_(Security.symbol.in_(candidates), Security.type.in_(('etf', 'lof')))).all()
    )
    return {strip_exchange_prefix(row[0]) for row in rows}


def _exchange_traded_codes(db: Session, family_id: int, codes: set[str]) -> set[str]:
    """有**场内基金**流水（买入 / 卖出 / 转托管）的代码——比名录更硬的「用过场内」证据。

    与 :func:`_listed_codes` 同一个坑：`asset_type` 不做 'etf' 限制时，同码股票的
    交易也会命中（002xxx 段与场外基金代码重叠），实测会把两只纯场外基金误列成待办。
    """
    if not codes:
        return set()
    candidates = [f'{prefix}{code}' for code in codes for prefix in ('SZ', 'SH')]
    rows = (
        db.query(Transaction.symbol)
        .filter(
            and_(
                Transaction.family_id == family_id,
                Transaction.symbol.in_(candidates),
                Transaction.asset_type == 'etf',
            )
        )
        .distinct()
        .all()
    )
    return {strip_exchange_prefix(row[0]) for row in rows}


def _last_buy_dates(db: Session, family_id: int, codes: set[str]) -> dict[str, date]:
    """每个代码的**最近一次场外买入**日（裸码口径，成组腿已由 symbol 区分）。"""
    if not codes:
        return {}
    rows = (
        db.query(Transaction.symbol, func.max(Transaction.trade_date))
        .filter(
            and_(
                Transaction.family_id == family_id,
                Transaction.symbol.in_(list(codes)),
                Transaction.txn_type == 'buy',
            )
        )
        .group_by(Transaction.symbol)
        .all()
    )
    return {row[0]: _as_date(row[1]) for row in rows if row[1]}


def _as_date(value) -> Optional[date]:
    """``trade_date`` 在库内是 DateTime，派生口径一律按**自然日**比较。

    不归一就会在 ``target >= day`` 上抛 ``can't compare datetime to date``——
    实测 2026-12-06 触发；也让 ``last_buy_date`` 带着 ``00:00:00`` 回给前端。
    """
    if value is None:
        return None
    return value.date() if hasattr(value, 'date') else value


def _ledger_names(db: Session, ledger_ids: set[Optional[int]]) -> dict[int, str]:
    ids = [int(i) for i in ledger_ids if i]
    if not ids:
        return {}
    return {row.id: row.name for row in db.query(Ledger).filter(Ledger.id.in_(ids)).all()}


__all__ = [
    'FRESH_BUY_DAYS',
    'PENDING_REASON_EXCHANGE_TRACE',
    'PENDING_REASON_NEW_BUY',
    'TRANSFER_LEAD_TRADING_DAYS',
    'build_lof_transfer_todos',
    'exchange_tradable_codes',
    'latest_otc_buy_dates',
]
