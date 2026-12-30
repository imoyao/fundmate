# -*- coding: utf-8 -*-
"""存量「尘埃持仓」修复：最后一笔是卖出，却还剩零点几个百分点的份额。

## 为什么要修

理财通 / 支付宝这类账单没有份额列，份额由 `nav_fill` 按「金额 ÷ 净值」反推，净值取的是
**确认日之前最近一个交易日**的官方值。跨节假日、QDII T+2、净值四位小数截断都会让真实成交
净值与它差一点 —— 全仓赎回那一行的反推份额于是比账面少零点几个百分点，扣完还剩一点点。

那一点点不会自己消失：它让持仓停在 `active`，页面上照样显示「持有」（账本 15 实测
`#1105` 剩 25.68 份、`#1100` 剩 6.08 份）。判据与容差依据见
`services.position.position_sell_oversell.DUST_RATIO_DENOM`。

## 判据（四道，全过才动手）

1. 持仓是 `active` 且 `quantity > 0`，资产类型不是现金 / 货基 / 逆回购；
2. 该持仓**最后一笔**流水是 `sell` / `withdraw`（后面还有买入 ⇒ 残留可能是真的）；
3. 残留 / 卖前 ≤ 0.5%（`is_full_redemption`）——真部分赎回的差额比这大一个量级；
4. 卖出的日期不早于持仓快照（早于锚点的话，份额不是这笔卖出算出来的，改了也没用）。

## 改什么

只改那一笔卖出的 `quantity`（补上残留，使其正好卖光）与随之变化的 `realized_pnl`，
**金额、价格、日期、import_hash 一律不动**（金额是账单事实，份额才是反推值）。然后走
`recompute_after_attach` 重算 → 份额归 0 → 清仓（#2343：行保留）。每条持仓一个 SAVEPOINT，
写 `adjustment_logs(action='sell_dust_snap')` 留痕。

## 用法

```bash
python -m app.tools.snap_sell_dust --scan              # 只读
python -m app.tools.snap_sell_dust --scan --ledger 15
python -m app.tools.snap_sell_dust --apply --confirm --backup <path>
```
"""

import argparse
import json
from typing import Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.money import Money
from app.domains.positions.models import Position
from app.domains.transactions.models import Transaction
from app.services.position.position_sell_oversell import (
    DUST_RATIO_DENOM,
    SELL_TYPES,
    is_full_redemption,
    recompute_after_attach,
)

#: 审计动作名（`adjustment_logs.action`）。排障时按它反查「哪条卖出被对齐过」。
ACTION = 'sell_dust_snap'

#: 现金 / 货基 / 逆回购的「卖出」走现金转移流水，不参与持仓派生，别在这儿动。
SKIP_ASSET_TYPES = frozenset({'cash', 'money_fund', 'reverse_repo'})


def scan(db: Session, family_id: int, ledger_id: Optional[int] = None) -> list:
    """扫描可对齐的尘埃持仓（只读，返回计划列表）。"""
    query = db.query(Position).filter(
        Position.family_id == family_id,
        Position.ownership_status == 'active',
        Position.quantity > 0,
    )
    if ledger_id is not None:
        query = query.filter(Position.ledger_id == ledger_id)
    plans = []
    for position in query.order_by(Position.id).all():
        plan = _plan(db, position)
        if plan is not None:
            plans.append(plan)
    return plans


def _plan(db: Session, position: Position) -> Optional[dict]:
    """单个持仓的四道判据（见模块头）；不合格返回 None（扫描不报噪音）。"""
    if position.asset_type in SKIP_ASSET_TYPES:
        return None
    last = _last_flow(db, position.id)
    if last is None or last.txn_type not in SELL_TYPES:
        return None
    gap_units = int(position.quantity or 0)
    sell_units = int(last.quantity or 0)
    before_units = gap_units + sell_units
    if before_units <= 0 or not is_full_redemption(sell_units, before_units):
        return None
    last_day = last.confirm_date or last.trade_date
    if position.snapshot_date and last_day and position.snapshot_date > last_day:
        return None
    return {
        'position_id': position.id,
        'transaction_id': last.id,
        'ledger_id': position.ledger_id,
        'symbol': position.symbol,
        'name': position.name or '',
        'day': str(last_day or ''),
        'sell_quantity': Money.min_unit_to_shares(sell_units),
        'gap_quantity': Money.min_unit_to_shares(gap_units),
        'before_quantity': Money.min_unit_to_shares(before_units),
        'gap_ratio': round(gap_units / before_units, 6),
    }


def _last_flow(db: Session, position_id: int) -> Optional[Transaction]:
    """该持仓的最后一笔流水（按确认日优先、再按 id —— 与持仓抽屉的排序同源）。"""
    return (
        db.query(Transaction)
        .filter(Transaction.position_id == position_id)
        .order_by(
            func.coalesce(Transaction.confirm_date, Transaction.trade_date).desc(),
            Transaction.id.desc(),
        )
        .first()
    )


