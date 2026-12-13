# -*- coding: utf-8 -*-
"""存量净值溯源回填脚本（``scripts/backfill_fund_nav_source.py``）的护栏测试。

每条用例对应一条「不能被脚本做掉」的保证：

1. 只写 ``extra``：``price`` / ``amount`` / ``quantity`` / ``import_hash`` 逐行不变（核心）；
2. 只回填「修复前值 ≠ 现值」且「现值命中官方净值」的行 —— 未被改过的行不标 ``implied``
   （那等于伪造一段不存在的覆盖历史）；
3. 现值对不上官方净值时只出清单、不写（说明被别的操作动过，需人工看）；
4. 幂等：``--apply`` 后重跑待回填 = 0 行；
5. ``extra`` 只合并不覆盖：既有键（如转换标记）保留；
6. 非目标行的 ``extra`` 一字不改；
7. dry-run 一行都不写；缺 ``--baseline`` 直接失败（不猜「原来是多少」）。
"""

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / 'scripts' / 'backfill_fund_nav_source.py'

COLUMNS = 'id, symbol, type, trade_date, confirm_date, quantity, price, amount, extra, import_hash'

SCHEMA = (
    'CREATE TABLE transactions ('
    '  id INTEGER PRIMARY KEY,'
    '  symbol TEXT, type TEXT, trade_date TEXT, confirm_date TEXT,'
    '  quantity INTEGER, price INTEGER, amount INTEGER, extra TEXT, import_hash TEXT'
    ');'
    'CREATE TABLE daily_worth (fund_code TEXT, date TEXT, unit_nav TEXT);'
)


def _txn(
    txn_id,
    price,
    *,
    symbol='118001',
    txn_type='sell',
    day='2026-04-16',
    nav_day='2026-04-14',
    extra=None,
    import_hash='h',
):
    """构造一行流水；``price`` 是定点（18700 = 1.8700）。"""
    return {
        'id': txn_id,
        'symbol': symbol,
        'type': txn_type,
        'trade_date': day,
        'confirm_date': day,
        # 份额 2436.27 x 净值 1.5550 = 3788.40 元 ⇒ 三值自洽（与 #3565 的 118001 实例同形）
        'quantity': 24362700,
        'price': price,
        'amount': 378840,
        'extra': extra,
        'import_hash': import_hash,
    }


def _navs(nav_day='2026-04-14', nav='1.5550', code='118001'):
    return [(code, nav_day, nav)]


def _make_db(path, txns, navs):
    conn = sqlite3.connect(str(path))
    conn.executescript(SCHEMA)
    for t in txns:
        conn.execute(
            f'INSERT INTO transactions ({COLUMNS}) VALUES (?,?,?,?,?,?,?,?,?,?)',
            (
                t['id'],
                t['symbol'],
                t['type'],
                t['trade_date'],
                t['confirm_date'],
                t['quantity'],
                t['price'],
                t['amount'],
                t['extra'],
                t['import_hash'],
            ),
        )
    conn.executemany('INSERT INTO daily_worth VALUES (?,?,?)', navs)
    conn.commit()
    conn.close()


def _env():
    env = dict(os.environ)
    # 脚本输出中文：不钉 UTF-8 时 Windows 走 GBK，断言会因编码炸掉或恒真
    env['PYTHONIOENCODING'] = 'utf-8'
    return env


def _run(db, baseline, *args):
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), '--db', str(db), '--baseline', str(baseline), *args],
        capture_output=True,
        text=True,
        encoding='utf-8',
        env=_env(),
    )
    return proc


def _rows(db):
    conn = sqlite3.connect(str(db))
    try:
        return {
            r[0]: {'price': r[1], 'amount': r[2], 'quantity': r[3], 'import_hash': r[4], 'extra': r[5]}
            for r in conn.execute('SELECT id, price, amount, quantity, import_hash, extra FROM transactions')
        }
    finally:
        conn.close()


def _pair(tmp_path, txns, *, baseline_txns=None, navs=None):
    """现行库 + 修复前快照。``baseline_txns`` 缺省视为「与现在一样」。"""
    db = tmp_path / 'now.db'
    base = tmp_path / 'before.db'
    _make_db(db, txns, navs if navs is not None else _navs())
    _make_db(base, baseline_txns if baseline_txns is not None else txns, navs if navs is not None else _navs())
    return db, base


def test_backfill_writes_only_extra(tmp_path):
    """核心保证：回填只动 extra，数值列与 import_hash 一个都不动。"""
    now = [_txn(1, 15550)]
    before = [_txn(1, 15600)]
    db, base = _pair(tmp_path, now, baseline_txns=before)
    snapshot = _rows(db)

    proc = _run(db, base, '--apply')
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert '待回填 1 行' in proc.stdout
    assert '回填完成：1 行' in proc.stdout

    after = _rows(db)
    for col in ('price', 'amount', 'quantity', 'import_hash'):
        assert after[1][col] == snapshot[1][col], f'{col} 被改动'
    data = json.loads(after[1]['extra'])
    assert data['nav_basis'] == 'implied'
    assert data['nav_source'] == '1.56', '被覆盖前的源列净值应按 2 位落库'


