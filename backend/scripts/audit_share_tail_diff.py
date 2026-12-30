# -*- coding: utf-8 -*-
"""只读统计：对账中心里 `quantity` 差异有多少张只是「平台舍入尾差」（源 CNB #1967）。

## 为什么要有它

「对账中心老提示份额对不上」到底是精度不够，还是数据真错，不能靠猜。
`reconciliation_service` 的域 B 判据是 `diff != 0`（最小单位 0.0001 份也算差异），
于是**每一张有尾差的持仓都进待办队列**，与「少记了一笔买入」长得一模一样。

本脚本把「尾差」变成一个可数的量：对每张 pending 的 `quantity` 差异，按平台规则
算出**理论上限**，看 `abs(diff)` 是否落在里面：

| venue | 平台确认规则 | 单笔理论上限 | 参与轧差的 N 笔上限 |
|---|---|---|---|
| OTC（场外公募） | 份额四舍五入到 2 位 | 0.005 份 | `0.005 × N` 份 |
| EXCHANGE（场内） | 份额截位到整数份 | 0.5 份 | `0.5` 份（整数份不随笔数累积，截位误差在买入端一次性发生） |
| 判不出场所 | — | — | 不判定（记 `unknown`，不猜） |

上限不是常量、也不随便放宽：**它由平台舍入规则推出**，并随笔数自适应——
20 笔流水时 0.01 份就不够用了，固定值还说不清来源。

## 语义边界（别把它读成「这些卡不用管」）

- **只读**：`mode=ro` 打开，不开写事务、不写库、不改任何差异行；
- `within` 只说明「这个差额在平台舍入能解释的范围内」**不代表**它就是对的——
  真库里既有 0.0004 份的真尾差，也有存量坏数据（例如单位写错差一万倍）；
- 判据口径与应用侧同源：流水类型取 `reconciliation_theory._ADD_TYPES / _SELL_TYPES`，
  有锚点（`snapshot_quantity` + `snapshot_date` 俱全）时只计**快照日之后**的流水，
  日期取 `confirm_date` 优先、`trade_date` 兜底（与 `theoretical_qty` 一致）；
  场所取 `core.venues.venue_of_row` 同构规则（本脚本是纯标准库版本，测试里对拍）。

## 用法（在 backend/ 目录下跑）

    python scripts/audit_share_tail_diff.py --db invest.db
    python scripts/audit_share_tail_diff.py --db invest.db --json-out tail_diff.json
"""

from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

DEFAULT_DB = 'invest.db'

# 与 app/services/reconciliation/reconciliation_theory.py 同一份流水类型口径（测试里对拍）
ADD_TYPES = ('buy', 'deposit', 'split')
SELL_TYPES = ('sell', 'withdraw')
# 只参与份额轧差的流水类型（quantity > 0 才算一笔有效流水）
SHARE_TYPES = ADD_TYPES + SELL_TYPES

# 份额最小单位（1 份 = 10000 最小单位，core/money.py SHARE_FACTOR）
SHARE_SCALE = 10000
# 场外：单笔 0.005 份 ⇒ 50 最小单位
OTC_TOL_UNITS_PER_FLOW = 50
# 场内：整数份截位，单笔上限 0.5 份 ⇒ 5000 最小单位（不随笔数累积）
EXCHANGE_TOL_UNITS = 5000

# 与 app/core/venues.py 同构的缺省推断（含 SH97xxxx 场内货基特例）
_OTC_ASSET_TYPES = ('fund', 'money_fund')
_EXCHANGE_ASSET_TYPES = ('stock', 'etf', 'bond', 'reverse_repo')
_SENTINEL = '__CASH__'


def venue_of_row(symbol: str | None, asset_type: str | None) -> str:
    """一行存量数据的 venue（复刻 `core/venues.venue_of_row` 的缺省口径）。

    只读工具不引 app 包；测试 `test_audit_share_tail_diff.py` 对拍两边一致。
    哨兵 `__CASH__` 恒无场所；`SH97xxxx` 是场内货基特例（asset_type 是货基却属场内）；
    其余按 asset_type 推断，判不出返回空串（不猜）。
    """
    s = (symbol or '').strip().upper()
    if s == _SENTINEL:
        return ''
    if s.startswith('SH97') and len(s) == 8 and s[4:].isdigit():
        return 'EXCHANGE'
    t = (asset_type or '').strip().lower()
    if t in _OTC_ASSET_TYPES:
        return 'OTC'
    if t in _EXCHANGE_ASSET_TYPES:
        return 'EXCHANGE'
    return ''


def _day(value) -> str:
    """日期归位到 YYYY-MM-DD（confirm_date 是 DATE、trade_date 是 DATETIME）。"""
    if not value:
        return ''
    return str(value)[:10]