def apply_plans(db: Session, family_id: int, plans: list) -> dict:
    """按扫描结果写库（**不提交**，由调用方决定）。

    每条持仓一个 SAVEPOINT：一条算不出来只回滚它自己，不让整批跟着作废。
    """
    from app.domains.reconciliation.models import AdjustmentLog  # noqa: PLC0415  仅写库时需要
    from app.services.pnl.pnl_service import compute_sell_realized_cents  # noqa: PLC0415

    result = {'snapped': 0, 'positions': 0, 'cleared': 0, 'errors': []}
    for plan in plans:
        position = db.query(Position).filter_by(id=plan['position_id'], family_id=family_id).first()
        if position is None:
            result['errors'].append({'position_id': plan['position_id'], 'error': '持仓已不存在'})
            continue
        before_qty = Money.min_unit_to_shares(position.quantity or 0)
        try:
            with db.begin_nested():
                txn = db.query(Transaction).filter_by(id=plan['transaction_id']).first()
                if txn is None:
                    raise ValueError('卖出流水已不存在')
                before_txn_units = int(txn.quantity or 0)
                target_units = before_txn_units + int(position.quantity or 0)
                txn.quantity = target_units
                txn.realized_pnl = compute_sell_realized_cents(
                    price_units=txn.price or 0,
                    avg_price_units=position.avg_price or 0,
                    qty_units=target_units,
                    fee_cents=txn.fee or 0,
                )
                db.flush()
                recompute_after_attach(db, position.id, [txn.id])
                db.refresh(position)
                db.add(
                    AdjustmentLog(
                        family_id=family_id,
                        action=ACTION,
                        before_json=json.dumps(
                            {
                                'position_id': position.id,
                                'quantity': before_qty,
                                'transaction_id': txn.id,
                                'transaction_quantity': Money.min_unit_to_shares(before_txn_units),
                            },
                            ensure_ascii=False,
                        ),
                        after_json=json.dumps(
                            {
                                'position_id': position.id,
                                'quantity': Money.min_unit_to_shares(position.quantity or 0),
                                'ownership_status': position.ownership_status,
                                'transaction_quantity': Money.min_unit_to_shares(target_units),
                            },
                            ensure_ascii=False,
                        ),
                        reason=f'全仓赎回残留份额对齐到账面并清仓（{position.symbol}）',
                    )
                )
                db.flush()
        except Exception as e:  # 单条失败不毁整批
            result['errors'].append({'position_id': plan['position_id'], 'error': str(e)})
            continue
        result['snapped'] += 1
        result['positions'] += 1
        if position.ownership_status == 'cleared':
            result['cleared'] += 1
    return result


def _print_plan(plan: dict) -> None:
    print(
        f'#{plan["position_id"]} 账本{plan["ledger_id"]} {plan["day"]} {plan["symbol"] or "-"} {plan["name"]}'
        f'  卖出 {plan["sell_quantity"]:g} 份 / 残留 {plan["gap_quantity"]:g} 份'
        f'（{plan["gap_ratio"] * 100:.3f}% of {plan["before_quantity"]:g}）⇒ 对齐到账面并清仓'
    )


def _backup(dst: str) -> None:
    """写前备份：SQLite backup API（WAL 下才是自洽快照，文件复制不行）。"""
    import sqlite3  # noqa: PLC0415

    from app.core.database import get_engine  # noqa: PLC0415

    url = str(get_engine().url)
    if not url.startswith('sqlite:'):
        raise SystemExit(f'当前库不是本地 SQLite（{url}），请手工备份后再执行')
    src = sqlite3.connect(url.split('sqlite:///')[-1])
    out = sqlite3.connect(dst)
    with out:
        src.backup(out)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='全仓赎回的残留份额：扫描 / 对齐到账面并清仓')
    parser.add_argument('--scan', action='store_true', help='只读扫描（默认行为）')
    parser.add_argument('--apply', action='store_true', help='写库')
    parser.add_argument('--confirm', action='store_true', help='确认写库')
    parser.add_argument('--ledger', type=int, default=None, help='只处理某个账本')
    parser.add_argument('--backup', default=None, help='写前备份目标路径（SQLite backup API）')
    parser.add_argument('--family', type=int, default=1, help='家庭 ID，默认 1')
    args = parser.parse_args(argv)

    if args.apply and not args.confirm:
        print('拒绝执行：--apply 必须同时给 --confirm（先跑 --scan 看结果）')
        return 2

    import app.domains.assets.models  # noqa: F401
    import app.domains.families.models  # noqa: F401
    import app.domains.funds.models  # noqa: F401
    import app.domains.indices.models  # noqa: F401
    import app.domains.ledgers.models  # noqa: F401
    import app.domains.market.models  # noqa: F401
    import app.domains.portfolios.models  # noqa: F401
    import app.domains.positions.models  # noqa: F401
    import app.domains.price_history.models  # noqa: F401
    import app.domains.reconciliation.models  # noqa: F401
    import app.domains.securities.models  # noqa: F401
    import app.domains.strategy.models  # noqa: F401
    import app.domains.summary.models  # noqa: F401
    import app.domains.transactions.models  # noqa: F401
    import app.domains.users.models  # noqa: F401
    import app.domains.watchlist.models  # noqa: F401
    from app.core.database import get_db, init_db

    init_db()

    with get_db() as db:
        plans = scan(db, args.family, args.ledger)
    for plan in plans:
        _print_plan(plan)
    print(f'\n扫描：可对齐的尘埃持仓 {len(plans)} 条（判据：最后一笔是卖出 + 残留 ≤ 1/{DUST_RATIO_DENOM}）。')
    if not args.apply:
        print('（只读扫描。确认无误后加 --apply --confirm --backup <path> 写入）')
        return 0 if plans else 1

    if args.backup:
        _backup(args.backup)
        print(f'已备份到 {args.backup}')
    with get_db() as db:
        result = apply_plans(db, args.family, plans)
        db.commit()
    print(
        f'已落库：对齐 {result["snapped"]} 条 / {result["positions"]} 条持仓，'
        f'其中清仓 {result["cleared"]} 条，失败 {len(result["errors"])} 条。'
    )
    for err in result['errors']:
        print(f'  失败：{err}')
    return 0 if not result['errors'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
