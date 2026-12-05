# -*- coding: utf-8 -*-
"""交易表 uq_txn_import_hash 唯一索引：存量冲突清理 + 建索引（一次性 CLI）。

用法（backend 目录）：

    # 只读预览（默认）：列出将删 / 将改写的行
    python scripts/fix_txn_import_hash_index.py --db /path/invest.db

    # 真正执行：必须同时给 --confirm 与 --backup（SQLite backup API）
    python scripts/fix_txn_import_hash_index.py --db /path/invest.db \
        --apply --confirm --backup /path/invest.bak

逻辑全在 ``app.core.migrations_transactions``，本脚本只做备份与开关守卫。
"""

import argparse
import sqlite3
import sys
from pathlib import Path

from sqlalchemy import create_engine

from app.core.migrations_transactions import INDEX_NAME, cleanup_and_index, find_conflicts, index_exists


def _backup(src: str, dst: str) -> None:
    """SQLite backup API：invest.db 有未 checkpoint 的 -wal，shutil.copy2 会拷到陈旧快照。"""
    target = Path(dst)
    target.parent.mkdir(parents=True, exist_ok=True)
    source = sqlite3.connect(f'file:{Path(src).as_posix()}?mode=ro', uri=True)
    try:
        destination = sqlite3.connect(dst)
        try:
            source.backup(destination)
        finally:
            destination.close()
    finally:
        source.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', required=True, help='invest.db 路径')
    parser.add_argument('--apply', action='store_true', help='真正写入（默认只读）')
    parser.add_argument('--confirm', action='store_true', help='--apply 必须同时给此开关')
    parser.add_argument('--backup', help='备份路径；--apply 时必填')
    args = parser.parse_args()

    if args.apply and not args.confirm:
        parser.error('--apply 必须同时给 --confirm')
    if args.apply and not args.backup:
        parser.error('--apply 必须给 --backup')

    engine = create_engine(f'sqlite:///{Path(args.db).as_posix()}')
    with engine.connect() as conn:
        if index_exists(conn):
            print(f'索引 {INDEX_NAME} 已存在，无需处理。')
            return 0
        plans = find_conflicts(conn)
    print(
        f'冲突组 {len(plans)}；将删除 {sum(len(p["delete_ids"]) for p in plans)} 行'
        f'（完全同形重复），改写 {sum(len(p["suffix_ids"]) for p in plans)} 行 hash（不同业务）。'
    )
    for plan in plans:
        print(
            f'  ledger={plan["ledger_key"]} hash={plan["import_hash"][:12]} '
            f'{plan["kind"]} sigs={plan["signatures"]} '
            f'delete={plan["delete_ids"]} suffix={plan["suffix_ids"]}'
        )
    if not args.apply:
        print('（只读预览，未写入。）')
        return 1 if plans else 0

    _backup(args.db, args.backup)
    print(f'已备份到 {args.backup}')
    result = cleanup_and_index(engine)
    print(f'完成：删除 {result["deleted"]} 行，改写 {result["suffixed"]} 行，索引创建={result["index_created"]}。')
    with engine.connect() as conn:
        remaining = find_conflicts(conn)
        built = index_exists(conn)
        print(f'复检冲突组 {len(remaining)}；索引存在={built}。')
    return 0 if not remaining and built else 1


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    raise SystemExit(main())
