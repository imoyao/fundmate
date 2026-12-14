# -*- coding: utf-8 -*-
"""清理「AI 识别补录把已存在的流水又写了一遍」留下的重复（一次性工具）。

## 事故（2026-12-04，基金 010710 / 007450）

用户用 AI 识别把一张对账单补录进账本，识别给的是「确认日 + 确认净值」，
而库里 2026-06-11 手工导入的是「确认日 + 截图净值（少两位）」。两个来源的
``import_hash`` 必然不同（指纹含 ``source`` 与 ``nav``），于是：

- 预览阶段判不出重复（当时只有精确指纹判据）；
- 落库撞不上 ``uq_txn_import_hash``；
- 重复的 **卖出** 还按账本的「卖出回款自动申购」配置，各生成了一条
  ``001010`` 现金基金买入（二次污染）。

实测：010710 补录 16 条里 14 条是重复；007450 补录 8 条里 1 条是重复，
连带多出 5 条现金申购。持仓份额随之虚高（010710 显示 619.29 万份）。

## 判据（与 ``services/importer/near_duplicate.py`` 同口径，缺一不可）

1. 同 ``ledger_id`` / 同 ``symbol`` / 同方向；
2. ``confirm_date`` ±1 天（缺失回退 ``trade_date``）；
3. 金额相对差 ≤ 1%、两边都有份额时份额相对差 ≤ 0.5%；
4. **一对一消费**：一条旧流水只能抵掉一条新行（同日同额的两笔真实申购不会被吃）；
5. 只删「本次批次」（``created_at >= --since``）里的行，旧行一律不动。

连带清理：被删的 **卖出** 触发的「卖出回款自动申购类现金产品」行，
按「同账本 + 同金额 + 日期 ±1 天」一对一配掉。

## 用法

    # 只读报告（默认）
    python -m app.tools.cleanup_ai_import_duplicates --db backend/invest.db

    # 写入：必须同时给 --confirm 与 --backup（用 SQLite backup API，wal 安全）
    python -m app.tools.cleanup_ai_import_duplicates --db backend/invest.db \
        --since '2026-12-04 14:00' --apply --confirm --backup backend/invest.bak

删行后调用 ``PositionService.recompute_position_from_transactions`` 重算受影响持仓，
并作废受影响账本的日快照（份额结构变了，旧快照会让当日盈亏失真）。
"""

import argparse
import sqlite3
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Optional

from app.tools.cleanup_ledger_flow_duplicates import apply_cleanup, backup_db, position_snapshot  # noqa: F401

#: 与 services/importer/near_duplicate.py 保持一致（由
#: tests/services/importer/test_near_duplicate.py::test_tool_thresholds_match_service 守住）
DATE_WINDOW = 1
AMOUNT_TOL = 0.01
SHARES_TOL = 0.005
#: 金额「完全相同」的容差；同额时份额放宽到 2%（同 services/importer/near_duplicate）
EXACT_AMOUNT_TOL = 0.0001
SHARES_TOL_EXACT = 0.02

#: 账本「卖出回款自动申购」写出的现金行标记（position_sell_command.py）
AUTO_CASH_NOTE = '卖出回款自动申购类现金产品'


def _connect(path: str) -> sqlite3.Connection:
    con = sqlite3.connect(f'file:{Path(path).as_posix()}?mode=ro', uri=True)
    con.row_factory = sqlite3.Row
    con.execute('PRAGMA temp_store=MEMORY')
    return con


def _day(row: sqlite3.Row) -> str:
    """确认日优先——与 `domains.transactions.dates.txn_day` 同向（AI 导入普遍只填确认日）。

    勿与 `cleanup_ledger_flow_duplicates._day`（交易优先）互换：那份是**去重键**的一部分。
    """
    return str(row['confirm_date'] or row['trade_date'] or '')[:10]


def _parse_day(value: str) -> Optional[date]:
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _close(a: float, b: float, tol: float) -> bool:
    base = max(abs(a), abs(b), 1.0)
    return abs(a - b) / base <= tol


def _is_near(new: sqlite3.Row, old: sqlite3.Row) -> bool:
    new_day, old_day = _parse_day(_day(new)), _parse_day(_day(old))
    if new_day is None or old_day is None:
        return False
    if abs((new_day - old_day).days) > DATE_WINDOW:
        return False
    if not _close(float(new['amount'] or 0), float(old['amount'] or 0), AMOUNT_TOL):
        return False
    if new['quantity'] and old['quantity']:
        # 金额精确相同时放宽份额容差：同额却因两次净值口径不同（2 位 vs 4 位）
        # 算出差 1%~2% 的份额，是同一笔的已知形态（2026-12-14 ledger 15 实测 21/30 组）。
        tol = (
            SHARES_TOL_EXACT
            if _close(float(new['amount'] or 0), float(old['amount'] or 0), EXACT_AMOUNT_TOL)
            else SHARES_TOL
        )
        return _close(float(new['quantity']), float(old['quantity']), tol)
    return True


