# -*- coding: utf-8 -*-
"""一次性修复：逆回购历史流水的「本金」把手续费也算了进去（2026-12-02）。

背景
----
交割单的「发生金额」对买入 = 成交金额 + 手续费、对卖出 = 成交金额 − 手续费。
`position_orphan_flows._create_cash_transfer_transaction` 此前直接用发生金额当本金，
于是真库 4 笔逆回购的「在途本金」都比成交金额多出几毛手续费：

| id   | 标的       | 记录值（发生金额） | 成交金额   | 手续费 |
|------|------------|--------------------|------------|--------|
| 1655 | SH204007   | 60,000.30          | 60,000.00  | 0.30   |
| 1661 | SZ131801   | 100,000.50         | 100,000.00 | 0.50   |
| 1705 | SH204001   | 21,000.02          | 21,000.00  | 0.02   |
| 2459 | SH204001   | 21,000.02          | 21,000.00  | 0.02   |

写入层已改为「本金 = |发生金额| ∓ fee」（同 PR），本脚本只修**已经落库的历史行**。

判据（只修逆回购，不碰货基）
----------------------------
逆回购在上海按 1000 元、深圳按 100 元整数倍成交，故：

    remainder = amount % unit
    0 < remainder <= 100（分） ⇒ 本金 = amount − remainder，fee = remainder

`unit` 由代码前缀决定（SH→100000 分、SZ→10000 分）。`remainder > 100` 分说明这不是
手续费（可能是金额录错），**跳过并报告**，不替使用者猜。`fee` 已有值的行也跳过
（说明导入时已带费用明细）。

安全设计
--------
- **必须显式指定 `--db`，无默认值**：一次性脚本不猜库路径。
- **默认 dry-run**：只打印将改动的行；写库需显式 `--apply`。
- **`--rollback-out`**：输出逐行反向 UPDATE，可精确回滚。
- 刻意用 **sqlite3 直连**而不是 ORM：脚本只改 `transactions` 三列，用 ORM 需要
  先把全仓 mapper 都注册齐（`Ledger` ↔ `Fund` 的 relationship 在仅导入
  `Transaction` 时会解析失败），为一个三列 UPDATE 引入整套模型不值得。

用法
----
  cd backend
  pdm run python scripts/fix_reverse_repo_principal_fee.py --db invest.db
  pdm run python scripts/fix_reverse_repo_principal_fee.py --db invest.db --apply \\
      --rollback-out rollback_reverse_repo_fee.sql
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from dataclasses import dataclass
from pathlib import Path

#: 逆回购最小成交单位（分）：沪市 1000 元、深市 100 元。
UNIT_CENTS = {'SH': 100_000, 'SZ': 10_000}
#: 视为手续费的差额上限（分）：超过 1 元多半是金额录错，不猜。
MAX_FEE_CENTS = 100

_SELECT_SQL = """
SELECT id, symbol, type, amount
  FROM transactions
 WHERE asset_type = 'reverse_repo'
   AND type IN ('buy', 'sell')
   AND position_id IS NULL
   AND covered_position_id IS NULL
   AND (fee IS NULL OR fee = 0)
 ORDER BY id
"""


@dataclass
class Fix:
    txn_id: int
    symbol: str
    txn_type: str
    old_amount: int
    new_amount: int
    fee: int


def _unit_of(symbol: str) -> int | None:
    return UNIT_CENTS.get((symbol or '')[:2].upper())


def collect_fixes(conn: sqlite3.Connection) -> tuple[list[Fix], list[tuple[int, str, int]]]:
    """返回 `(可修复项, 跳过项)`；跳过项 = `(id, symbol, remainder)`，供人工核对。"""
    fixes: list[Fix] = []
    skipped: list[tuple[int, str, int]] = []
    for txn_id, symbol, txn_type, amount in conn.execute(_SELECT_SQL):
        unit = _unit_of(symbol)
        if not unit or not amount:
            continue
        remainder = amount % unit
        if remainder == 0:
            continue
        if remainder > MAX_FEE_CENTS:
            skipped.append((txn_id, symbol, remainder))
            continue
        fixes.append(
            Fix(
                txn_id=txn_id,
                symbol=symbol,
                txn_type=txn_type,
                old_amount=amount,
                new_amount=amount - remainder,
                fee=remainder,
            )
        )
    return fixes, skipped


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='修复逆回购历史流水的本金/手续费（默认 dry-run）')
    parser.add_argument('--db', required=True, help='SQLite 数据库路径（相对 backend 或绝对路径）')
    parser.add_argument('--apply', action='store_true', help='真正写库（缺省只打印）')
    parser.add_argument('--rollback-out', help='把反向 UPDATE 写到该文件')
    args = parser.parse_args(argv)

    db_path = Path(args.db).expanduser()
    if not db_path.is_file():
        print(f'数据库不存在：{db_path}', file=sys.stderr)
        return 2

    conn = sqlite3.connect(db_path)
    try:
        fixes, skipped = collect_fixes(conn)
        for fix in fixes:
            print(
                f'#{fix.txn_id} {fix.symbol} {fix.txn_type}: {fix.old_amount} → {fix.new_amount} 分（fee={fix.fee} 分）'
            )
        for txn_id, symbol, remainder in skipped:
            print(f'跳过 #{txn_id} {symbol}：差额 {remainder} 分 > {MAX_FEE_CENTS} 分，不是手续费形态')
        print(f'合计：{len(fixes)} 行可修复，{len(skipped)} 行跳过')

        if not fixes:
            return 0
        if not args.apply:
            print('dry-run：未写库（确认无误后加 --apply）')
            return 0

        conn.executemany(
            'UPDATE transactions SET amount = ?, fee = ? WHERE id = ?',
            [(fix.new_amount, fix.fee, fix.txn_id) for fix in fixes],
        )
        conn.commit()
        print(f'已写库：{len(fixes)} 行')

        if args.rollback_out:
            lines = [f'UPDATE transactions SET amount={fix.old_amount}, fee=0 WHERE id={fix.txn_id};' for fix in fixes]
            Path(args.rollback_out).write_text('\n'.join(lines) + '\n', encoding='utf-8')
            print(f'回滚 SQL：{args.rollback_out}')
        return 0
    finally:
        conn.close()


if __name__ == '__main__':
    raise SystemExit(main())
