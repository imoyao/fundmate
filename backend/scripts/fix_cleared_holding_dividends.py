# -*- coding: utf-8 -*-
"""修复「清仓后仍被自动分红 job 记账」的存量数据。

背景：卖出流水曾以 symbol=NULL 的悬空状态入库，事后 reattach 时 recompute=false，
持仓行没被标记 cleared；自动分红 job 只看 active + 份额 > 0，于是把清仓之后的
分红事件又按旧份额算了一遍（020106 实踩）。

本脚本做两件事（--apply 才真正写）：
1. 删除指定代码、指定日期之后、带「基金分红 每份」备注的自动分红流水；
2. 把这些流水涉及的持仓行改为 cleared，并把锚点重置为「0 份 / 0 成本 / 清仓日 /
   manual」——不重置锚点的话，下一次净值回填仍会按旧快照把持仓复活。

用法（cwd = backend/，PDM 解释器）：
    pdm run python scripts/fix_cleared_holding_dividends.py --symbol 020106 --after 2026-04-01 --clear-on 2026-01-13
    pdm run python scripts/fix_cleared_holding_dividends.py --symbol 020106 --after 2026-04-01 --clear-on 2026-01-13 --apply

--apply 前会先用 SQLite backup API 把整库备份到 invest.db.bak-<时间戳>。
"""

import argparse
import sqlite3
from datetime import datetime
from pathlib import Path

DB = Path(__file__).resolve().parents[1] / 'invest.db'
DIVIDEND_TYPES = ('dividend', 'dividend_cash', 'dividend_reinvest')


def backup(db_path: Path) -> Path:
    target = db_path.with_name(f'{db_path.name}.bak-{datetime.now():%Y%m%d-%H%M%S}')
    src = sqlite3.connect(db_path)
    dst = sqlite3.connect(target)
    try:
        src.backup(dst)
    finally:
        src.close()
        dst.close()
    return target


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--symbol', required=True)
    ap.add_argument('--after', required=True, help='分红交易日下界 YYYY-MM-DD')
    ap.add_argument('--clear-on', required=True, help='清仓确认日 YYYY-MM-DD')
    ap.add_argument('--db', default=str(DB), help='数据库路径（默认 backend/invest.db）')
    ap.add_argument('--apply', action='store_true')
    args = ap.parse_args()

    db_path = Path(args.db)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            f'select id, position_id, trade_date, amount, notes from transactions '
            f'where symbol = ? and type in ({",".join("?" * len(DIVIDEND_TYPES))}) '
            f"and trade_date >= ? and notes like '基金分红 每份%' order by id",
            (args.symbol, *DIVIDEND_TYPES, args.after),
        ).fetchall()
        if not rows:
            print('没有匹配的分红流水，无需修复。')
            return
        position_ids = sorted({r['position_id'] for r in rows if r['position_id'] is not None})
        print(f'待删除分红流水 {len(rows)} 条：')
        for r in rows:
            print(f'  #{r["id"]} pos={r["position_id"]} {r["trade_date"]} {r["amount"] / 100:.2f}元 {r["notes"]}')
        print('待清仓持仓：')
        for pid in position_ids:
            p = conn.execute(
                'select id, account_name, quantity, ownership_status, snapshot_date, anchor_kind '
                'from positions where id = ?',
                (pid,),
            ).fetchone()
            print(f'  #{pid} {dict(p) if p else "持仓不存在"}')

        if not args.apply:
            print('\n[dry-run] 未写库。确认无误后加 --apply。')
            return

        bak = backup(db_path)
        print(f'\n已备份整库 → {bak}')
        ids = [r['id'] for r in rows]
        conn.executemany('delete from transactions where id = ?', [(i,) for i in ids])
        for pid in position_ids:
            conn.execute(
                "update positions set quantity = 0, ownership_status = 'cleared', cleared_at = ?, "
                'snapshot_quantity = 0, snapshot_avg_price = 0, snapshot_date = ?, '
                "anchor_kind = 'manual' where id = ?",
                (args.clear_on, args.clear_on, pid),
            )
        conn.commit()
        print(f'已删除 {len(ids)} 条流水，已清仓 {len(position_ids)} 个持仓行。')
        left = conn.execute(
            f'select count(*) from transactions where symbol = ? and type in '
            f'({",".join("?" * len(DIVIDEND_TYPES))}) and trade_date >= ?',
            (args.symbol, *DIVIDEND_TYPES, args.after),
        ).fetchone()[0]
        print(f'复核：{args.symbol} 在 {args.after} 之后剩余分红流水 {left} 条。')
    finally:
        conn.close()


if __name__ == '__main__':
    main()