def _cash_drops(new_rows: list[sqlite3.Row], sell_drops: list[sqlite3.Row]) -> list[sqlite3.Row]:
    """被删卖出连带生成的现金申购：同金额 + 日期 ±1 天，一对一。"""
    cash_pool = [r for r in new_rows if AUTO_CASH_NOTE in str(r['notes'] or '')]
    out: list[sqlite3.Row] = []
    for sell in sell_drops:
        if str(sell['type'] or '') != 'sell':
            continue
        for cash in cash_pool:
            if cash in out:
                continue
            sell_day, cash_day = _parse_day(_day(sell)), _parse_day(_day(cash))
            if sell_day is None or cash_day is None:
                continue
            if cash['amount'] == sell['amount'] and abs((sell_day - cash_day).days) <= DATE_WINDOW:
                out.append(cash)
                break
    return out


def _rows_by_id(con: sqlite3.Connection, ids: list[int]) -> list[sqlite3.Row]:
    if not ids:
        return []
    marks = ','.join('?' * len(ids))
    return con.execute(f'SELECT * FROM transactions WHERE id IN ({marks})', ids).fetchall()


def find_groups(con: sqlite3.Connection, since: str, ledger: Optional[int] = None) -> list[tuple]:
    """返回 ``(keep, drops)`` 列表：keep 是库里原有的那一笔，drops 是本批重复行。"""
    where = 'AND ledger_id=?' if ledger else ''
    params: tuple = (ledger,) if ledger else ()
    new_rows = con.execute(
        f'SELECT * FROM transactions WHERE created_at >= ? {where} ORDER BY id', (since,) + params
    ).fetchall()
    old_rows = con.execute(
        f'SELECT * FROM transactions WHERE created_at < ? {where} ORDER BY id', (since,) + params
    ).fetchall()

    old_index: dict[tuple, list[sqlite3.Row]] = {}
    for row in old_rows:
        old_index.setdefault((row['ledger_id'], row['symbol'], row['type']), []).append(row)

    groups: list[tuple] = []
    sell_drops: list[sqlite3.Row] = []
    for row in new_rows:
        if AUTO_CASH_NOTE in str(row['notes'] or ''):
            continue  # 现金连带行不参与主判据，下面单独配
        pool = old_index.get((row['ledger_id'], row['symbol'], row['type'])) or []
        for unit in pool:
            if _is_near(row, unit):
                pool.remove(unit)  # 一对一消费
                groups.append((unit, [row]))
                if str(row['type'] or '') == 'sell':
                    sell_drops.append(row)
                break

    seen = {int(r['id']) for _, drops in groups for r in drops}
    for cash in _cash_drops(new_rows, sell_drops):
        if int(cash['id']) in seen:
            continue
        groups.append((None, [cash]))
        seen.add(int(cash['id']))
    return groups


def _net_shares(con: sqlite3.Connection, ledger_id, symbol: str, drop_ids: set) -> int:
    """清理后该标的的净份额（库内单位 0.0001 份），用于人工核对份额闭环。"""
    total = 0
    for row in con.execute(
        'SELECT id, type, quantity FROM transactions WHERE ledger_id=? AND symbol=?', (ledger_id, symbol)
    ):
        if int(row['id']) in drop_ids:
            continue
        qty = int(row['quantity'] or 0)
        total += qty if str(row['type'] or '') == 'buy' else -qty
    return total


def report(con: sqlite3.Connection, groups: list[tuple], new_rows_total: int) -> None:
    if not groups:
        print('没有待清理的重复流水。')
        return
    drops = [r for _, ds in groups for r in ds]
    dups = [r for r in drops if AUTO_CASH_NOTE not in str(r['notes'] or '')]
    cash = [r for r in drops if AUTO_CASH_NOTE in str(r['notes'] or '')]
    for keep, ds in groups:
        row = ds[0]
        origin = (
            f'keep id={keep["id"]} {_day(keep)} qty={keep["quantity"]} price={keep["price"]}' if keep else '连带现金'
        )
        print(
            f'drop id={row["id"]} {str(row["type"] or ""):<4} {_day(row)} '
            f'symbol={row["symbol"]} qty={row["quantity"]} price={row["price"]} amount={row["amount"]} '
            f'| {origin}'
        )
    print(
        f'\n本批共 {new_rows_total} 行；判定重复 {len(dups)} 行、连带现金 {len(cash)} 行，'
        f'合计待删 {len(drops)} 行（保留 {new_rows_total - len(drops)} 行）。'
    )
    # 份额闭环：清理后每个标的的净份额应与「清仓卖出」相互印证（≈0）。明显不为 0
    # 说明还有判据之外的重复（日期被读错、超出 ±1 天窗口），这里只提示不自动删——
    # 判据之外的删除必须人工确认（2026-12-04：010710 就有一条日期差了 21 天）。
    drop_ids = {int(r['id']) for r in drops}
    seen = set()
    for _, ds in groups:
        row = ds[0]
        if AUTO_CASH_NOTE in str(row['notes'] or ''):
            continue
        key = (row['ledger_id'], row['symbol'])
        if key in seen:
            continue
        seen.add(key)
        print(f'  清理后 {row["symbol"]} 净份额 = {_net_shares(con, *key, drop_ids):,}（0.0001 份）')


