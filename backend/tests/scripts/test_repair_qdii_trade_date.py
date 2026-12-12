# -*- coding: utf-8 -*-
"""QDII 存量 trade_date 修复脚本的护栏测试（#3593）。

每条用例对应一个「不能被脚本做掉」的保证：

1. 清单覆盖 issue 列出的 4 条候选，只有 118001 那笔有铁证，判「改」；
2. 160723 / 025162 必须判「不改」，且护栏（LOF / 转托管）是承重的：
   把 025162 名称里的 LOF 特征去掉、证据链保留 ⇒ 立刻变成「改」；
3. dry-run 一行都不写；--apply 只写 trade_date，金额/份额/价格/确认日/import_hash 不动；
4. 归属日走 confirm_date 优先，改前后不变；
5. 幂等：--apply 后重跑 affected = 0，且不重复备份；
6. 数值证据护栏：存值与反推日净值不符 / 确认日净值相同 时不改。
"""

import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / 'scripts' / 'repair_qdii_trade_date.py'

COLUMNS = (
    'id, symbol, position_name, type, trade_date, confirm_date, quantity, price, amount, fee, '
    'extra, import_hash, asset_type'
)

SCHEMA = (
    'CREATE TABLE transactions ('
    '  id INTEGER PRIMARY KEY, symbol TEXT, position_name TEXT, type TEXT,'
    '  trade_date TEXT, confirm_date TEXT, quantity INTEGER, price INTEGER,'
    '  amount INTEGER, fee INTEGER, extra TEXT, import_hash TEXT, asset_type TEXT'
    ');'
    'CREATE TABLE daily_worth (fund_code TEXT, date TEXT, unit_nav TEXT);'
    'CREATE TABLE funds (fund_code TEXT, name TEXT);'
)


