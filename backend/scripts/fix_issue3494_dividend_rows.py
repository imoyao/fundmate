# -*- coding: utf-8 -*-
"""#3494 存量分红流水处置（owner 2026-12-26 逐条裁定，一次性脚本）。

## 背景

#3493 / #4118 已修掉「用今天份额补记历史分红」与「快照锚点按增量叠加」两处
代码根因；本脚本只处理**存量**已落库的错账，选择权在账本主人：

1. 金额错 7 条（``AMOUNT_FIXES``）：按除息日真实净份额（``held_shares_on`` 的
   reset 口径，2026-12-26 只读审计复核）改 ``amount`` 并同步 ``notes`` 里的份额；
   - 4333 012708 p253 ex 2026-06-09：除息日 3325.5467 份 → 13.30 元（1330 分）
   - 4334 012708 p253 ex 2026-07-09：除息日 11083.2244 份 → 44.33 元（4433 分）
   - 4335 012708 p253 ex 2026-08-10：除息日 11083.2244 份 → 44.33 元（4433 分）
   - 4336 012708 p253 ex 2026-09-08：快照锚点 11083.22 份 → 44.33 元（4433 分）
   - 4379 121011 p21 ex 2026-01-15：除息日 47.24 份 → 4.29 元（429 分）
   - 5089 014330 p311 ex 2025-11-25：除息日 220.16 份 → 5.17 元（517 分）
   - 7986 001414 p285 ex 2026-09-21：除息日 3440.97 份 → 14.11 元（1411 分）
2. 无持有证据 4 条（``DELETE_IDS``）：p339 020124 已于 2025-12-11 全卖且无新买入
   流水（仅 2026-08-12 快照 65.47 份，晚于两个除息日），p40 016600 已于 2024/2025
   清仓 —— 除息日份额均为 0，按「重算」语义删除。删除前按 ``dividend_recompute``
   口径按持仓写 ``adjustment_logs`` 整行快照（可凭 log_id 用 ``undo_recompute`` 恢复）。
3. 无买入流水的 118 条（含 001010 p329 的 4397-4401、014330 p397 的 5090、
   SH601995 p814 的 5312/4944）owner 裁定**维持现状**，不在本脚本范围。

## 安全闸门

- 默认 dry-run；``--apply`` 才写库；
- 写库前用 SQLite backup API 整库备份（WAL 下在线安全）；
- 幂等：行不存在跳过；已是目标值跳过；金额既非旧值也非目标值（疑似人工改过）报错退出；
- 快照键与 ``dividend_evidence_audit._snapshot`` 一致（``type`` → ``txn_type``，
  跳过派生列 ``symbol_norm``），保证 ``undo_recompute`` 能原样恢复。

用法（默认库 backend/invest.db，可 --db 指定）：
    python backend/scripts/fix_issue3494_dividend_rows.py           # dry-run
    python backend/scripts/fix_issue3494_dividend_rows.py --apply
"""

import argparse
import json
import sqlite3
from datetime import datetime
from pathlib import Path

DB = Path(__file__).resolve().parents[1] / 'invest.db'

# id: (期望 symbol, 期望 position_id, 旧金额(分), 新金额(分), 新 notes)
AMOUNT_FIXES = {
    4333: ('012708', 253, 2217, 1330, '基金分红 每份 0.004 元 × 3325.5467 份'),
    4334: ('012708', 253, 2217, 4433, '基金分红 每份 0.004 元 × 11083.2244 份'),
    4335: ('012708', 253, 2217, 4433, '基金分红 每份 0.004 元 × 11083.2244 份'),
    4336: ('012708', 253, 2217, 4433, '基金分红 每份 0.004 元 × 11083.22 份'),
    4379: ('121011', 21, 43, 429, '基金分红 每份 0.0908 元 × 47.24 份'),
    5089: ('014330', 311, 285, 517, '基金分红 每份 0.0235 元 × 220.16 份'),
    7986: ('001414', 285, 2822, 1411, '基金分红 每份 0.0041 元 × 3440.97 份'),
}

