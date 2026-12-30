# -*- coding: utf-8 -*-
"""分红记账证据巡检：缺买入流水 / 分红早于建仓（对账中心提示的判据来源，2026-12-18）。

## 为什么单独成模块

021180 真库实测：三笔分红（2025-11-28 / 2026-06-12 / 2026-09-22）记在唯一的
买入（2026-10-13）之前，金额还按当前份额 3421.9622 份算——两头都错。根因是
旧分红 job 在「除息日无份额证据」时回退到 ``position.quantity``（见
``dividend_buy_evidence`` 模块 docstring）。闸门已堵住**新增**错误分红，但存量
错误流水与「只记了持仓、没记交易流水」的持仓还需要一个**只读线索**让用户看见：
用户不点「运行对账」也能在对账中心看到「这几只请先把交易流水补上」。

## 判据（宁可漏记不可记错）

扫描「名下有分红类流水」的持仓，逐条比对带份额买入流水（buy/deposit 且 quantity>0，
口径与 ``dividend_buy_evidence.has_buy_flow`` 一字不差）：
- 无带份额买入 ⇒ ``no_buy_flow``（只有卖出也算这一种：只有卖出推不出建仓日）；
- 有买入但某笔分红早于首笔买入 ⇒ ``dividend_before_buy``（建仓前的分红不该记），
  仅当存在自动现金分红流水时标记 ``recomputable``；否则归为
  ``dividend_before_buy_manual``（需人工核对，不提供必然空转的重算按钮）。
两种都提示补流水；可重算者可按真实持有重算。

品种无关：基金 / 股票 / ETF 都走同一套流水判据，``asset_type`` 只作展示。

## 重算的安全边界

``recompute_dividends`` 只清**自动 job 生成的现金分红**（txn_type in
dividend/dividend_cash、quantity=0、notes 命中自动前缀），不碰送股 / 红利再投 /
配股 / 红利税——那几类带份额，删了会改份额派生。删除全程写 ``adjustment_logs``
快照，可凭 log_id 精确恢复（``undo_recompute``）。真正「按新份额重记」由调用方
在删除成功后重跑 ``dividend_split`` job 完成（job 现已用买入证据闸门，建仓前的
事件会被正确跳过）。
"""

import json
from collections import defaultdict
from datetime import date, datetime

from loguru import logger
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.orm import Session

from app.core.money import Money
from app.domains.positions.models import Position
from app.domains.reconciliation.models import AdjustmentLog
from app.domains.transactions.dates import as_day
from app.domains.transactions.models import Transaction
from app.services.dividend.dividend_buy_evidence import BUY_EVIDENCE_TYPES, has_buy_flow

#: 分红类流水：合并 constants.DIVIDEND_TXN_TYPES 与 dividend_service 的口径，
#: 覆盖现金分红旧/新码、红利再投、红利税、送股拆分。
DIVIDEND_TYPES = ('dividend', 'dividend_cash', 'dividend_reinvest', 'dividend_tax', 'split')
#: 自动分红 job 写进 notes 的前缀（_position_records 的 notes 字段），用来区分
#: 「自动记的」与「用户手工记的」——重算只清前者，绝不删用户手动录入的分红。
AUTO_DIVIDEND_NOTES = ('基金分红 每份', '现金分红 10派')

NO_BUY_FLOW = 'no_buy_flow'

#: 持仓**快照导入**的来源（只登记实测确认过的，别按名字猜）。这些持仓的份额/成本来自
#: 平台导出的持仓快照（如基金 E 账户），**本来就不存在「带份额的买入流水」**——按
#: ``no_buy_flow`` 要求用户补流水，等于让他伪造流水去喂成本法（#3960）。
SNAPSHOT_SOURCES = frozenset({'e_account_holding'})
DIVIDEND_BEFORE_BUY = 'dividend_before_buy'
DIVIDEND_BEFORE_BUY_MANUAL = 'dividend_before_buy_manual'
AUTO_CASH_DIVIDEND_TYPES = ('dividend', 'dividend_cash')