def test_idempotent(tmp_path):
    """重跑必须 0 行：否则每跑一次都在改库。"""
    db, base = _pair(tmp_path, [_txn(1, 15550)], baseline_txns=[_txn(1, 15600)])
    assert _run(db, base, '--apply').returncode == 0

    proc = _run(db, base, '--apply')
    assert proc.returncode == 0
    assert '待回填 0 行' in proc.stdout
    assert '已回填 1 行' in proc.stdout
    assert '无需回填' in proc.stdout


def test_untouched_row_not_marked(tmp_path):
    """修复前后价格相同 ⇒ 没被覆盖过，不能标 implied。"""
    db, base = _pair(tmp_path, [_txn(1, 15550)], baseline_txns=[_txn(1, 15550)])
    proc = _run(db, base, '--apply')
    assert '待回填 0 行' in proc.stdout
    assert '无需回填' in proc.stdout
    assert _rows(db)[1]['extra'] is None


def test_value_not_matching_official_nav_goes_manual(tmp_path):
    """现值对不上官方净值 ⇒ 列为待人工，不写（可能被别的操作改过）。"""
    db, base = _pair(tmp_path, [_txn(1, 16000)], baseline_txns=[_txn(1, 15600)], navs=_navs(nav='1.5550'))
    proc = _run(db, base, '--apply')
    assert '待回填 0 行' in proc.stdout
    assert '待人工 1 行' in proc.stdout
    assert _rows(db)[1]['extra'] is None


def test_existing_nav_basis_skipped(tmp_path):
    """已回填过（extra 带 nav_basis）⇒ 跳过，不重复写也不覆盖 nav_source。"""
    prior = json.dumps({'nav_basis': 'implied', 'nav_source': '9.99'}, ensure_ascii=False)
    db, base = _pair(tmp_path, [_txn(1, 15550, extra=prior)], baseline_txns=[_txn(1, 15600)])
    proc = _run(db, base, '--apply')
    assert '已回填 1 行' in proc.stdout
    assert _rows(db)[1]['extra'] == prior


def test_merge_keeps_existing_keys(tmp_path):
    """extra 里已有别的键（如提示/来源）⇒ 合并保留，不能整段吞掉。"""
    prior = json.dumps({'note': '手工修正过'}, ensure_ascii=False)
    db, base = _pair(tmp_path, [_txn(1, 15550, extra=prior)], baseline_txns=[_txn(1, 15600)])
    assert _run(db, base, '--apply').returncode == 0
    data = json.loads(_rows(db)[1]['extra'])
    assert data['note'] == '手工修正过'
    assert data['nav_basis'] == 'implied'
    assert data['nav_source'] == '1.56'


def test_other_rows_extra_untouched(tmp_path):
    """非目标行（价格与快照一致）的 extra 必须原样保留。"""
    other_extra = json.dumps({'conversion': True}, ensure_ascii=False)
    now = [_txn(1, 15550), _txn(2, 1234, symbol='000001', extra=other_extra)]
    before = [_txn(1, 15600), _txn(2, 1234, symbol='000001', extra=other_extra)]
    db, base = _pair(tmp_path, now, baseline_txns=before)

    assert _run(db, base, '--apply').returncode == 0
    assert _rows(db)[2]['extra'] == other_extra


def test_dry_run_writes_nothing(tmp_path):
    db, base = _pair(tmp_path, [_txn(1, 15550)], baseline_txns=[_txn(1, 15600)])
    proc = _run(db, base)
    assert proc.returncode == 0
    assert '待回填 1 行' in proc.stdout
    assert 'dry-run' in proc.stdout
    assert _rows(db)[1]['extra'] is None


def test_missing_baseline_fails(tmp_path):
    """没有修复前快照就无从证明「被覆盖前的净值」⇒ 不许静默按现值猜。"""
    db, _ = _pair(tmp_path, [_txn(1, 15550)])
    proc = _run(db, tmp_path / 'nope.db', '--apply')
    assert proc.returncode == 2
    assert '找不到修复前快照' in proc.stdout
    assert _rows(db)[1]['extra'] is None


def test_requires_baseline_argument(tmp_path):
    """--baseline 必填（argparse 层拦住），不接受「猜一个备份路径」。"""
    db, _ = _pair(tmp_path, [_txn(1, 15550)])
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), '--db', str(db)],
        capture_output=True,
        text=True,
        encoding='utf-8',
        env=_env(),
    )
    assert proc.returncode != 0
    assert '--baseline' in proc.stderr