# id: (期望 symbol, 期望 position_id, 期望金额(分))
DELETE_IDS = {
    4387: ('020124', 339, 68),
    4388: ('020124', 339, 50),
    5988: ('016600', 40, 5),
    5990: ('016600', 40, 18),
}

AUTO_NOTES_PREFIX = '基金分红 每份'
SNAPSHOT_COLUMNS = (
    'id',
    'position_id',
    'trade_date',
    'status',
    'entry_status',
    'link_group_id',
    'position_name',
    'account_name',
    'type',
    'confirm_date',
    'import_hash',
    'notes',
    'created_at',
    'updated_at',
    'asset_type',
    'symbol',
    'price',
    'amount',
    'fee',
    'quantity',
    'ledger_id',
    'extra',
    'family_id',
    'realized_pnl',
    'source',
    'is_income',
    'commission',
    'stamp_duty',
    'transfer_fee',
    'other_fee',
    'plan_id',
    'covered_position_id',
)


def backup(db_path: Path) -> Path:
    target = db_path.with_name(f'{db_path.name}.bak-issue3494-{datetime.now():%Y%m%d-%H%M%S}')
    src = sqlite3.connect(db_path)
    dst = sqlite3.connect(target)
    try:
        src.backup(dst)
    finally:
        src.close()
        dst.close()
    return target


def load_rows(conn: sqlite3.Connection, ids: list[int]) -> dict[int, sqlite3.Row]:
    q = 'select id, family_id, symbol, position_id, type, amount, notes from transactions where id in (%s)' % (
        ','.join('?' * len(ids))
    )
    return {r['id']: r for r in conn.execute(q, ids)}


def row_snapshot(row: sqlite3.Row) -> dict:
    out = {}
    for col in SNAPSHOT_COLUMNS:
        if col in row.keys():
            out['txn_type' if col == 'type' else col] = row[col]
    return out


def plan_amount_fixes(rows: dict[int, sqlite3.Row]) -> tuple[list[tuple], list[str]]:
    todo, errors = [], []
    for tid, (symbol, pid, old_amt, new_amt, new_notes) in AMOUNT_FIXES.items():
        row = rows.get(tid)
        if row is None:
            errors.append(f'#{tid} 不存在')
            continue
        if row['symbol'] != symbol or row['position_id'] != pid:
            errors.append(f'#{tid} 归属不符：got {row["symbol"]}/p{row["position_id"]}，期望 {symbol}/p{pid}')
            continue
        if not (row['notes'] or '').startswith(AUTO_NOTES_PREFIX):
            errors.append(f'#{tid} notes 非自动分红前缀：{row["notes"]!r}')
            continue
        if row['amount'] == new_amt and row['notes'] == new_notes:
            continue  # 幂等：已处置
        if row['amount'] != old_amt:
            errors.append(f'#{tid} 金额既非旧值 {old_amt} 也非目标 {new_amt}：现 {row["amount"]}（疑似人工改过）')
            continue
        todo.append((new_amt, new_notes, tid))
    return todo, errors