def flow_day(txn: dict) -> str:
    """流水的有效日：confirm_date 优先、trade_date 兜底（与 reconciliation_theory.txn_date 同口径）。"""
    return _day(txn.get('confirm_date')) or _day(txn.get('trade_date'))


def participating_flows(txns: list[dict], position: dict | None) -> list[dict]:
    """参与份额轧差的流水：份额级类型、数量非 0；有锚点时只留快照日之后的。"""
    out = []
    anchor_day = _day((position or {}).get('snapshot_date'))
    has_anchor = (position or {}).get('snapshot_quantity') is not None and anchor_day
    for t in txns:
        if t.get('txn_type') not in SHARE_TYPES:
            continue
        if not t.get('quantity'):
            continue
        if has_anchor:
            day = flow_day(t)
            if not day or day <= anchor_day:
                continue
        out.append(t)
    return out


def tolerance_units(venue: str, n_flows: int) -> int | None:
    """理论上限（最小单位）；场所判不出时返回 None（不猜）。"""
    if venue == 'OTC':
        return OTC_TOL_UNITS_PER_FLOW * max(n_flows, 1)
    if venue == 'EXCHANGE':
        return EXCHANGE_TOL_UNITS
    return None


def classify(abs_diff: int, tol: int | None) -> str:
    """within / beyond / unknown（unknown = 场所判不出，不做结论）。"""
    if tol is None:
        return 'unknown'
    return 'within' if abs_diff <= tol else 'beyond'


def _bucket(abs_diff: int) -> str:
    """abs(diff) 分布桶（最小单位）：0 / <0.005 / <0.01 / <0.05 / <0.5 份 / ≥0.5 份。"""
    if abs_diff == 0:
        return '0'
    if abs_diff < OTC_TOL_UNITS_PER_FLOW:
        return '<0.005'
    if abs_diff < 100:
        return '<0.01'
    if abs_diff < 500:
        return '<0.05'
    if abs_diff < EXCHANGE_TOL_UNITS:
        return '<0.5'
    return '>=0.5'


def _load_positions(conn: sqlite3.Connection) -> dict[tuple, dict]:
    cols = {r[1] for r in conn.execute('PRAGMA table_info(positions)').fetchall()}
    has_anchor_cols = {'snapshot_quantity', 'snapshot_date'} <= cols
    has_norm = 'symbol_norm' in cols
    sql = 'SELECT %s FROM positions' % ', '.join(
        c
        for c in (
            'id',
            'ledger_id',
            'symbol',
            'symbol_norm' if has_norm else "'' AS symbol_norm",
            'type',
            'quantity',
            'snapshot_quantity' if has_anchor_cols else 'NULL AS snapshot_quantity',
            'snapshot_date' if has_anchor_cols else 'NULL AS snapshot_date',
        )
    )
    index: dict[tuple, dict] = {}
    for row in conn.execute(sql).fetchall():
        pos = {
            'id': row[0],
            'ledger_id': row[1],
            'symbol': row[2] or '',
            'symbol_norm': row[3] or '',
            'asset_type': row[4] or '',
            'quantity': row[5] or 0,
            'snapshot_quantity': row[6],
            'snapshot_date': row[7],
        }
        index[(pos['ledger_id'], pos['symbol'])] = pos
    return index


def _load_txns(conn: sqlite3.Connection) -> dict[tuple, list[dict]]:
    cols = {r[1] for r in conn.execute('PRAGMA table_info(transactions)').fetchall()}
    has_norm = 'symbol_norm' in cols
    has_confirm = 'confirm_date' in cols
    has_trade = 'trade_date' in cols
    sql = 'SELECT id, ledger_id, symbol, %s, position_id, type, quantity, %s, %s FROM transactions' % (
        'symbol_norm' if has_norm else "'' AS symbol_norm",
        'confirm_date' if has_confirm else 'NULL AS confirm_date',
        'trade_date' if has_trade else 'NULL AS trade_date',
    )
    out: dict[tuple, list[dict]] = {}
    for row in conn.execute(sql).fetchall():
        t = {
            'id': row[0],
            'ledger_id': row[1],
            'symbol': row[2] or '',
            'symbol_norm': row[3] or '',
            'position_id': row[4],
            'txn_type': row[5] or '',
            'quantity': row[6] or 0,
            'confirm_date': row[7],
            'trade_date': row[8],
        }
        out.setdefault((t['ledger_id'], t['symbol']), []).append(t)
        norm_key = (t['ledger_id'], t['symbol_norm'])
        if t['symbol_norm'] and norm_key != (t['ledger_id'], t['symbol']):
            out.setdefault(norm_key, []).append(t)
    return out


