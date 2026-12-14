# -*- coding: utf-8 -*-
"""场外基金分红 ``asset_type`` 修复脚本（``scripts/repair_fund_dividend_asset_type.py``）的护栏测试。

每条用例钉一条「脚本不许做」的保证（#3627）：

1. 只改 ``asset_type`` / ``symbol_norm`` 两列，其余审计列逐行不变；
2. 带交易所前缀的场内标的（``SZ162411`` 这类 LOF）**不动** —— 它的 ``EXCHANGE:`` 是正确的；
3. 持仓品种不是场外基金（``etf`` / ``bond``）的不进候选；
4. 同一 symbol 在多个账本里持仓品种不一致 ⇒ 跳过并报出，不猜；
5. 幂等：``--apply`` 后重跑命中 0 行；
6. 默认 dry-run 一行不写，且不动 DB 文件（不产生备份）。
"""

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / 'scripts' / 'repair_fund_dividend_asset_type.py'

#: 脚本里 ``FROZEN_COLUMNS`` 的镜像 —— 改脚本必须同步改这里（不 import，避免把
#: 脚本当模块加载：它有 ``raise SystemExit(main())`` 的入口约定）。
FROZEN = (
    'position_id',
    'trade_date',
    'confirm_date',
    'quantity',
    'price',
    'amount',
    'fee',
    'realized_pnl',
    'import_hash',
    'ledger_id',
    'position_name',
    'account_name',
    'notes',
    'status',
    'source',
)

SCHEMA = (
    'CREATE TABLE transactions ('
    '  id INTEGER PRIMARY KEY, symbol TEXT, type TEXT, asset_type TEXT, symbol_norm TEXT,'
    '  position_id INTEGER, trade_date TEXT, confirm_date TEXT, quantity REAL, price REAL,'
    '  amount INTEGER, fee INTEGER, realized_pnl INTEGER, import_hash TEXT, ledger_id INTEGER,'
    '  position_name TEXT, account_name TEXT, notes TEXT, status TEXT, source TEXT'
    ');'
    'CREATE TABLE positions (id INTEGER PRIMARY KEY, symbol TEXT, type TEXT, ledger_id INTEGER);'
)


def _txn(txn_id, symbol, *, txn_type='dividend', asset_type='stock', symbol_norm=None, **over):
    row = {
        'id': txn_id,
        'symbol': symbol,
        'type': txn_type,
        'asset_type': asset_type,
        'symbol_norm': symbol_norm if symbol_norm is not None else f'EXCHANGE:SZ{symbol}',
        'position_id': 7,
        'trade_date': '2026-11-20',
        'confirm_date': '2026-11-21',
        'quantity': 0.0,
        'price': 0.0,
        'amount': 1234,
        'fee': 0,
        'realized_pnl': 0,
        'import_hash': f'hash-{txn_id}',
        'ledger_id': 1,
        'position_name': '某场外基金',
        'account_name': '某账户',
        'notes': '分红',
        'status': 'confirmed',
        'source': 'manual',
    }
    row.update(over)
    return row


def _make_db(path, txns, positions):
    conn = sqlite3.connect(str(path))
    conn.executescript(SCHEMA)
    for t in txns:
        cols = ', '.join(t)
        marks = ', '.join(f':{c}' for c in t)
        conn.execute(f'INSERT INTO transactions ({cols}) VALUES ({marks})', t)
    for p in positions:
        conn.execute('INSERT INTO positions (symbol, type, ledger_id) VALUES (?, ?, ?)', p)
    conn.commit()
    conn.close()


def _env():
    env = dict(os.environ)
    # 脚本输出中文：不钉 UTF-8 时 Windows 走 GBK，断言会因编码炸掉或恒真
    env['PYTHONIOENCODING'] = 'utf-8'
    return env


def _run(db, *args):
    return subprocess.run(
        [sys.executable, str(SCRIPT), '--db', str(db), *args],
        capture_output=True,
        text=True,
        encoding='utf-8',
        env=_env(),
    )


def _rows(db):
    conn = sqlite3.connect(str(db))
    try:
        return {
            r[0]: dict(zip(('asset_type', 'symbol_norm', *FROZEN), r[1:]))
            for r in conn.execute('SELECT id, asset_type, symbol_norm, ' + ', '.join(FROZEN) + ' FROM transactions')
        }
    finally:
        conn.close()