def plan_deletes(rows: dict[int, sqlite3.Row]) -> tuple[list[dict], list[str]]:
    todo, errors = [], []
    for tid, (symbol, pid, old_amt) in DELETE_IDS.items():
        row = rows.get(tid)
        if row is None:
            continue  # 幂等：已删
        if row['symbol'] != symbol or row['position_id'] != pid or row['amount'] != old_amt:
            errors.append(
                f'#{tid} 与预期不符：{row["symbol"]}/p{row["position_id"]}/amt={row["amount"]}，'
                f'期望 {symbol}/p{pid}/amt={old_amt}'
            )
            continue
        if not (row['notes'] or '').startswith(AUTO_NOTES_PREFIX):
            errors.append(f'#{tid} notes 非自动分红前缀：{row["notes"]!r}')
            continue
        todo.append(
            {
                'id': tid,
                'position_id': row['position_id'],
                'family_id': row['family_id'],
                'symbol': row['symbol'],
                'amount': row['amount'],
                'notes': row['notes'],
            }
        )
    return todo, errors


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--db', default=str(DB), help='数据库路径（默认 backend/invest.db）')
    ap.add_argument('--apply', action='store_true')
    args = ap.parse_args()

    db_path = Path(args.db)
    conn = sqlite3.connect(db_path, timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute('pragma busy_timeout = 30000')
        ids = sorted([*AMOUNT_FIXES, *DELETE_IDS])
        rows = load_rows(conn, ids)
        # 删除快照需要整行：仅对将删除的行按 id 重新取全列
        full = {
            r['id']: r
            for r in conn.execute(
                'select * from transactions where id in (%s)' % ','.join('?' * len(DELETE_IDS)),
                list(DELETE_IDS),
            )
        }

        fixes, fix_errors = plan_amount_fixes(rows)
        deletes, del_errors = plan_deletes(rows)
        errors = fix_errors + del_errors
        if errors:
            for e in errors:
                print(f'[拒绝] {e}')
            raise SystemExit('存在与预期不符的行，中止（未写库）')

        print(f'待改金额 {len(fixes)} 条：')
        for new_amt, new_notes, tid in fixes:
            r = rows[tid]
            print(f'  #{tid} {r["symbol"]} p{r["position_id"]} {r["amount"]} 分 → {new_amt} 分 | {new_notes}')
        print(f'待删流水 {len(deletes)} 条：')
        for d in deletes:
            print(f'  #{d["id"]} {d["symbol"]} p{d["position_id"]} {d["amount"]} 分 {d["notes"]}')
        if not fixes and not deletes:
            print('目标行均已处置或不存在，无需操作。')
            return
        if not args.apply:
            print('\n[dry-run] 未写库。确认无误后加 --apply。')
            return

        bak = backup(db_path)
        print(f'\n已备份整库 → {bak}')

        with conn:
            for new_amt, new_notes, tid in fixes:
                conn.execute(
                    'update transactions set amount = ?, notes = ?, updated_at = CURRENT_TIMESTAMP where id = ?',
                    (new_amt, new_notes, tid),
                )
            by_pos: dict[tuple[int, int], list[dict]] = {}
            for d in deletes:
                by_pos.setdefault((d['family_id'], d['position_id']), []).append(d)
            for (family_id, pid), group in by_pos.items():
                before = [row_snapshot(full[d['id']]) for d in group]
                conn.execute(
                    'insert into adjustment_logs (action, before_json, after_json, reason, operator, family_id) '
                    'values (?, ?, ?, ?, ?, ?)',
                    (
                        'dividend_recompute',
                        json.dumps(before, ensure_ascii=False),
                        json.dumps([], ensure_ascii=False),
                        '#3494 存量处理：owner 裁定删除除息日无持有证据的自动分红（p%d）' % pid,
                        None,
                        family_id,
                    ),
                )
                for d in group:
                    conn.execute('delete from transactions where id = ?', (d['id'],))

        print(f'已改金额 {len(fixes)} 条，已删 {len(deletes)} 条并在 adjustment_logs 留快照。')
        left = conn.execute(
            'select count(*) from transactions where id in (%s)' % ','.join('?' * len(DELETE_IDS)),
            list(DELETE_IDS),
        ).fetchone()[0]
        print(f'复核：待删 {len(DELETE_IDS)} 条仍剩余 {left} 条；改后金额：')
        for tid in sorted(AMOUNT_FIXES):
            r = conn.execute('select id, symbol, amount, notes from transactions where id = ?', (tid,)).fetchone()
            print(f'  #{r["id"]} {r["symbol"]} {r["amount"]} 分 | {r["notes"]}')
    finally:
        conn.close()


if __name__ == '__main__':
    main()