_HINT_NO_BUY = (
    '「{symbol}」有 {count} 笔分红，但交易记录里没有带份额的买入流水'
    '（只有卖出不算）。不知道什么时候买入，就没法确认这些分红该不该记、'
    '金额该按多少份额算。请先到「交易记录」把买入流水补上。'
)
_HINT_BEFORE_BUY = (
    '「{symbol}」有 {count} 笔分红早于第一笔买入（{first_div} < {first_buy}）。'
    '建仓之前不可能持有，这些分红是按下述错误份额补记的；'
    '补完/核对买入流水后点「重算」，系统会清除错账并按真实持有重记。'
)
_HINT_BEFORE_BUY_MANUAL = (
    '「{symbol}」有 {count} 笔分红早于第一笔买入（{first_div} < {first_buy}），'
    '但没有可自动清除的自动现金分红流水（可能是红利税、红利再投或送股等）。'
    '这类流水口径不同，系统不会自动删除；请到投资轨迹逐笔核对，必要时手工修正。'
)


def _is_auto_cash_dividend(txn_type, quantity, notes) -> bool:
    """与 ``_auto_cash_dividends`` 同一判据：算法扫描与可重算分诊必须同源。"""
    return (
        txn_type in AUTO_CASH_DIVIDEND_TYPES
        and int(quantity or 0) == 0
        and (notes or '').startswith(AUTO_DIVIDEND_NOTES)
    )


def _day(t) -> date | None:
    """流水的有效日：确认日优先（与 held_shares_on 同口径），回退交易日。"""
    return as_day(getattr(t, 'confirm_date', None) or getattr(t, 'trade_date', None))


def scan_dividend_evidence_gaps(db: Session, family_id: int) -> list[dict]:
    """只读扫描「分红流水缺买入证据」的持仓（不写库、不重算）。

    一次取全家庭带 position_id 的流水按持仓分组，避免逐持仓 N+1；命中项才带
    ``recomputable`` 标记——无买入证据的必须先补流水；「分红早于买入」还必须
    存在自动现金分红流水（与 ``_auto_cash_dividends`` 同口径）才允许直接重算，
    否则标记为需人工核对，避免给一个必然空转的「重算」按钮。
    """
    rows = (
        db.query(
            Transaction.position_id,
            Transaction.txn_type,
            Transaction.quantity,
            Transaction.confirm_date,
            Transaction.trade_date,
            Transaction.notes,
        )
        .filter(Transaction.family_id == family_id, Transaction.position_id.isnot(None))
        .all()
    )
    div_days: dict[int, list[date]] = defaultdict(list)
    buy_days: dict[int, list[date]] = defaultdict(list)
    auto_cash_pids: set[int] = set()
    for pid, txn_type, quantity, confirm_date, trade_date, notes in rows:
        if _is_auto_cash_dividend(txn_type, quantity, notes):
            auto_cash_pids.add(pid)
        day = as_day(confirm_date or trade_date)
        if day is None:
            continue
        if txn_type in DIVIDEND_TYPES:
            div_days[pid].append(day)
        elif txn_type in BUY_EVIDENCE_TYPES and int(quantity or 0) > 0:
            buy_days[pid].append(day)

    if not div_days:
        return []
    positions = db.query(Position).filter(Position.family_id == family_id, Position.id.in_(list(div_days))).all()
    found: list[dict] = []
    skipped_snapshot = 0
    for pos in positions:
        # 快照来源的持仓没有、也不该有买入流水：它不是「缺证据」，是「本来就长得不一样」。
        # 跳过而不是报错，但**不静默**——日志里给出条数与来源，避免被读成「一条都没有」。
        if (pos.source or '') in SNAPSHOT_SOURCES:
            skipped_snapshot += 1
            continue
        days = sorted(div_days[pos.id])
        buys = sorted(buy_days.get(pos.id, []))
        if not buys:
            reason, first_buy = NO_BUY_FLOW, None
            action = 'add_buy_flow'
            hint = _HINT_NO_BUY.format(symbol=pos.symbol, count=len(days))
        elif days[0] < buys[0]:
            first_buy = buys[0].isoformat()
            before_count = sum(1 for d in days if d < buys[0])
            if pos.id in auto_cash_pids:
                reason, action = DIVIDEND_BEFORE_BUY, 'recompute'
                hint = _HINT_BEFORE_BUY.format(
                    symbol=pos.symbol,
                    count=before_count,
                    first_div=days[0].isoformat(),
                    first_buy=first_buy,
                )
            else:
                reason, action = DIVIDEND_BEFORE_BUY_MANUAL, 'manual_review'
                hint = _HINT_BEFORE_BUY_MANUAL.format(
                    symbol=pos.symbol,
                    count=before_count,
                    first_div=days[0].isoformat(),
                    first_buy=first_buy,
                )
        else:
            continue  # 分红都落在首笔买入之后：有买入证据，闸门已保证金额正确
        found.append(
            {
                'position_id': pos.id,
                'symbol': pos.symbol,
                'name': pos.name,
                'asset_type': pos.asset_type,
                'ledger_id': pos.ledger_id,
                'account_name': pos.account_name,
                'quantity_now': Money.min_unit_to_shares(pos.quantity or 0),
                'dividend_count': len(days),
                'first_dividend_date': days[0].isoformat(),
                'first_buy_date': first_buy,
                'reason': reason,
                'recomputable': action == 'recompute',
                'remedy': {'action': action, 'hint': hint},
            }
        )
    found.sort(key=lambda r: (r['first_dividend_date'], r['symbol']))
    if skipped_snapshot:
        # 不静默：给出条数与来源，否则「一条都没有」会被读成「问题不存在」
        logger.info(
            '[dividend.evidence] 跳过 {} 个快照来源持仓（来源 {}）：快照建仓本无买入流水（#3960）',
            skipped_snapshot,
            '/'.join(sorted(SNAPSHOT_SOURCES)),
        )
    return found


