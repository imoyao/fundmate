# -*- coding: utf-8 -*-
"""可转债转股「账面价值结转」的扫描与落库工具（#3607 的一次性修复入口 + 常态化 CLI）。

口径与判据**全部在** `app.services.bond.bond_conversion_carryover`，本文件只做取数、打印、
确认与提交——不在这里重算任何金额（否则又长出第二份实现）。

## 用法

    # 全量扫描：库里所有「债 withdraw + 股 deposit + 面值守恒」的候选
    python -m app.tools.fix_bond_conversion_carryover --scan

    # 只看某一对（只读试算，不改库）
    python -m app.tools.fix_bond_conversion_carryover --bond 4493 --stock 5055

    # 落库（必须同时给 --confirm；写前强制 SQLite backup API 备份）
    python -m app.tools.fix_bond_conversion_carryover --bond 4493 --stock 5055 \
        --apply --confirm --backup backend/invest.db.bak.before-3607

    # 撤销某一组（给审计日志 id）
    python -m app.tools.fix_bond_conversion_carryover --undo 42 --apply --confirm
"""

import argparse
import sys

from app.core.money import Money


def _fmt(cents) -> str:
    return f'{Money.cents_to_yuan(cents):,.2f}'


def scan(family_id: int) -> list[dict]:
    """候选 = withdraw 债腿 × 同日 deposit 股腿，判据交给 plan_carryover（不重复写判据）。"""
    from app.core.database import get_db
    from app.domains.transactions.dates import txn_day
    from app.domains.transactions.models import Transaction
    from app.services.bond.bond_conversion_carryover import BOND_OUT_TYPE, STOCK_IN_TYPE, plan_carryover

    out: list[dict] = []
    with get_db() as db:
        bonds = (
            db.query(Transaction)
            .filter(
                Transaction.family_id == family_id,
                Transaction.txn_type == BOND_OUT_TYPE,
                Transaction.asset_type == 'bond',
            )
            .all()
        )
        for bond in bonds:
            day = txn_day(bond)
            if day is None:
                continue
            stocks = (
                db.query(Transaction)
                .filter(
                    Transaction.family_id == family_id,
                    Transaction.txn_type == STOCK_IN_TYPE,
                    Transaction.ledger_id == bond.ledger_id,
                )
                .all()
            )
            for stock in stocks:
                if txn_day(stock) != day or stock.symbol == bond.symbol:
                    continue
                out.append(plan_carryover(db, family_id, bond_txn_id=bond.id, stock_txn_id=stock.id))
    return out


def _print_plan(plan: dict) -> None:
    head = f'{plan["bond_transaction_id"]}/{plan["stock_transaction_id"]}'
    if not plan.get('bond_symbol'):
        print(f'[{head}] 不成立：{plan["block_reason"]}')
        return
    print(f'[{head}] {plan.get("day")}  {plan["bond_symbol"]} → {plan["stock_symbol"]}')
    # 被挡在「数值之前」的候选（如已成组）没有金额字段，只报原因，不要 KeyError。
    if plan.get('bond_quantity') is None:
        print(f'    不成立：{plan["block_reason"]}')
        return
    print(
        f'    债腿 {plan["bond_quantity"]:g} 张 面值 {_fmt(plan["bond_face_cents"])}'
        f' 金额 {_fmt(plan["bond_amount_before_cents"])} → {_fmt(plan["bond_amount_after_cents"])}'
        f'（账面成本）'
    )
    print(
        f'    股腿 {plan["stock_quantity"]:g} 股 金额 {_fmt(plan["stock_amount_before_cents"])}'
        f' → {_fmt(plan["stock_amount_after_cents"])}，碎股现金 {_fmt(plan["fractional_cash_cents"])}'
    )
    print(
        f'    面值差 {_fmt(plan["face_diff_cents"])} / 容忍 {_fmt(plan["face_tolerance_cents"])}'
        f' ⇒ {"通过" if plan["face_match"] else "不通过"}；转换日已实现 = 0'
    )
    if not plan['applicable']:
        print(f'    不成立：{plan["block_reason"]}')
        return
    for row in plan['downstream']:
        print(
            f'    下游 #{row["transaction_id"]} {row["type"]} {row["quantity"]:g} 股'
            f' 已实现 {_fmt(row["realized_before_cents"])} → {_fmt(row["realized_after_cents"])}'
        )