def test_rewrites_only_identity_columns(tmp_path):
    """核心保证：品种与身份键改对，其余列（含 import_hash / 金额 / 日期）一字不动。"""
    db = tmp_path / 't.db'
    _make_db(db, [_txn(1, '003834')], [('003834', 'fund', 1)])
    before = _rows(db)

    proc = _run(db, '--apply')
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert '候选 1 行待修' in proc.stdout
    assert '已修 1 行' in proc.stdout
    assert '复检：命中 0 行' in proc.stdout

    after = _rows(db)
    assert after[1]['asset_type'] == 'fund'
    assert after[1]['symbol_norm'] == 'OTC:003834'
    for col in FROZEN:
        assert after[1][col] == before[1][col], f'{col} 被改动'


def test_listed_prefix_symbol_untouched(tmp_path):
    """场内 LOF 的分红（symbol 带交易所前缀）身份本来就是对的，改它会真的把身份翻成 OTC。"""
    db = tmp_path / 't.db'
    _make_db(db, [_txn(2, 'SZ162411', symbol_norm='EXCHANGE:SZ162411')], [('SZ162411', 'fund', 1)])

    proc = _run(db, '--apply')
    assert '候选 0 行待修' in proc.stdout
    assert '不是裸 6 位码' in proc.stdout
    assert _rows(db)[2]['asset_type'] == 'stock'
    assert _rows(db)[2]['symbol_norm'] == 'EXCHANGE:SZ162411'


def test_non_fund_position_not_a_candidate(tmp_path):
    """持仓是 bond ⇒ 分红的 EXCHANGE 身份是对的（可转债利息走同一 type），不进候选。"""
    db = tmp_path / 't.db'
    _make_db(db, [_txn(3, '110067')], [('110067', 'bond', 1)])

    proc = _run(db, '--apply')
    assert '候选 0 行待修' in proc.stdout
    assert _rows(db)[3]['asset_type'] == 'stock'


def test_non_dividend_rows_not_touched(tmp_path):
    """买入 / 卖出行的品种本来就来自持仓（#1662 / #2773 已修），脚本不碰。"""
    db = tmp_path / 't.db'
    _make_db(db, [_txn(4, '003834', txn_type='buy')], [('003834', 'fund', 1)])

    proc = _run(db, '--apply')
    assert '候选 0 行待修' in proc.stdout
    assert _rows(db)[4]['asset_type'] == 'stock'


def test_money_fund_maps_to_money_fund(tmp_path):
    """货基的持仓品种是 ``money_fund``，修完仍是 ``money_fund``（不降级成 fund）。"""
    db = tmp_path / 't.db'
    _make_db(db, [_txn(5, '121011')], [('121011', 'money_fund', 1)])

    proc = _run(db, '--apply')
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert _rows(db)[5]['asset_type'] == 'money_fund'
    assert _rows(db)[5]['symbol_norm'] == 'OTC:121011'


def test_conflicting_position_types_are_skipped(tmp_path):
    """同一 symbol 在不同账本里品种不一致 ⇒ 跳过并报出，不替 owner 选一个。"""
    db = tmp_path / 't.db'
    _make_db(
        db,
        [_txn(6, '003834')],
        [('003834', 'fund', 1), ('003834', 'money_fund', 2)],
    )

    proc = _run(db, '--apply')
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert '候选 0 行待修' in proc.stdout
    assert '持仓品种不一致' in proc.stdout
    assert _rows(db)[6]['asset_type'] == 'stock'


def test_idempotent(tmp_path):
    db = tmp_path / 't.db'
    _make_db(db, [_txn(7, '014847')], [('014847', 'fund', 1)])

    assert _run(db, '--apply').returncode == 0
    proc = _run(db, '--apply')
    assert '候选 0 行待修' in proc.stdout
    assert '没有待修行（幂等' in proc.stdout


def test_dry_run_writes_nothing(tmp_path):
    db = tmp_path / 't.db'
    _make_db(db, [_txn(8, '009637')], [('009637', 'fund', 1)])
    before = _rows(db)

    proc = _run(db)
    assert proc.returncode == 0
    assert '候选 1 行待修' in proc.stdout
    assert '预览模式，未写库' in proc.stdout
    assert _rows(db) == before
    assert not list(tmp_path.glob('*.bak-*')), 'dry-run 不该产生备份文件'


def test_apply_makes_backup(tmp_path):
    """写库前必须留一份 DB 副本：修错了要能原样退回去。"""
    db = tmp_path / 't.db'
    _make_db(db, [_txn(9, '021180')], [('021180', 'fund', 1)])

    proc = _run(db, '--apply')
    assert proc.returncode == 0, proc.stdout + proc.stderr
    backups = list(tmp_path.glob('*.bak-*'))
    assert len(backups) == 1, f'应恰好一份备份，实际 {backups}'
