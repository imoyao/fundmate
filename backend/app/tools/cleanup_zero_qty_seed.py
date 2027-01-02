# -*- coding: utf-8 -*-
"""清理 2026-08-29 旧零张 seed 遗留（M29/P5 #4293，源 #3608）。

## 问题

2026-08-29 的批量种子给一批转债（以及少量同形货基）写入了 ``quantity=0``、
``price=0`` 的买入/卖出流水（``source`` 为 NULL），之后的新导入（MCP 流水同步 /
同花顺重导）又写了一遍带真实张数的同交易流水；两套并存 ⇒ 同日同向重复计入金额，
零张行还污染成本与对账。金额差来自口径差（券商成交金额 vs 张数×价格），落在
0.10~0.69 元、< 1%（#3608 实测）。

## 候选判据（缺一不可，宁可漏删不可错删）

1. **零张侧**：``COALESCE(quantity,0)=0``、``COALESCE(amount,0)>0``、
   ``COALESCE(source,'')=''``、``type ∈ (buy, sell)``、``realized_pnl`` 为空或 0；
2. **存在配对真实行**：同 ``position_id`` / ``type`` / 交易日（**确认日优先**取前 10 位，
   与 #3608 复现 SQL 同向），``b.id<>a.id``，``b.quantity>0``，``b.amount>0``，
   金额差 ≤ 1%（``|b.amount-a.amount|*100 <= |b.amount|``）；
3. 两侧 ``import_hash`` 均不含特殊后缀标记（``#conv-`` / ``:keep`` / ``#2`` / ``#3``）。

## 用法

    # 只读报告（默认）；有待清理行返回 1
    python -m app.tools.cleanup_zero_qty_seed --db backend/invest.db [--ledger 12]

    # 写入：必须同时给 --confirm / --backup / --audit；写前强制 SQLite backup API 备份
    python -m app.tools.cleanup_zero_qty_seed --db backend/invest.db --ledger 12 \
        --apply --confirm --backup /tmp/invest.bak --audit /tmp/audit.json

删行后对受影响 ``position_id`` 调用系统唯一入口
``PositionService.recompute_position_from_transactions`` 重算，不手写字段；
守恒断言：受影响持仓 quantity 不变、realized_pnl 合计不变、整账本持仓市值不变。
"""

import argparse
import json
import sqlite3
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

_EXCLUDED_HASH_MARKS = ('#conv-', ':keep', '#2', '#3')

_CANDIDATE_SQL = """
SELECT a.*
FROM transactions a
WHERE COALESCE(a.quantity, 0) = 0
  AND COALESCE(a.amount, 0) > 0
  AND COALESCE(a.source, '') = ''
  AND a.type IN ('buy', 'sell')
  AND COALESCE(a.realized_pnl, 0) = 0
  {ledger_filter}
  AND EXISTS (
    SELECT 1 FROM transactions b
    WHERE b.position_id = a.position_id
      AND b.type = a.type
      AND b.id <> a.id
      AND COALESCE(b.quantity, 0) > 0
      AND b.amount > 0
      AND SUBSTR(COALESCE(b.confirm_date, b.trade_date), 1, 10)
          = SUBSTR(COALESCE(a.confirm_date, a.trade_date), 1, 10)
      AND ABS(b.amount - a.amount) * 100 <= ABS(b.amount)
  )
ORDER BY a.position_id, a.id
"""


def _connect_ro(path: str) -> sqlite3.Connection:
    con = sqlite3.connect(f'file:{Path(path).as_posix()}?mode=ro', uri=True)
    con.row_factory = sqlite3.Row
    return con


def _excluded(row: sqlite3.Row) -> bool:
    marker = str(row['import_hash'] or '')
    return any(mark in marker for mark in _EXCLUDED_HASH_MARKS)


def find_candidates(con: sqlite3.Connection, ledger: Optional[int] = None) -> list[sqlite3.Row]:
    """返回待删的旧零张种子行（已排除特殊 hash 标记）。"""
    ledger_filter = 'AND a.ledger_id = ?' if ledger is not None else ''
    params: tuple = (ledger,) if ledger is not None else ()
    rows = con.execute(_CANDIDATE_SQL.format(ledger_filter=ledger_filter), params).fetchall()
    return [row for row in rows if not _excluded(row)]


