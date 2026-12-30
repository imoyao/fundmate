# -*- coding: utf-8 -*-
"""清理 MCP 流水导入 P0 写出的同指纹重复行（一次性工具）。

## 问题

``assign_hashes`` 曾把上游完全同形的行当成「分笔成交」，给第 2 条加 ``#2`` 后缀绕过
``(ledger_id, import_hash)`` 去重。指纹已含日期/代码/方向/数量/金额/费用，同形两行
没有任何字段可区分——实测账本 12 的 5014/5015、4419/4421、4897/4899 是同一次导入
写出的两笔。P0 修复已阻止新增，本工具只清存量。

## 候选判据（缺一不可，宁可漏删不可错删）

1. ``source='ths_stock'`` 且 ``import_hash`` 以 ``#2`` / ``#3`` 结尾；
2. 同 ``ledger_id`` 存在去掉后缀的 base 行（保留 id 较小的那条）；
3. 两行的 ``trade_date / symbol / type / amount / fee / quantity / price /
   asset_type / position_id / notes / account_name / family_id`` **逐字相等**；
4. 两行 ``created_at`` 相差不超过 5 秒（同一批）。

手工基金转换的 ``#conv-in`` / ``#conv-out`` / ``#conv-refund`` 不匹配后缀，永不入候选。

## 用法

    # 只读报告（默认）；有待清理行返回 1
    python -m app.tools.cleanup_mcp_flow_duplicates --db /path/invest.db

    # 写入：必须同时给 --confirm；写前强制 SQLite backup API 备份
    python -m app.tools.cleanup_mcp_flow_duplicates --db /path/invest.db --apply --confirm --backup /path/invest.bak

删行后对受影响的 ``position_id`` 调用系统唯一入口
``PositionService.recompute_position_from_transactions`` 重算份额/成本，不手写字段。
"""

import argparse
import re
import sqlite3
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

_SUFFIX_RE = re.compile(r'#([23])$')
_COMPARE_FIELDS = (
    'trade_date',
    'symbol',
    'type',
    'amount',
    'fee',
    'quantity',
    'price',
    'asset_type',
    'position_id',
    'notes',
    'account_name',
    'family_id',
)
_MAX_GAP_SECONDS = 5


def _connect(path: str) -> sqlite3.Connection:
    con = sqlite3.connect(f'file:{Path(path).as_posix()}?mode=ro', uri=True)
    con.row_factory = sqlite3.Row
    con.execute('PRAGMA temp_store=MEMORY')
    return con


def _parse_time(value: Any) -> datetime:
    return datetime.fromisoformat(str(value or '').replace(' ', 'T'))


def find_candidates(con: sqlite3.Connection) -> list[tuple[sqlite3.Row, sqlite3.Row]]:
    """返回 (drop, base) 对；每对都通过严格同形 + 同批校验。"""
    rows = con.execute(
        """SELECT * FROM transactions
           WHERE source='ths_stock' AND (import_hash LIKE '%#2' OR import_hash LIKE '%#3')
           ORDER BY id"""
    ).fetchall()
    pairs: list[tuple[sqlite3.Row, sqlite3.Row]] = []
    for row in rows:
        base_hash = _SUFFIX_RE.sub('', row['import_hash'] or '')
        base = con.execute(
            'SELECT * FROM transactions WHERE ledger_id=? AND import_hash=? ORDER BY id LIMIT 1',
            (row['ledger_id'], base_hash),
        ).fetchone()
        if base is None or base['id'] >= row['id']:
            continue
        if any(row[field] != base[field] for field in _COMPARE_FIELDS):
            continue
        try:
            gap = abs((_parse_time(row['created_at']) - _parse_time(base['created_at'])).total_seconds())
        except ValueError:
            continue
        if gap > _MAX_GAP_SECONDS:
            continue
        pairs.append((row, base))
    return pairs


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


def report(pairs: list[tuple[sqlite3.Row, sqlite3.Row]]) -> None:
    if not pairs:
        print('没有待清理的 MCP 同指纹重复行。')
        return
    for drop, base in pairs:
        print(
            f'drop id={drop["id"]} hash={drop["import_hash"]} | keep id={base["id"]} hash={base["import_hash"]} | '
            f'ledger={drop["ledger_id"]} date={drop["trade_date"][:10]} symbol={drop["symbol"]} '
            f'type={drop["type"]} qty={drop["quantity"]} price={drop["price"]} amount={drop["amount"]} '
            f'fee={drop["fee"]} position={drop["position_id"]} gap='
            f'{(_parse_time(drop["created_at"]) - _parse_time(base["created_at"])).total_seconds():.3f}s'
        )
    print(f'共 {len(pairs)} 行待清理。')


def apply_cleanup(db_path: str, pairs: list[tuple[sqlite3.Row, sqlite3.Row]]) -> int:
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from app.domains.transactions.models import Transaction
    from app.services.position.position_service import PositionService

    before_con = _connect(db_path)
    try:
        drop_ids = [int(drop['id']) for drop, _ in pairs]
        affected = sorted({int(drop['position_id']) for drop, _ in pairs if drop['position_id']})
        before = {pid: position_snapshot(before_con, pid) for pid in affected}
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
        engine.dispose()

    after_con = _connect(db_path)
    try:
        for pid in affected:
            print(f'position {pid}: before={before[pid]} after={position_snapshot(after_con, pid)}')
        remaining = find_candidates(after_con)
    finally:
        after_con.close()
    print(f'复检残留 {len(remaining)} 行。')
    return 0 if not remaining else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', required=True, help='要检查/清理的 invest.db 路径')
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
        pairs = find_candidates(con)
    finally:
        con.close()
    report(pairs)
    if not args.apply:
        return 1 if pairs else 0

    backup_db(args.db, args.backup)
    print(f'已备份到 {args.backup}')
    return apply_cleanup(args.db, pairs)


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    raise SystemExit(main())