def _txns_for(pos: dict | None, key: tuple, txns_index: dict[tuple, list[dict]]) -> list[dict]:
    if pos is None:
        return txns_index.get(key, [])
    rows = txns_index.get(key, [])
    if rows:
        return rows
    if pos.get('symbol_norm'):
        return txns_index.get((pos['ledger_id'], pos['symbol_norm']), [])
    return []


def collect(conn: sqlite3.Connection) -> dict:
    """汇总 pending 的 quantity 差异：每张卡的差额 / 笔数 / 上限 / 归类 + 分布。"""
    positions = _load_positions(conn)
    txns_index = _load_txns(conn)
    rows = conn.execute(
        'SELECT id, ledger_id, symbol, diff FROM discrepancies '
        "WHERE discrepancy_type = 'quantity' AND status = 'pending' "
        'ORDER BY id'
    ).fetchall()

    items: list[dict] = []
    counts = {'within': 0, 'beyond': 0, 'unknown': 0}
    buckets: dict[str, int] = {}
    for disc_id, ledger_id, symbol, diff in rows:
        key = (ledger_id, symbol)
        pos = positions.get(key)
        flows = participating_flows(_txns_for(pos, key, txns_index), pos)
        venue = venue_of_row(symbol, (pos or {}).get('asset_type'))
        tol = tolerance_units(venue, len(flows))
        diff_units = int(diff or 0)
        verdict = classify(abs(diff_units), tol)
        counts[verdict] += 1
        buckets[_bucket(abs(diff_units))] = buckets.get(_bucket(abs(diff_units)), 0) + 1
        items.append(
            {
                'discrepancy_id': disc_id,
                'ledger_id': ledger_id,
                'symbol': symbol,
                'diff_units': diff_units,
                'abs_diff_shares': abs(diff_units) / SHARE_SCALE,
                'venue': venue or None,
                'position_id': (pos or {}).get('id'),
                'n_flows': len(flows),
                'tolerance_units': tol,
                'verdict': verdict,
            }
        )
    return {
        'total': len(items),
        'counts': counts,
        'buckets': buckets,
        'items': items,
    }


def _print_report(result: dict, db_label: str) -> None:
    print(f'库: {db_label}')
    print(f'pending 的 quantity 差异共 {result["total"]} 张')
    counts = result['counts']
    print(
        f'  容差内(within) {counts["within"]} 张 / 超容差(beyond) {counts["beyond"]} 张 '
        f'/ 判不出场所(unknown) {counts["unknown"]} 张'
    )
    labels = {
        '0': '0',
        '<0.005': '<0.005 份',
        '<0.01': '0.005 ~ 0.01 份',
        '<0.05': '0.01 ~ 0.05 份',
        '<0.5': '0.05 ~ 0.5 份',
        '>=0.5': '≥ 0.5 份',
    }
    print('\nabs(diff) 分布：')
    for key in ('0', '<0.005', '<0.01', '<0.05', '<0.5', '>=0.5'):
        n = result['buckets'].get(key, 0)
        if n:
            print(f'  {labels[key]:<18}{n:>4} 张')
    within = [it for it in result['items'] if it['verdict'] == 'within']
    if within:
        print('\n落在容差内的样例（最多 10 条）：')
        for it in within[:10]:
            print(
                f'  disc#{it["discrepancy_id"]} {it["symbol"]} diff={it["abs_diff_shares"]:g} 份 '
                f'venue={it["venue"]} 笔数={it["n_flows"]} 上限={it["tolerance_units"]} 最小单位'
            )
    print('\n（只读统计：未改动任何数据；within 只表示差额可被平台舍入解释，不等于可自动放过）')


def main() -> int:
    parser = argparse.ArgumentParser(description='只读统计：对账 quantity 差异里有多少是平台舍入尾差（#1967）')
    parser.add_argument('--db', default=DEFAULT_DB, help='SQLite 数据库路径（默认 invest.db）')
    parser.add_argument('--json-out', default=None, help='把结果写成 JSON 文件')
    args = parser.parse_args()

    db_path = Path(args.db)
    if not db_path.exists():
        print(f'[错误] 数据库不存在: {db_path}')
        return 1
    # mode=ro（不用 immutable=1：库常带未 checkpoint 的 WAL，immutable 会看不到新行）
    conn = sqlite3.connect(db_path.resolve().as_uri() + '?mode=ro', uri=True)
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        missing = {'discrepancies', 'positions', 'transactions'} - tables
        if missing:
            print('[错误] 目标库缺少表: %s' % ', '.join(sorted(missing)))
            return 1
        result = collect(conn)
    finally:
        conn.close()

    _print_report(result, str(db_path))
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
        print(f'\n已写入 JSON: {args.json_out}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