def find_pairs(con: sqlite3.Connection, row: sqlite3.Row) -> list[sqlite3.Row]:
    """给出一条零张行对应的「保留侧真实行」id 列表（复核用）。"""
    sql = """
    SELECT id, source, quantity, price, amount, import_hash
    FROM transactions
    WHERE position_id = ?
      AND type = ?
      AND id <> ?
      AND COALESCE(quantity, 0) > 0
      AND amount > 0
      AND SUBSTR(COALESCE(confirm_date, trade_date), 1, 10)
          = SUBSTR(COALESCE(?, ?), 1, 10)
      AND ABS(amount - ?) * 100 <= ABS(amount)
    ORDER BY id
    """
    day_first = row['confirm_date'] or row['trade_date']
    day_second = row['trade_date']
    return con.execute(
        sql, (row['position_id'], row['type'], row['id'], day_first, day_second, row['amount'])
    ).fetchall()


def report(con: sqlite3.Connection, candidates: list[sqlite3.Row], ledger: Optional[int]) -> None:
    if not candidates:
        print('没有待清理的旧零张 seed 遗留。')
        return
    by_pos: dict[int, list[sqlite3.Row]] = {}
    for row in candidates:
        by_pos.setdefault(int(row['position_id'] or 0), []).append(row)
    print(f'共 {len(by_pos)} 个持仓 / {len(candidates)} 行待清理：')
    for pid, rows in sorted(by_pos.items()):
        markets = sorted({row['symbol'] for row in rows})
        print(f'  position {pid} {markets} → drop ids={[row["id"] for row in rows]}')
    print(f'（账本过滤：{ledger if ledger is not None else "全部"}）')


def backup_db(src: str, dst: str) -> None:
    """必须用 backup API：invest.db 可能有未 checkpoint 的 -wal，cp 会拷到陈旧快照。"""
    Path(dst).parent.mkdir(parents=True, exist_ok=True)
    source = sqlite3.connect(f'file:{src}?mode=ro', uri=True)
    try:
        destination = sqlite3.connect(dst)
        try:
            source.backup(destination)
        finally:
            destination.close()
    finally:
        source.close()


def _position_snapshot(con: sqlite3.Connection, position_id: int) -> dict[str, Any]:
    row = con.execute(
        'SELECT quantity, avg_price, current_price, ownership_status, cleared_at FROM positions WHERE id=?',
        (position_id,),
    ).fetchone()
    snap = dict(row) if row else {}
    realized = con.execute(
        'SELECT COALESCE(SUM(realized_pnl), 0) FROM transactions WHERE position_id=?', (position_id,)
    ).fetchone()
    snap['realized_pnl_sum'] = realized[0] if realized else 0
    return snap


def _ledger_value(con: sqlite3.Connection, ledger: Optional[int]) -> tuple[int, float]:
    """(流水行数, 持仓市值元)；市值口径与前端一致：qty × price / 1e8。"""
    where = 'WHERE ledger_id=?' if ledger is not None else ''
    params: tuple = (ledger,) if ledger is not None else ()
    row = con.execute(
        f'SELECT count(*) AS n, (SELECT COALESCE(SUM(quantity * current_price), 0) / 100000000.0 '
        f'FROM positions {where}) AS mv FROM transactions {where}',
        params + params if ledger is not None else (),
    ).fetchone()
    return int(row['n']), round(float(row['mv'] or 0), 2)


def _audit_payload(
    *,
    db_path: str,
    ledger: Optional[int],
    candidates: list[sqlite3.Row],
    pairs: dict[int, list[dict]],
    before_pos: dict[int, dict],
    after_pos: dict[int, dict],
    before_val: tuple[int, float],
    after_val: tuple[int, float],
) -> dict[str, Any]:
    return {
        'tool': 'cleanup_zero_qty_seed',
        'rule': 'M29/P5 #4293 / #3608：零张旧种子 + 配对真实行（金额差≤1%）',
        'executed_at': datetime.now().isoformat(timespec='seconds'),
        'db': str(db_path),
        'ledger': ledger,
        'deleted_count': len(candidates),
        'deleted': [
            {
                'id': int(row['id']),
                'ledger_id': row['ledger_id'],
                'position_id': row['position_id'],
                'symbol': row['symbol'],
                'type': row['type'],
                'amount': row['amount'],
                'confirm_date': row['confirm_date'],
                'trade_date': row['trade_date'],
                'kept_rows': pairs.get(int(row['id']), []),
            }
            for row in candidates
        ],
        'before_positions': before_pos,
        'after_positions': after_pos,
        'ledger_value_before': before_val,
        'ledger_value_after': after_val,
    }


