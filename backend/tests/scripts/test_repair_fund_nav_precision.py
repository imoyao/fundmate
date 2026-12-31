# -*- coding: utf-8 -*-
"""基金净值两位小数修复脚本的护栏测试。

每条用例对应一个「不能被脚本做掉」的保证：

1. A 类行只改 price，金额/份额/import_hash 原样 —— 判重不被破坏（本条是核心）；
2. dry-run 一行都不写；
3. 反推净值与官方不符时只出清单、不改数（改错一边 = 制造新的假账）；
4. 存值不是官方净值的 2 位舍入时（别的数据问题）不碰；
5. 转换/转托管腿不碰（净值由成交价平移，不是对账单截断）；
6. 带交易所前缀的代码也能命中净值；--fund 过滤生效；
7. 幂等：--apply 后重跑 affected = 0。
"""

import hashlib
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / 'scripts' / 'repair_fund_nav_precision.py'
DAY = '2026-04-16'
NAV_DAY = '2026-04-14'

COLUMNS = (
    'id, ledger_id, symbol, type, trade_date, confirm_date, quantity, price, amount, asset_type, extra, import_hash'
)

SCHEMA = (
    'CREATE TABLE transactions ('
    '  id INTEGER PRIMARY KEY, ledger_id INTEGER, symbol TEXT, type TEXT,'
    '  trade_date TEXT, confirm_date TEXT, quantity INTEGER, price INTEGER,'
    '  amount INTEGER, asset_type TEXT, extra TEXT, import_hash TEXT'
    ');'
    'CREATE TABLE daily_worth (fund_code TEXT, date TEXT, unit_nav TEXT);'
    'CREATE TABLE funds (fund_code TEXT);'
)


def _hash(source, confirm_date, symbol, business_type, shares, nav):
    """与 ``services/common/import_records.compute_record_hash`` 同口径（无流水号分支）。"""
    raw = f'{source}|{confirm_date}|{symbol}|{business_type}|{shares:.4f}|{nav:.4f}'
    return hashlib.md5(raw.encode()).hexdigest()


def _make_db(tmp_path, txns=(), navs=(), funds=('118001',)):
    db = tmp_path / 't.db'
    conn = sqlite3.connect(db)
    conn.executescript(SCHEMA)
    for t in txns:
        conn.execute(f'INSERT INTO transactions ({COLUMNS}) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)', t)
    conn.executemany('INSERT INTO daily_worth VALUES (?,?,?)', navs)
    conn.executemany('INSERT INTO funds VALUES (?)', [(c,) for c in funds])
    conn.commit()
    conn.close()
    return db


def _txn(
    txn_id=242,
    symbol='118001',
    txn_type='sell',
    quantity=24360000,
    price=15600,
    amount=378840,
    nav_raw='1.5600',
    shares_raw='2436.0000',
    extra=None,
):
    """一条 2 位净值截断的卖出流水（默认值取 118001 实盘那一行）。

    ``nav_raw`` / ``shares_raw`` 只用于算 import_hash —— 模拟「源行原值」。
    """
    return (
        txn_id,
        13,
        symbol,
        txn_type,
        DAY,
        DAY,
        quantity,
        price,
        amount,
        'fund',
        extra,
        _hash('tiantian', DAY, symbol, txn_type, float(shares_raw), float(nav_raw)),
    )


def _run(db, *args):
    env = dict(os.environ, PYTHONIOENCODING='utf-8')
    return subprocess.run(
        [sys.executable, str(SCRIPT), '--db', str(db), *args],
        capture_output=True,
        text=True,
        encoding='utf-8',
        errors='replace',
        env=env,
    )


def _assert_zero_fixes(result):
    """「一行都不改」的两种合法输出：汇总里可修复 0，或压根没有候选行。"""
    assert result.returncode == 0, result.stderr
    assert '可修复 0 行' in result.stdout or '没有符合条件的基金流水' in result.stdout


def _row(db, txn_id=242):
    conn = sqlite3.connect(db)
    row = conn.execute(f'SELECT {COLUMNS} FROM transactions WHERE id=?', (txn_id,)).fetchone()
    conn.close()
    return row


