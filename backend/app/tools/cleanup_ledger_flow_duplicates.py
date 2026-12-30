# -*- coding: utf-8 -*-
"""清理「同一笔业务被两次导入」写出的重复流水（一次性工具）。

## 问题

账本 12（同花顺/银河）历史上被导入过多次：2026-08-29 的批量种子、2026-11-02/03 的
手工补录、2026-11-30 的 MCP 流水同步。前几批写出的行 ``trade_date`` 全是 NULL，
日期只落在 ``confirm_date``；而 MCP 同步的「近似重复」判据只按 ``trade_date`` 建索引，
NULL 日期与真实日期永远对不上，于是同一笔交易又被写了一遍。指纹（``import_hash``）
也救不了：各导入通道的指纹公式不同，同一笔交易算出的是两个不同字符串。

后果是持仓份额成倍虚高（多只标的正好 2.00 倍），账本 12 市值 61.8 万，实际约 37 万。

## 候选判据（缺一不可，宁可漏删不可错删）

1. 同 ``ledger_id`` 下，``(symbol, type, amount, fee, quantity, price,
   COALESCE(trade_date, confirm_date) 的日期部分)`` **完全相同**；
2. 组内至少有一行 ``trade_date IS NULL``（老导入通道的缺陷签名），**或者**组内所有行
   都是「无指纹、无份额、无价格」的纯现金行（如货基卖出回款自动申购）——这两类才
   属于真正的重复导入；手工录入的同额同日两笔（有 trade_date、有份额）不会被误伤；
3. 组内保留一行：优先有 ``trade_date`` 的，其次 ``source='ths_stock'`` 的，最后取最小 id；
4. 手工基金转换的 ``#conv-in`` / ``#conv-out`` / ``#conv-refund`` 与 ``:keep`` 后缀行
   永不入候选。

删行后对受影响的 ``position_id`` 调用系统唯一入口
``PositionService.recompute_position_from_transactions`` 重算份额/成本，不手写字段。

## 用法

    # 只读报告（默认）；有待清理行返回 1
    python -m app.tools.cleanup_ledger_flow_duplicates --db /path/invest.db

    # 写入：必须同时给 --confirm；写前强制 SQLite backup API 备份
    python -m app.tools.cleanup_ledger_flow_duplicates --db /path/invest.db \
        --apply --confirm --backup /path/invest.bak

    # 限定账本
    python -m app.tools.cleanup_ledger_flow_duplicates --db /path/invest.db --ledger 12
"""

import argparse
import sqlite3
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

_GROUP_FIELDS = ('symbol', 'type', 'amount', 'fee', 'quantity', 'price')
_EXCLUDED_HASH_MARKS = ('#conv-', ':keep', '#2', '#3')


def _connect(path: str) -> sqlite3.Connection:
    con = sqlite3.connect(f'file:{Path(path).as_posix()}?mode=ro', uri=True)
    con.row_factory = sqlite3.Row
    con.execute('PRAGMA temp_store=MEMORY')
    return con


def _day(row: sqlite3.Row) -> str:
    """**交易优先**——与 `dates.effective_day_expr` 同向，与 `txn_day` 相反。

    它是 `_group_key` 的一部分（去重键），换方向会把「同日只有确认日」的行拆成两组、
    改掉整个去重结果。**不可**为「统一口径」改成确认优先。
    """
    value = row['trade_date'] or row['confirm_date'] or ''
    return str(value)[:10]


def _group_key(row: sqlite3.Row) -> tuple:
    return (row['ledger_id'],) + tuple(row[field] for field in _GROUP_FIELDS) + (_day(row),)


def _excluded(row: sqlite3.Row) -> bool:
    marker = str(row['import_hash'] or '')
    return any(mark in marker for mark in _EXCLUDED_HASH_MARKS)


def _rank(row: sqlite3.Row) -> tuple:
    """排序键：有 trade_date > 来自 MCP 同步 > id 小。"""
    return (1 if row['trade_date'] else 0, 1 if row['source'] == 'ths_stock' else 0, -int(row['id']))


def _indistinguishable(members: list[sqlite3.Row]) -> bool:
    """两条完全无法区分的现金行也算重复。

    货基「卖出回款自动申购」这类行没有份额（quantity/price 都是 0），能描述它的只有
    「日期 + 方向 + 金额」。同账本同日同额同方向、又都没有指纹，就没有任何字段能把
    它们区分成两笔——和 P0 同形行同一个判据：宁可少记一笔，不能多记一笔。
    """
    return all(row['import_hash'] is None and not row['quantity'] and not row['price'] for row in members)


def find_groups(con: sqlite3.Connection, ledger: Optional[int] = None) -> list[tuple[sqlite3.Row, list[sqlite3.Row]]]:
    """返回 ``(keep, drops)`` 列表；每个 drops 都通过业务字段全等 + NULL 日期签名校验。"""
    where = 'WHERE ledger_id=?' if ledger else ''
    params: tuple = (ledger,) if ledger else ()
    rows = con.execute(f'SELECT * FROM transactions {where} ORDER BY id', params).fetchall()
    buckets: dict[tuple, list[sqlite3.Row]] = {}
    for row in rows:
        if _excluded(row):
            continue
        buckets.setdefault(_group_key(row), []).append(row)

    groups: list[tuple[sqlite3.Row, list[sqlite3.Row]]] = []
    for members in buckets.values():
        if len(members) < 2:
            continue
        if not any(row['trade_date'] is None for row in members) and not _indistinguishable(members):
            continue  # 全是带日期的行：可能是同日的两笔真实成交，不动
        ordered = sorted(members, key=_rank, reverse=True)
        keep, drops = ordered[0], ordered[1:]
        if keep['trade_date'] is None and any(row['trade_date'] for row in drops):
            continue  # 反向保护：不删掉有日期的行
        groups.append((keep, drops))
    return groups


