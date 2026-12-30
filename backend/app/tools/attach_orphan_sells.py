# -*- coding: utf-8 -*-
"""孤儿**卖出**流水的挂回与清仓工具（2026-12-14，账本 15 幽灵持仓的存量修复入口）。

## 为什么需要它

导入侧已修（`position_sell_oversell`）：卖出份额超过账面持仓时不再降级成孤儿。
但**历史数据**里那批孤儿卖出还在 —— `position_id IS NULL`，不参与任何持仓派生，
持仓页于是永远显示「已经卖光的产品还在持有」。

夜间 `orphan_backfill` 会挂回它们，且现在也允许「卖光即清仓」；本工具是**同一个判据的
手动入口**：可以按账本先看清楚会发生什么（`--scan`），再决定写不写（`--apply --confirm`）。

## 判据（与导入侧同一份，不在这里另写）

1. 只处理 `position_id IS NULL`、`covered_position_id IS NULL`、非收益行的**卖出 / 取出**；
   货基 / 逆回购（`CASH_EQUIVALENT_ASSET_TYPES`）跳过——它们的 quantity 恒 0，
   本金记在 amount 里，归属由现金流水口径负责（#863）。
2. 目标持仓由服务层现算：同 `(family_id, ledger_id, symbol_norm)` 的 **active** 持仓，
   **恰好 1 条**才挂；多条 = 歧义，跳过（与夜间回填的 `ambiguous` 同口径）。
3. 挂回后走 `recompute_after_attach`（并传入**本次挂回的流水 id**）：这批流水里有卖出
   ⇒ 净额 ≤ 0 是「卖光了」而不是「漏记买入」的猜测，按事实清仓；否则正常派生份额。
   **只改归属与份额，不改 amount / quantity / 日期**。

## 用法

    # 只看（默认；不改库）
    python -m app.tools.attach_orphan_sells --scan

    # 只看某个账本
    python -m app.tools.attach_orphan_sells --scan --ledger 15

    # 落库（必须同时给 --confirm；写前强制 SQLite backup API 备份）
    python -m app.tools.attach_orphan_sells --apply --confirm \
        --backup backend/invest.db.bak.before-orphan-sell-attach
"""

import argparse
import json
import sys
from collections import defaultdict

from app.core.money import Money

#: 写进审计日志的动作名（与 `dangling_ref_reattach` / `dangling_ref_auto_reattach` 同族）。
ACTION = 'orphan_sell_attach'

#: 不参与挂回的品种：现金（`__CASH__` 的银行转存 / 转账流水也是 txn_type='sell'，但它
#: 没有持仓、份额恒 0）+ 货基 / 逆回购（本金记 amount，归属由现金流水口径负责，#863）。
SKIP_ASSET_TYPES = frozenset({'cash', 'money_fund', 'reverse_repo'})


def scan(db, family_id: int, ledger_id: int = None) -> list[dict]:
    """只读扫描：返回每条孤儿卖出 + 现算的唯一候选持仓（不写库）。

    ``db`` 由调用方传入（CLI 用 `get_db()`，用例用夹具）——本函数不自己开连接，
    否则「工具会写哪些行」这件事在测试里无法断言。
    """
    from app.domains.positions.models import Position
    from app.domains.transactions.models import Transaction
    from app.services.position.position_sell_oversell import SELL_TYPES

    query = db.query(Transaction).filter(
        Transaction.family_id == family_id,
        Transaction.position_id.is_(None),
        Transaction.covered_position_id.is_(None),
        Transaction.txn_type.in_(tuple(SELL_TYPES)),
        (Transaction.is_income.is_(None)) | (Transaction.is_income.is_(False)),
    )
    if ledger_id is not None:
        query = query.filter(Transaction.ledger_id == ledger_id)
    orphans = query.order_by(Transaction.ledger_id, Transaction.trade_date, Transaction.id).all()
    if not orphans:
        return []

    # 候选持仓一次性取（同家庭 + 涉及的账本），按 (ledger_id, symbol_norm) 建索引
    ledgers = {t.ledger_id for t in orphans}
    positions = (
        db.query(Position)
        .filter(
            Position.family_id == family_id,
            Position.ownership_status == 'active',
            Position.ledger_id.in_([lid for lid in ledgers if lid is not None]),
        )
        .all()
    )
    index = defaultdict(list)
    for pos in positions:
        if pos.symbol_norm:
            index[(pos.ledger_id, pos.symbol_norm)].append(pos)

    plans = []
    for txn in orphans:
        if txn.asset_type in SKIP_ASSET_TYPES or not txn.symbol_norm:
            plans.append(_plan(txn, None, 'skip_cash_or_no_identity', 0))
            continue
        candidates = index.get((txn.ledger_id, txn.symbol_norm), [])
        if len(candidates) != 1:
            reason = 'ambiguous_position' if candidates else 'no_active_position'
            plans.append(_plan(txn, None, reason, len(candidates)))
            continue
        plans.append(_plan(txn, candidates[0], 'attach', 1))
    return plans