def apply_cleanup(
    db_path: str,
    candidates: list[sqlite3.Row],
    ledger: Optional[int],
    audit_path: str,
) -> int:
    from sqlalchemy import bindparam, create_engine, text
    from sqlalchemy.orm import sessionmaker

    from app.domains.transactions.models import Transaction
    from app.services.position.position_service import PositionService

    drop_ids = sorted({int(row['id']) for row in candidates})
    affected = sorted({int(row['position_id']) for row in candidates if row['position_id']})

    before_con = _connect_ro(db_path)
    try:
        before_pos = {pid: _position_snapshot(before_con, pid) for pid in affected}
        pairs = {int(row['id']): [dict(p) for p in find_pairs(before_con, row)] for row in candidates}
        before_val = _ledger_value(before_con, ledger)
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

    ledgers = sorted({int(row['ledger_id']) for row in candidates if row['ledger_id']})
    if ledgers:
        with engine.begin() as conn:
            conn.execute(
                text('DELETE FROM pnl_daily_snapshots WHERE ledger_id IN :ids').bindparams(
                    bindparam('ids', expanding=True)
                ),
                {'ids': ledgers},
            )
    engine.dispose()

    after_con = _connect_ro(db_path)
    try:
        after_pos = {pid: _position_snapshot(after_con, pid) for pid in affected}
        after_val = _ledger_value(after_con, ledger)
        remaining = find_candidates(after_con, ledger)
    finally:
        after_con.close()

    audit = _audit_payload(
        db_path=db_path,
        ledger=ledger,
        candidates=candidates,
        pairs=pairs,
        before_pos=before_pos,
        after_pos=after_pos,
        before_val=before_val,
        after_val=after_val,
    )
    Path(audit_path).parent.mkdir(parents=True, exist_ok=True)
    Path(audit_path).write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding='utf-8')

    # 守恒断言（任一不成立即非零退出，需人工核对 + 可用备份恢复）
    broken = []
    for pid in affected:
        if before_pos.get(pid, {}).get('quantity') != after_pos.get(pid, {}).get('quantity'):
            broken.append(f'position {pid} quantity 变化：{before_pos.get(pid)} -> {after_pos.get(pid)}')
        if before_pos.get(pid, {}).get('realized_pnl_sum') != after_pos.get(pid, {}).get('realized_pnl_sum'):
            broken.append(f'position {pid} realized_pnl 合计变化')
    if before_val[1] != after_val[1]:
        broken.append(f'持仓市值变化：{before_val[1]} -> {after_val[1]}')
    if remaining:
        broken.append(f'残留候选 {len(remaining)} 行')
    if broken:
        print('守恒断言失败：')
        for item in broken:
            print(f'  RED: {item}')
        print(f'审计文件：{audit_path}（可用 --backup 文件恢复）')
        return 1

    print(
        f'删除 {len(drop_ids)} 行，重算 {len(affected)} 个持仓；复检残留 0 行；'
        f'持仓市值 {before_val[1]} → {after_val[1]}（守恒）；审计文件 {audit_path}。'
    )
    return 0


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', required=True, help='invest.db 路径')
    parser.add_argument('--ledger', type=int, help='只处理指定账本')
    parser.add_argument('--apply', action='store_true', help='实际删除（默认只读）')
    parser.add_argument('--confirm', action='store_true', help='--apply 必须同时给此开关')
    parser.add_argument('--backup', help='备份路径；--apply 时必填')
    parser.add_argument('--audit', help='审计 JSON 输出路径；--apply 时必填')
    args = parser.parse_args(argv)

    if args.apply and (not args.confirm or not args.backup or not args.audit):
        parser.error('--apply 必须同时给 --confirm、--backup、--audit')

    con = _connect_ro(args.db)
    try:
        candidates = find_candidates(con, args.ledger)
        before_val = _ledger_value(con, args.ledger)
        print(f'清理前：流水 {before_val[0]} 行，持仓市值 {before_val[1]} 元。')
        report(con, candidates, args.ledger)
    finally:
        con.close()

    if not args.apply:
        return 1 if candidates else 0

    backup_db(args.db, args.backup)
    print(f'已备份到 {args.backup}')
    code = apply_cleanup(args.db, candidates, args.ledger, args.audit)
    con = _connect_ro(args.db)
    try:
        after_val = _ledger_value(con, args.ledger)
        print(f'清理后：流水 {after_val[0]} 行，持仓市值 {after_val[1]} 元。')
    finally:
        con.close()
    return code


if __name__ == '__main__':
    sys.exit(main())