def _backup(dst: str) -> None:
    """写前备份：用 SQLite backup API（不是文件复制），WAL 下才是自洽快照。"""
    import sqlite3

    from app.core.database import get_engine

    url = str(get_engine().url)
    if not url.startswith('sqlite:'):
        raise SystemExit(f'当前库不是本地 SQLite（{url}），请手工备份后再执行')
    src_path = url.split('sqlite:///')[-1]
    src = sqlite3.connect(src_path)
    out = sqlite3.connect(dst)
    with out:
        src.backup(out)
    if out.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
        raise SystemExit('备份完整性检查未通过，中止')
    out.close()
    src.close()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='可转债转股账面价值结转：扫描 / 试算 / 落库 / 撤销')
    parser.add_argument('--scan', action='store_true', help='扫描全库候选（只读）')
    parser.add_argument('--bond', type=int, help='债腿流水 id')
    parser.add_argument('--stock', type=int, help='股腿流水 id')
    parser.add_argument('--undo', type=int, help='按审计日志 id 撤销')
    parser.add_argument('--apply', action='store_true', help='写库')
    parser.add_argument('--confirm', action='store_true', help='确认写库')
    parser.add_argument('--backup', default=None, help='写前备份目标路径（SQLite backup API）')
    parser.add_argument('--family', type=int, default=1, help='家庭 ID，默认 1')
    args = parser.parse_args(argv)

    if args.apply and not args.confirm:
        print('拒绝执行：--apply 必须同时给 --confirm（先跑扫描看结果）')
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
    import app.domains.securities.models  # noqa: F401
    import app.domains.strategy.models  # noqa: F401
    import app.domains.summary.models  # noqa: F401
    import app.domains.transactions.models  # noqa: F401
    import app.domains.users.models  # noqa: F401
    import app.domains.watchlist.models  # noqa: F401
    from app.core.database import get_db, init_db
    from app.services.bond import bond_conversion_carryover as svc

    init_db()

    if args.backup:
        _backup(args.backup)
        print(f'已备份到 {args.backup}')

    if args.scan:
        plans = scan(args.family)
        hits = [p for p in plans if p.get('bond_symbol')]
        for plan in plans:
            _print_plan(plan)
        applicable = [p for p in hits if p['applicable']]
        print(f'\n扫描：日期匹配 {len(hits)} 对，面值守恒通过 {len(applicable)} 对。')
        return 0 if applicable else 1

    if not args.bond or not args.stock:
        parser.error('需要 --bond 与 --stock（或用 --scan）')

    if args.undo:
        with get_db() as db:
            result = svc.undo_carryover(db, args.family, args.undo)
            db.commit()
        print(f'已撤销：{result}')
        return 0

    with get_db() as db:
        plan = svc.plan_carryover(db, args.family, bond_txn_id=args.bond, stock_txn_id=args.stock)
        _print_plan(plan)
        if not plan['applicable']:
            return 1
        if not args.apply:
            print('\n（只读试算。确认无误后加 --apply --confirm --backup <path> 写入）')
            return 0
        result = svc.apply_carryover(
            db,
            args.family,
            bond_txn_id=args.bond,
            stock_txn_id=args.stock,
            reason='#3607 可转债转股按账面价值结转',
            source='fix_tool',
        )
        # 非请求上下文：get_db 只保证关闭，提交时机由调用方决定（database.get_db docstring）。
        db.commit()
    print(
        f'\n已落库：组 {result["group_no"]}，审计日志 id={result["log_id"]}，'
        f'下游已实现变化 {Money.cents_to_yuan(result["realized_delta_cents"]):,.2f}'
    )
    return 0


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    raise SystemExit(main())