def report(groups: list[tuple[sqlite3.Row, list[sqlite3.Row]]]) -> None:
    if not groups:
        print('没有待清理的重复流水。')
        return
    total = sum(len(drops) for _, drops in groups)
    for keep, drops in groups[:40]:
        print(
            f'keep id={keep["id"]} src={keep["source"]} date={_day(keep)} symbol={keep["symbol"]} '
            f'type={keep["type"]} qty={keep["quantity"]} price={keep["price"]} amount={keep["amount"]} '
            f'| drop ids={[row["id"] for row in drops]}'
        )
    if len(groups) > 40:
        print(f'…… 其余 {len(groups) - 40} 组省略')
    print(f'共 {len(groups)} 组、{total} 行待清理。')


def backup_db(src: str, dst: str) -> None:
    """必须用 backup API：invest.db 有未 checkpoint 的 -wal，cp 会拷到陈旧快照。"""
    target = Path(dst)
    target.parent.mkdir(parents=True, exist_ok=True)
    source = sqlite3.connect(f'file:{src}?mode=ro', uri=True)
    try:
        destination = sqlite3.connect(dst)
        try:
            source.backup(destination)
        finally:
            destination.close()
    finally:
        source.close()


def position_snapshot(con: sqlite3.Connection, position_id: int) -> dict[str, Any]:
    row = con.execute(
        'SELECT quantity, avg_price, current_price, ownership_status, cleared_at FROM positions WHERE id=?',
        (position_id,),
    ).fetchone()
    return dict(row) if row else {}


def ledger_value(con: sqlite3.Connection, ledger: Optional[int]) -> tuple[int, float]:
    """返回 (流水行数, 持仓市值元)——市值口径与前端一致：qty × price / 1e8。"""
    where = 'WHERE ledger_id=?' if ledger else ''
    params: tuple = (ledger,) if ledger else ()
    rows = con.execute(
        f'SELECT count(*) AS n, (SELECT COALESCE(SUM(quantity * current_price), 0) / 100000000.0 '
        f'FROM positions {where}) AS mv FROM transactions {where}',
        params + params if ledger else (),
    ).fetchone()
    return int(rows['n']), round(float(rows['mv'] or 0), 2)


def apply_cleanup(
    db_path: str, groups: list[tuple[sqlite3.Row, list[sqlite3.Row]]], ledger: Optional[int] = None
) -> int:
    from sqlalchemy import bindparam, create_engine, text
    from sqlalchemy.orm import sessionmaker

    from app.domains.transactions.models import Transaction
    from app.services.position.position_service import PositionService

    drop_ids = sorted({int(row['id']) for _, drops in groups for row in drops})
    affected = sorted({int(row['position_id']) for _, drops in groups for row in drops if row['position_id']})

    before_con = _connect(db_path)
    try:
        before_pos = {pid: position_snapshot(before_con, pid) for pid in affected}
    finally:
        before_con.close()

    engine = create_engine(f'sqlite:///{Path(db_path).as_posix()}')
    session = sessionmaker(bind=engine)()
    try:
        session.query(Transaction).filter(Transaction.id.in_(drop_ids)).delete(synchronize_session=False)
        session.flush()
        for pid in affected:
            PositionService.recompute_position_from_transactions(session, pid)
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()

    # 持仓结构变了：日快照（按账本+日期存）会与新持仓对不上，整账本作废让下次计算重建
    ledgers = sorted({int(row['ledger_id']) for _, drops in groups for row in drops})
    if ledgers:
        with engine.begin() as conn:
            conn.execute(
                text('DELETE FROM pnl_daily_snapshots WHERE ledger_id IN :ids').bindparams(
                    bindparam('ids', expanding=True)
                ),
                {'ids': ledgers},
            )
    engine.dispose()

    after_con = _connect(db_path)
    try:
        for pid in affected:
            after = position_snapshot(after_con, pid)
            if before_pos.get(pid) != after:
                print(f'position {pid}: {before_pos.get(pid)} -> {after}')
        remaining = find_groups(after_con, ledger)
    finally:
        after_con.close()
    print(f'删除 {len(drop_ids)} 行，重算 {len(affected)} 个持仓；复检残留 {len(remaining)} 组。')
    return 0 if not remaining else 1


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', required=True, help='要检查/清理的 invest.db 路径')
    parser.add_argument('--ledger', type=int, help='只处理指定账本')
    parser.add_argument('--apply', action='store_true', help='实际删除（默认只读）')
    parser.add_argument('--confirm', action='store_true', help='--apply 必须同时给此开关')
    parser.add_argument('--backup', help='备份路径；--apply 时必填')
    args = parser.parse_args(argv)

    if args.apply and not args.confirm:
        parser.error('--apply 必须同时给 --confirm')
    if args.apply and not args.backup:
        parser.error('--apply 必须给 --backup')

    con = _connect(args.db)
    try:
        groups = find_groups(con, args.ledger)
        rows, value = ledger_value(con, args.ledger)
        print(f'清理前：流水 {rows} 行，持仓市值 {value} 元。')
    finally:
        con.close()

    report(groups)
    if not args.apply:
        return 1 if groups else 0

    backup_db(args.db, args.backup)
    print(f'已备份到 {args.backup}')
    code = apply_cleanup(args.db, groups, args.ledger)
    con = _connect(args.db)
    try:
        rows, value = ledger_value(con, args.ledger)
        print(f'清理后：流水 {rows} 行，持仓市值 {value} 元。')
    finally:
        con.close()
    return code


def _now() -> str:
    return datetime.now().strftime('%Y%m%d-%H%M%S')


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    raise SystemExit(main())