def _load_module():
    spec = importlib.util.spec_from_file_location('repair_qdii_trade_date', SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod  # dataclass + postponed annotations 需要模块已注册
    spec.loader.exec_module(mod)
    return mod


def _make_db(tmp_path, txns=(), navs=(), funds=()):
    db = Path(tmp_path) / 't.db'
    conn = sqlite3.connect(db)
    conn.executescript(SCHEMA)
    conn.executemany(f'INSERT INTO transactions ({COLUMNS}) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)', txns)
    conn.executemany('INSERT INTO daily_worth VALUES (?,?,?)', navs)
    conn.executemany('INSERT INTO funds VALUES (?,?)', funds)
    conn.commit()
    conn.close()
    return db


def _txn(
    txn_id,
    symbol,
    name,
    txn_type='sell',
    trade='2026-04-16',
    confirm='2026-04-16',
    quantity=24360000,
    price=15550,
    amount=378840,
    fee=0,
    extra=None,
    ih=None,
):
    return (
        txn_id,
        symbol,
        name,
        txn_type,
        trade,
        confirm,
        quantity,
        price,
        amount,
        fee,
        extra,
        ih or f'源行指纹#{txn_id}',
        'fund',
    )


def _the_four():
    """issue #3593 列出的 4 条候选，数字取自真库只读快照。"""
    return [
        _txn(242, '118001', '易方达亚洲精选股票', ih='6f44d051133dffb22a8d4d69b1f31346'),
        _txn(
            294,
            '025162',
            '国泰大宗商品(QDII-LOF)D',
            txn_type='buy',
            trade='2025-11-06',
            confirm='2025-11-06',
            quantity=32890000,
            price=6070,
            amount=199996,
            fee=300,
        ),
        _txn(
            5179,
            '160723',
            '嘉实原油(QDII-LOF)',
            trade='2026-02-02',
            confirm='2026-02-02',
            quantity=680000,
            price=14350,
            amount=9758,
            extra='{"transfer": {"role": "out", "direction": "OTC->EXCHANGE"}}',
            ih='0d2565f6-80d7-4a30-8710-2ec2abaa7094#transfer-out',
        ),
        _txn(
            5182,
            '160723',
            '嘉实原油(QDII-LOF)',
            trade='2026-02-03',
            confirm='2026-02-03',
            quantity=680000,
            price=14350,
            amount=9758,
            extra='{"transfer": {"role": "out", "direction": "OTC->EXCHANGE"}}',
            ih='907adf18-0662-4eec-b175-92f4f981cd85#transfer-out',
        ),
    ]


def _navs():
    return [
        ('118001', '2026-04-08', '1.532'),
        ('118001', '2026-04-14', '1.555'),
        ('118001', '2026-04-16', '1.589'),
        ('025162', '2025-11-04', '0.607'),
        ('025162', '2025-11-06', '0.614'),
        ('160723', '2026-01-30', '1.4349'),
        ('160723', '2026-02-02', '1.382'),
        ('160723', '2026-02-03', '1.3971'),
    ]


def _funds():
    return [
        ('118001', '易方达亚洲精选股票'),
        ('025162', '国泰大宗商品(QDII-LOF)D'),
        ('160723', '嘉实原油(QDII-LOF)'),
    ]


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


def _row(db, txn_id=242):
    conn = sqlite3.connect(db)
    try:
        return conn.execute(f'SELECT {COLUMNS} FROM transactions WHERE id=?', (txn_id,)).fetchone()
    finally:
        conn.close()


def _proposals(db):
    """直接调脚本的纯函数，便于断言每条候选的判定。"""
    mod = _load_module()
    conn = sqlite3.connect(f'file:{db}?mode=ro', uri=True)
    try:
        rows = mod._load_candidates(conn)
        lo = min(mod._parse_day(r['confirm_date']) for r in rows) - timedelta(days=mod.WINDOW_DAYS)
        hi = max(mod._parse_day(r['confirm_date']) for r in rows)
        navs = mod._load_navs(conn, [r['symbol'] for r in rows], lo, hi)
        return [mod._decide(r, navs) for r in rows]
    finally:
        conn.close()


def test_checklist_only_242_changes(tmp_path):
    db = _make_db(tmp_path, _the_four(), _navs(), _funds())
    props = {p.txn_id: p for p in _proposals(db)}
    assert props[242].kind == 'change'
    assert props[242].nav_date.isoformat() == '2026-04-14'
    assert props[294].kind == 'keep' and 'LOF' in props[294].reason
    assert props[5179].kind == 'keep' and '转托管' in props[5179].reason
    assert props[5182].kind == 'keep' and '转托管' in props[5182].reason


def test_lof_guard_is_load_bearing(tmp_path):
    """变异：把 025162 名称里的 LOF 去掉、保留 QDII 特征与全部数值证据 ⇒ 变「改」。

    证明 LOF 护栏是承重的：若护栏只是注释/摆设，本用例不会转红。
    """
    row = _txn(
        294,
        '025162',
        '国泰大宗商品配置(QDII)',
        txn_type='buy',
        trade='2025-11-06',
        confirm='2025-11-06',
        quantity=32890000,
        price=6070,
        amount=199996,
        fee=300,
    )
    funds = [('025162', '国泰大宗商品配置(QDII)')]  # funds 官方名优先，必须一起去掉 LOF
    db = _make_db(tmp_path, [row], _navs(), funds)
    props = {p.txn_id: p for p in _proposals(db)}
    assert props[294].kind == 'change', '去掉 LOF 特征后应命中数值证据（反向验证）'
    assert props[294].nav_date.isoformat() == '2025-11-04'


def test_transfer_guard_is_load_bearing(tmp_path):
    """转托管腿即使数值证据成立也绝不改（价格继承自转出持仓）。"""
    row = _txn(
        5179,
        '160723',
        '嘉实原油 QDII',
        quantity=680000,
        price=14349,
        amount=9758,
        trade='2026-02-02',
        confirm='2026-02-02',
        extra='{"transfer": {"role": "out"}}',
        ih='abc#transfer-out',
    )
    funds = [('160723', '嘉实原油 QDII')]  # 去掉 LOF，确保拦住的是转托管护栏
    db = _make_db(tmp_path, [row], _navs(), funds)
    props = {p.txn_id: p for p in _proposals(db)}
    assert props[5179].kind == 'keep'
    assert '转托管' in props[5179].reason


def test_dry_run_writes_nothing(tmp_path):
    db = _make_db(tmp_path, _the_four(), _navs(), _funds())
    before = _row(db)
    result = _run(db)
    assert result.returncode == 0, result.stderr
    assert '可改 1 行' in result.stdout
    assert _row(db) == before


def test_apply_only_changes_trade_date(tmp_path):
    db = _make_db(tmp_path, _the_four(), _navs(), _funds())
    before = _row(db)
    result = _run(db, '--apply')
    assert result.returncode == 0, result.stderr
    after = _row(db)
    # COLUMNS: id symbol position_name type trade_date confirm_date quantity price amount fee extra ih asset
    assert after[4] == '2026-04-14', 'trade_date 应改为反推净值日'
    for idx, label in (
        (0, 'id'),
        (1, 'symbol'),
        (2, 'position_name'),
        (3, 'type'),
        (5, 'confirm_date'),
        (6, 'quantity'),
        (7, 'price'),
        (8, 'amount'),
        (9, 'fee'),
        (10, 'extra'),
        (11, 'import_hash'),
        (12, 'asset_type'),
    ):
        assert after[idx] == before[idx], f'{label} 不得改动'
    assert any(p.name.startswith(db.name + '.bak.') for p in tmp_path.iterdir()), '必须有备份'
    # 归属日走 confirm_date 优先：前后都是 2026-04-16
    assert before[5] == after[5] == '2026-04-16'
    # 其余三条一行未动
    for txn_id, expected in ((294, '2025-11-06'), (5179, '2026-02-02'), (5182, '2026-02-03')):
        conn = sqlite3.connect(db)
        try:
            got = conn.execute('SELECT trade_date FROM transactions WHERE id=?', (txn_id,)).fetchone()[0]
        finally:
            conn.close()
        assert got == expected


def test_apply_is_idempotent(tmp_path):
    db = _make_db(tmp_path, _the_four(), _navs(), _funds())
    first = _run(db, '--apply')
    assert first.returncode == 0, first.stderr
    backups = [p for p in tmp_path.iterdir() if p.name.startswith(db.name + '.bak.')]
    again = _run(db, '--apply')
    assert again.returncode == 0, again.stderr
    assert '没有可改的行' in again.stdout
    assert [p for p in tmp_path.iterdir() if p.name.startswith(db.name + '.bak.')] == backups, '幂等重跑不该再备份'


def test_json_output_is_machine_readable(tmp_path):
    db = _make_db(tmp_path, _the_four(), _navs(), _funds())
    result = _run(db, '--json')
    assert result.returncode == 0, result.stderr
    data = json.loads(result.stdout)
    assert len(data) == 4
    by_id = {item['txn_id']: item for item in data}
    assert by_id[242]['kind'] == 'change'
    assert by_id[242]['nav_date'] == '2026-04-14'
    assert by_id[294]['kind'] == 'keep'
    assert by_id[294]['nav_date'] is None, 'LOF 行不该参与净值反推'


def test_confirm_day_same_nav_is_not_changed(tmp_path):
    """确认日净值 == 反推净值：分不清当日成交还是 T+2，不动。"""
    row = _txn(242, '118001', '易方达亚洲精选股票')
    navs = [('118001', '2026-04-14', '1.555'), ('118001', '2026-04-16', '1.555')]
    db = _make_db(tmp_path, [row], navs, _funds())
    props = {p.txn_id: p for p in _proposals(db)}
    assert props[242].kind == 'keep'
    assert '无法区分' in props[242].reason


def test_stored_nav_mismatch_is_not_changed(tmp_path):
    """存值与反推日净值不符（不是 #3565 的 4 位口径）⇒ 不作为铁证。"""
    row = _txn(242, '118001', '易方达亚洲精选股票', price=15400)
    navs = [('118001', '2026-04-14', '1.555'), ('118001', '2026-04-16', '1.589')]
    db = _make_db(tmp_path, [row], navs, _funds())
    props = {p.txn_id: p for p in _proposals(db)}
    assert props[242].kind == 'keep'
    assert '存值' in props[242].reason