def orphan_targets(con: sqlite3.Connection, pairs: set) -> list[tuple]:
    """同一账本 + 标的下，孤儿流水（``position_id IS NULL``）能挂回的**唯一**持仓。

    补录历史时会踩到：老流水当初挂的持仓行已被删（#2343 之前清仓是删行），
    新导入的流水新建了一条持仓 ⇒ 老卖出成了孤儿，重算时看不见它，刚清仓的标的
    又「复活」成有份额。只在「该账本该标的恰好一条持仓」时才挂，避免挂错。
    """
    out = []
    for ledger_id, symbol in sorted(pairs):
        orphan = con.execute(
            'SELECT count(*) FROM transactions WHERE ledger_id=? AND symbol=? AND position_id IS NULL',
            (ledger_id, symbol),
        ).fetchone()[0]
        if not orphan:
            continue
        pids = [
            row[0]
            for row in con.execute('SELECT id FROM positions WHERE ledger_id=? AND symbol=?', (ledger_id, symbol))
        ]
        if len(pids) == 1:
            out.append((ledger_id, symbol, pids[0], orphan))
    return out


def relink_orphans(db_path: str, targets: list[tuple]) -> None:
    from sqlalchemy import create_engine

    engine = create_engine(f'sqlite:///{Path(db_path).as_posix()}')
    try:
        with engine.begin() as conn:
            for ledger_id, symbol, pid, _ in targets:
                conn.exec_driver_sql(
                    'UPDATE transactions SET position_id=? WHERE ledger_id=? AND symbol=? AND position_id IS NULL',
                    (pid, ledger_id, symbol),
                )
    finally:
        engine.dispose()


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description='清理 AI 识别补录产生的重复流水（默认只读）')
    parser.add_argument('--db', required=True, help='invest.db 路径')
    parser.add_argument('--since', default=datetime.now().strftime('%Y-%m-%d 00:00'), help='本批次的 created_at 起点')
    parser.add_argument('--ledger', type=int, default=None, help='限定账本')
    parser.add_argument('--apply', action='store_true', help='执行删除（需同时给 --confirm 与 --backup）')
    parser.add_argument('--confirm', action='store_true', help='确认执行')
    parser.add_argument('--backup', default='', help='写前备份路径（SQLite backup API）')
    parser.add_argument(
        '--also-drop',
        default='',
        help='人工确认后追加删除的流水 id（逗号分隔）——用于份额闭环证明重复、但日期超出 ±1 天窗口的行',
    )
    parser.add_argument(
        '--relink-orphans',
        action='store_true',
        help='把本批涉及的账本+标的下的孤儿流水挂回唯一持仓（补录历史后老卖出失联会让清仓复活）',
    )
    args = parser.parse_args(argv)

    extra_ids = [int(x) for x in args.also_drop.replace('，', ',').split(',') if x.strip().isdigit()]
    con = _connect(args.db)
    try:
        groups = find_groups(con, args.since, args.ledger)
        extra = _rows_by_id(con, extra_ids)
        if len(extra) != len(extra_ids):
            print(
                f'拒绝执行：--also-drop 里有不存在的 id（{sorted(set(extra_ids) - {int(r["id"]) for r in extra})}）',
                file=sys.stderr,
            )
            return 2
        groups.extend((None, [row]) for row in extra)
        total = con.execute(
            'SELECT count(*) FROM transactions WHERE created_at >= ?' + (' AND ledger_id=?' if args.ledger else ''),
            (args.since,) + ((args.ledger,) if args.ledger else ()),
        ).fetchone()[0]
        report(con, groups, total)
        pairs = {
            (ds[0]['ledger_id'], ds[0]['symbol']) for _, ds in groups if AUTO_CASH_NOTE not in str(ds[0]['notes'] or '')
        }
        orphans = orphan_targets(con, pairs)
        for ledger_id, symbol, pid, count in orphans:
            print(f'  孤儿流水 {symbol}（账本 {ledger_id}）{count} 条可挂回持仓 {pid}（--relink-orphans 启用）')
        if not groups:
            return 0
        if not args.apply:
            print('\n（只读模式；确认无误后加 --apply --confirm --backup <路径> 执行）')
            return 1
    finally:
        con.close()

    if not args.confirm or not args.backup:
        print('拒绝执行：--apply 必须同时给 --confirm 与 --backup <路径>', file=sys.stderr)
        return 2
    backup_db(args.db, args.backup)
    print(f'\n已备份到 {args.backup}')
    if orphans and args.relink_orphans:
        relink_orphans(args.db, orphans)
        print(f'已挂回孤儿流水 {sum(count for *_, count in orphans)} 条')
    return apply_cleanup(args.db, groups, args.ledger)


if __name__ == '__main__':
    sys.exit(main())
