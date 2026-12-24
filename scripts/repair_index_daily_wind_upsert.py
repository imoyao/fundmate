#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""#4000 幂等修复：用万得真实点位**就地覆盖**残留的错值，不删整段。

## 与 `switch_index_daily_source_to_wind.py` 的分工

换源脚本走「逐只删整段 → 整段写」，适合第一次整段迁源。它要求一次取回全历史，
中途失败靠单事务回滚兜底。当前现场不同：10 只 `.WI` 的历史主体**已经是**
`wind/raw`，只是 2025-12-19~12-22 有一批旧进程回写的 `jiucaishuo` 错值
（与万得同日重叠 0 行，共 2384 行）。删整段会把本来干净的历史也一起删掉。

`index_daily` 的写入语义是 `(index_code, trade_date)` upsert：已有行若
`(source, price_mode) != ('wind', 'raw')` 就更新为万得真实点位，已经是
`wind/raw` 的行原样保留，缺失日期补插。故本脚本**不删任何行**、天然幂等——
重跑一次只会得到 `updated=0 / inserted=0`，且中途失败整体回滚不留缺口。

## 成本纪律

一次取数 = 11 只 `index_kline` 调用（一只一次、复用会话、间隔节流），约 6.6 积分；
**不碰**按量计费的 EDB 接口。上游报「账户积分余额不足 / QPS」时熔断，
任何一只失败即整批放弃、不写半套。

## 用法

    python scripts/repair_index_daily_wind_upsert.py --db backend/invest.db          # dry-run
    python scripts/repair_index_daily_wind_upsert.py --db backend/invest.db --apply  # 备份 + 单事务覆盖
"""

import argparse
import pathlib
import sqlite3
import sys
from typing import Any, Dict, List, Tuple

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import switch_index_daily_source_to_wind as sw  # noqa: E402

#: 已确认的万得真实点位口径
_WIND_SOURCE = 'wind'
_WIND_MODE = 'raw'


def plan_for_code(
    con: sqlite3.Connection, code: str, rows: List[Dict[str, Any]]
) -> Tuple[List[tuple], List[tuple], int]:
    """返回 `(待更新行, 待插入行, 已是 wind/raw 行数)`。

    只改错值与缺失行，不重写已经是 `wind/raw` 的行——既省写库往返，也保证幂等。
    """
    existing = {
        d: (source, mode)
        for d, source, mode in con.execute(
            'select trade_date, source, price_mode from index_daily where index_code = ?', (code,)
        )
    }
    updates: List[tuple] = []
    inserts: List[tuple] = []
    keep = 0
    for item in rows:
        day = item['trade_date'].isoformat()
        close = item['close']
        current = existing.get(day)
        if current is None:
            inserts.append((code, day, close, _WIND_SOURCE, _WIND_MODE))
        elif current == (_WIND_SOURCE, _WIND_MODE):
            keep += 1
        else:
            updates.append((close, _WIND_SOURCE, _WIND_MODE, code, day))
    return updates, inserts, keep


def upsert(con: sqlite3.Connection, payload: Dict[str, List[Dict[str, Any]]]) -> Tuple[int, int]:
    """单事务就地覆盖 + 补缺；返回 `(更新行数, 插入行数)`。"""
    updated = inserted = 0
    with con:
        for code, rows in payload.items():
            updates, inserts, _ = plan_for_code(con, code, rows)
            if updates:
                con.executemany(
                    'update index_daily set close = ?, ret_pct = null, source = ?, price_mode = ?'
                    ' where index_code = ? and trade_date = ?',
                    updates,
                )
            if inserts:
                con.executemany(
                    'insert into index_daily (index_code, trade_date, close, ret_pct, source, price_mode)'
                    ' values (?, ?, ?, null, ?, ?)',
                    inserts,
                )
            updated += len(updates)
            inserted += len(inserts)
    return updated, inserted


def main() -> int:
    parser = argparse.ArgumentParser(description='#4000 万得真实点位幂等覆盖（不删整段）')
    parser.add_argument('--db', default='backend/invest.db', help='SQLite 库路径')
    parser.add_argument('--apply', action='store_true', help='真正写库（默认 dry-run）')
    args = parser.parse_args()

    db_path = pathlib.Path(args.db)
    if not db_path.exists():
        print(f'库不存在: {db_path}')
        return 2

    sw._load_env()
    codes = sw._load_wind_codes()
    payload = sw._fetch(codes)
    missing = [c for c in codes if c not in payload]
    if missing:
        print(f'✗ 未取到：{missing}——整批放弃（不写半套）')
        return 1

    con = sqlite3.connect(f'file:{db_path.as_posix()}?mode=rw', uri=True)
    try:
        failed = False
        totals = [0, 0]
        print()
        for code in codes:
            rows = payload[code]
            problems = sw._validate(code, rows)
            if problems:
                failed = True
                print(f'  ✗ {code}: {problems}')
                continue
            updates, inserts, keep = plan_for_code(con, code, rows)
            totals[0] += len(updates)
            totals[1] += len(inserts)
            print(
                f'  ✓ {code:<12} 万得 {len(rows):>5} 条 | '
                f'待覆盖错值 {len(updates):>4} / 待补缺 {len(inserts):>3} / 已是 raw {keep:>5}'
            )
        if failed:
            print('\n校验未通过，未写库。')
            return 1
        print(f'\n合计：待覆盖错值 {totals[0]} 行 / 待补缺 {totals[1]} 行')
        if not args.apply:
            print('[dry-run] 未写库。加 --apply 执行「备份 → 单事务幂等覆盖」。')
            return 0

        backup = sw.backup(db_path)
        print(f'已备份：{backup}')
        updated, inserted = upsert(con, payload)
        print(f'✓ 完成：覆盖 {updated} 行 / 补插 {inserted} 行（未删除任何行）')
        return 0
    finally:
        con.close()


if __name__ == '__main__':
    sys.exit(main())