def _auto_cash_dividends(db: Session, family_id: int, position_id: int) -> list[Transaction]:
    """该持仓下由自动 job 落库的现金分红流水（数量为零的那批）。"""
    rows = (
        db.query(Transaction)
        .filter(
            Transaction.family_id == family_id,
            Transaction.position_id == position_id,
            Transaction.txn_type.in_(AUTO_CASH_DIVIDEND_TYPES),
        )
        .all()
    )
    return [r for r in rows if _is_auto_cash_dividend(r.txn_type, r.quantity, r.notes)]


def _column_attrs():
    """[(ORM 属性名, Column)]：``txn_type`` 映射到 DB 列 ``type``，必须走 mapper。"""
    return [(attr.key, attr.columns[0]) for attr in sa_inspect(Transaction).column_attrs]


def _iso(value) -> str | None:
    return value.isoformat() if isinstance(value, (date, datetime)) else value


def _snapshot(t: Transaction) -> dict:
    """整行快照（供撤销精确恢复）；派生列 symbol_norm 交给 mapper 重算。"""
    out = {}
    for key, _col in _column_attrs():
        if key == 'symbol_norm':
            continue
        out[key] = _iso(getattr(t, key, None))
    return out


def _restore_payload(row: dict) -> dict:
    """快照 → ``Transaction(**payload)``；日期列靠列名还原（自定义 TolerantDate
    没有 python_type，不能问列类型）。"""
    date_cols = {'confirm_date'}
    datetime_cols = {'trade_date', 'created_at', 'updated_at'}
    out = {}
    for key, _col in _column_attrs():
        if key not in row or key == 'symbol_norm':
            continue
        value = row[key]
        if isinstance(value, str):
            try:
                if key in date_cols:
                    value = date.fromisoformat(value[:10])
                elif key in datetime_cols:
                    value = datetime.fromisoformat(value)
            except ValueError:
                pass
        out[key] = value
    return out