def _plan(txn, position, verdict: str, candidate_count: int) -> dict:
    """单条扫描结果（纯数据，方便打印 / 断言）。"""
    gap = None
    if position is not None:
        gap = Money.min_unit_to_shares((txn.quantity or 0) - (position.quantity or 0))
    return {
        'transaction_id': txn.id,
        'ledger_id': txn.ledger_id,
        'symbol': txn.symbol,
        'symbol_norm': txn.symbol_norm,
        'name': txn.position_name,
        'day': str(txn.trade_date)[:10],
        'quantity': Money.min_unit_to_shares(txn.quantity or 0),
        'amount_cents': txn.amount or 0,
        'position_id': position.id if position is not None else None,
        'position_quantity': Money.min_unit_to_shares(position.quantity or 0) if position is not None else None,
        'gap_vs_position': gap,
        'verdict': verdict,
        'candidate_count': candidate_count,
    }


def apply_plans(db, family_id: int, plans: list[dict]) -> dict:
    """按扫描结果写库：挂回指针 + 份额对齐 + 审计（**不提交**，由调用方决定）。

    每条持仓一个 SAVEPOINT：一条算不出来（锚点与流水互相矛盾之类）只回滚它自己，
    不让整批挂回跟着作废——回滚整个事务会把前面已经挂好的持仓一起抹掉。
    """
    from app.domains.positions.models import Position
    from app.domains.reconciliation.models import AdjustmentLog
    from app.domains.transactions.models import Transaction
    from app.services.position.position_sell_oversell import recompute_after_attach

    attachable = [p for p in plans if p['verdict'] == 'attach']
    by_position = defaultdict(list)
    for plan in attachable:
        by_position[plan['position_id']].append(plan)

    result = {'attached': 0, 'positions': 0, 'cleared': 0, 'errors': []}
    for position_id, group in sorted(by_position.items()):
        pos = db.query(Position).filter_by(id=position_id, family_id=family_id).first()
        if pos is None:
            result['errors'].append({'position_id': position_id, 'error': '持仓已不存在'})
            continue
        before_qty = Money.min_unit_to_shares(pos.quantity or 0)
        ids = [p['transaction_id'] for p in group]
        try:
            with db.begin_nested():
                txns = db.query(Transaction).filter(Transaction.id.in_(ids)).all()
                for txn in txns:
                    txn.position_id = position_id
                    txn.entry_status = None
                db.flush()
                recompute_after_attach(db, position_id, ids)
                db.refresh(pos)
                after_qty = Money.min_unit_to_shares(pos.quantity or 0)
                db.add(
                    AdjustmentLog(
                        family_id=family_id,
                        action=ACTION,
                        before_json=json.dumps(
                            {'position_id': position_id, 'quantity': before_qty, 'transaction_ids': ids},
                            ensure_ascii=False,
                        ),
                        after_json=json.dumps(
                            {
                                'position_id': position_id,
                                'quantity': after_qty,
                                'ownership_status': pos.ownership_status,
                                'transactions': ids,
                            },
                            ensure_ascii=False,
                        ),
                        reason=f'孤儿卖出挂回持仓并重算份额 {len(ids)} 笔（{pos.symbol}）',
                    )
                )
                db.flush()
        except Exception as e:  # 单条失败不毁整批：记下来继续
            result['errors'].append({'position_id': position_id, 'error': str(e)})
            continue
        result['attached'] += len(ids)
        result['positions'] += 1
        if pos.ownership_status == 'cleared':
            result['cleared'] += 1
    return result


def _print_plan(plan: dict) -> None:
    head = (
        f'#{plan["transaction_id"]} 账本{plan["ledger_id"]} {plan["day"]} {plan["symbol"] or "-"} {plan["name"] or ""}'
    )
    print(
        f'{head}  卖出 {plan["quantity"]:g} 份 / {Money.cents_to_yuan(plan["amount_cents"]):,.2f} 元'
        f'  ⇒ {plan["verdict"]}'
    )
    if plan['verdict'] == 'attach':
        print(
            f'    挂到持仓 #{plan["position_id"]}（账面 {plan["position_quantity"]:g} 份，'
            f'差额 {plan["gap_vs_position"]:+g} 份）'
        )


def _backup(dst: str) -> None:
    """写前备份：SQLite backup API（WAL 下才是自洽快照，文件复制不行）。"""
    import sqlite3

    from app.core.database import get_engine

    url = str(get_engine().url)
    if not url.startswith('sqlite:'):
        raise SystemExit(f'当前库不是本地 SQLite（{url}），请手工备份后再执行')
    src = sqlite3.connect(url.split('sqlite:///')[-1])
    out = sqlite3.connect(dst)
    with out:
        src.backup(out)
    if out.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
        raise SystemExit('备份完整性检查未通过，中止')
    out.close()
    src.close()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='孤儿卖出流水：扫描 / 挂回持仓 / 按事实清仓')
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
    attachable = [p for p in plans if p['verdict'] == 'attach']
    print(
        f'\n扫描：孤儿卖出 {len(plans)} 笔，可挂回 {len(attachable)} 笔，'
        f'涉及持仓 {len({p["position_id"] for p in attachable})} 条。'
    )
    if not args.apply:
        print('（只读扫描。确认无误后加 --apply --confirm --backup <path> 写入）')
        return 0 if attachable else 1

    if args.backup:
        _backup(args.backup)
        print(f'已备份到 {args.backup}')
    with get_db() as db:
        result = apply_plans(db, args.family, plans)
        db.commit()
    print(
        f'已落库：挂回 {result["attached"]} 笔 / {result["positions"]} 条持仓，'
        f'其中清仓 {result["cleared"]} 条，失败 {len(result["errors"])} 条。'
    )
    for err in result['errors']:
        print(f'  失败：{err}')
    return 0 if not result['errors'] else 1


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    raise SystemExit(main())