def test_fix_only_price_and_keep_dedupe(tmp_path):
    """A 类：只改 price；金额、份额、import_hash 全部不动（判重不失效）。"""
    txns = [_txn()]
    db = _make_db(tmp_path, txns, [('118001', DAY, '1.589'), ('118001', NAV_DAY, '1.555')])

    before = _row(db)
    result = _run(db, '--apply')
    assert result.returncode == 0, result.stderr
    after = _row(db)

    assert after[7] == 15550, '净值应改为官方 1.5550（价格单位 15550）'
    assert after[6] == before[6], '份额不得改动'
    assert after[8] == before[8], '金额不得改动'
    assert after[11] == before[11], 'import_hash 不得改动'
    # 判重不变量：源行原值算出的指纹仍等于库里存的那一个
    assert _hash('tiantian', DAY, '118001', 'sell', 2436.0, 1.56) == after[11], '修复后重导应仍命中原指纹'
    # 备份落盘
    assert any(p.name.startswith(db.name + '.bak.') for p in db.parent.iterdir())


def test_dry_run_does_not_write(tmp_path):
    db = _make_db(tmp_path, [_txn()], [('118001', NAV_DAY, '1.555')])
    before = _row(db)
    result = _run(db)
    assert result.returncode == 0, result.stderr
    assert '可修复 1 行' in result.stdout
    assert _row(db) == before


def test_apply_is_idempotent(tmp_path):
    db = _make_db(tmp_path, [_txn()], [('118001', NAV_DAY, '1.555')])
    assert _run(db, '--apply').returncode == 0
    again = _run(db)
    assert '可修复 0 行' in again.stdout


def test_manual_row_never_rewritten(tmp_path):
    """反推净值与官方相差 3.6% → 只列清单，不改数。

    构造条件必须同时满足「签名成立」（存值 1.50 == round(1.5005, 2)）
    与「反推值与官方不符」，否则会落到别的分支。
    """
    db = _make_db(tmp_path, [_txn(price=15000)], [('118001', NAV_DAY, '1.5005')])
    before = _row(db)
    result = _run(db, '--apply')
    assert result.returncode == 0, result.stderr
    assert '待人工 1 行' in result.stdout
    assert _row(db) == before, '待人工的行必须原样保留'


def test_not_two_decimal_signature_is_ignored(tmp_path):
    """存值 1.48 不是官方 1.4213 的 2 位舍入（1.42）→ 属别的数据问题，不碰。"""
    db = _make_db(tmp_path, [_txn(price=14800)], [('118001', NAV_DAY, '1.4213')])
    before = _row(db)
    result = _run(db, '--apply')
    assert result.returncode == 0, result.stderr
    assert '可修复 0 行' in result.stdout
    assert _row(db) == before


def test_conversion_leg_is_skipped(tmp_path):
    """转换腿净值由成交价平移而来，不属对账单截断，一律不碰。"""
    leg = _txn(extra='{"conversion": {"role": "out"}}')
    db = _make_db(tmp_path, [leg], [('118001', NAV_DAY, '1.555')])
    before = _row(db)
    result = _run(db, '--apply')
    _assert_zero_fixes(result)
    assert _row(db) == before


def test_prefixed_symbol_and_fund_filter(tmp_path):
    """场内前缀剥掉后能命中净值；--fund 过滤生效。"""
    db = _make_db(
        tmp_path,
        [_txn(txn_id=1, symbol='SZ016462'), _txn(txn_id=2, symbol='118001')],
        [('016462', NAV_DAY, '1.555'), ('118001', NAV_DAY, '1.555')],
        funds=('016462', '118001'),
    )
    result = _run(db, '--apply', '--fund', '016462')
    assert result.returncode == 0, result.stderr
    assert _row(db, 1)[7] == 15550
    assert _row(db, 2)[7] == 15600, '--fund 过滤外的行不得改动'


def test_quantity_is_required(tmp_path):
    """份额为 0 的行（分红/送股）无法反推净值，直接跳过。"""
    db = _make_db(tmp_path, [_txn(quantity=0, amount=100)], [('118001', NAV_DAY, '1.555')])
    before = _row(db)
    result = _run(db, '--apply')
    _assert_zero_fixes(result)
    assert _row(db) == before