def preview_recompute(db: Session, family_id: int, position_id: int) -> dict:
    """重算前预览（**纯只读**）：会清除哪些自动现金分红。"""
    pos = db.query(Position).filter(Position.id == position_id, Position.family_id == family_id).first()
    if pos is None:
        raise ValueError('持仓不存在')
    rows = _auto_cash_dividends(db, family_id, position_id)
    return {
        'position_id': position_id,
        'symbol': pos.symbol,
        'has_buy_flow': has_buy_flow(db, pos),
        'to_delete': [
            {
                'id': r.id,
                'trade_date': _day(r).isoformat() if _day(r) else None,
                'amount': Money.cents_to_yuan(r.amount or 0),
                'notes': r.notes,
            }
            for r in rows
        ],
        'total': len(rows),
    }


def recompute_dividends(db: Session, family_id: int, position_id: int, *, confirm: bool = False, operator=None) -> dict:
    """清除自动现金分红错账（写操作，可撤销）。

    ``confirm`` 必须为真；先写整行快照进 ``adjustment_logs``，再删除。真正的
    「按真实持有重记」由调用方在成功后重跑 ``dividend_split`` job——那时买入证据
    已在库，建仓前的事件会被闸门正确跳过，建仓后的按除息日份额重算。
    """
    if confirm is not True:
        raise ValueError('必须显式确认才能清除分红流水')
    pos = db.query(Position).filter(Position.id == position_id, Position.family_id == family_id).first()
    if pos is None:
        raise ValueError('持仓不存在')
    if not has_buy_flow(db, pos):
        raise ValueError('该持仓还没有带份额的买入流水，请先补交易流水再重算')
    rows = _auto_cash_dividends(db, family_id, position_id)
    before = [_snapshot(r) for r in rows]
    for r in rows:
        db.delete(r)
    log = AdjustmentLog(
        family_id=family_id,
        action='dividend_recompute',
        before_json=json.dumps(before, ensure_ascii=False),
        after_json=json.dumps([], ensure_ascii=False),
        reason='补买入后按真实持有重算分红',
        operator=operator,
    )
    db.add(log)
    db.flush()
    return {'position_id': position_id, 'symbol': pos.symbol, 'deleted': len(rows), 'log_id': log.id}


def undo_recompute(db: Session, family_id: int, log_id) -> dict:
    """撤销一次重算（body: ``{ log_id }``）：按快照逐条恢复，id 被占用则跳过。"""
    log = (
        db.query(AdjustmentLog)
        .filter(
            AdjustmentLog.id == log_id,
            AdjustmentLog.family_id == family_id,
            AdjustmentLog.action == 'dividend_recompute',
        )
        .first()
    )
    if log is None:
        raise ValueError('重算记录不存在')
    rows = json.loads(log.before_json or '[]')
    restored = skipped = 0
    for row in rows:
        if not isinstance(row, dict) or row.get('id') is None:
            skipped += 1
            continue
        if db.query(Transaction).filter(Transaction.id == row['id']).first() is not None:
            skipped += 1
            continue
        db.add(Transaction(**_restore_payload(row)))
        restored += 1
    db.add(
        AdjustmentLog(
            family_id=family_id,
            action='dividend_recompute_undo',
            before_json=json.dumps({'log_id': log_id}, ensure_ascii=False),
            after_json=json.dumps({'restored': restored, 'skipped': skipped}, ensure_ascii=False),
            operator=log.operator,
        )
    )
    db.flush()
    return {'restored': restored, 'skipped': skipped, 'log_id': log_id}


__all__ = [
    'DIVIDEND_TYPES',
    'NO_BUY_FLOW',
    'DIVIDEND_BEFORE_BUY',
    'DIVIDEND_BEFORE_BUY_MANUAL',
    'scan_dividend_evidence_gaps',
    'preview_recompute',
    'recompute_dividends',
    'undo_recompute',
]
