# -*- coding: utf-8 -*-
"""存量 `acc_nav` 修复脚本（``scripts/backfill_acc_nav.py``）的护栏测试。

每条用例对应一条「不能被脚本做掉」的保证：

1. dry-run 一行都不写（默认安全）；
2. ``--apply`` **只改 `acc_nav`**，`unit_nav` 逐行不变，且写成权威序列里的值；
3. 幂等：`--apply` 后重跑待修 = 0 行；
4. 第一道的误报（源里 acc 与本地一致）不写——那是「本地本来就对」；
5. 单位净值与源不一致 ⇒ `unit_conflict`，不写（不是 acc 被顶替这么简单）；
6. 源里缺该日 / 缺累计净值 ⇒ 不写；
7. 默认只修**触达池**（positions ∪ watchlist），池外代码要 `--all` 才动；
8. 两位小数截断噪声（1.05 / 1.049）不算「首次分红」，其后的合法相等行不被误判；
9. ``--apply`` 会先整库备份（返回码 0 且打印备份路径）。
"""

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / 'scripts' / 'backfill_acc_nav.py'

SCHEMA = """
CREATE TABLE daily_worth (
  fund_code TEXT NOT NULL,
  date TEXT NOT NULL,
  unit_nav REAL,
  acc_nav REAL
);
CREATE TABLE positions (id INTEGER PRIMARY KEY, symbol TEXT);
CREATE TABLE watchlist (id INTEGER PRIMARY KEY, symbol TEXT);
"""


def _env():
    env = dict(os.environ)
    # 脚本输出中文：不钉 UTF-8 时 Windows 走 GBK，断言会因编码炸掉或恒真
    env['PYTHONIOENCODING'] = 'utf-8'
    return env


def _make_db(tmp_path, navs, touched=(), wal_notch=True):
    """建一个最小库：`navs` = [(code, day, unit, acc)]，`touched` = 触达池代码。"""
    db = tmp_path / 'invest.db'
    conn = sqlite3.connect(str(db))
    conn.executescript(SCHEMA)
    conn.executemany('INSERT INTO daily_worth VALUES (?,?,?,?)', navs)
    for code in touched:
        conn.execute('INSERT INTO positions (symbol) VALUES (?)', (code,))
    conn.commit()
    conn.close()
    return db


def _authority(tmp_path, data):
    path = tmp_path / 'authority.json'
    path.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    return path


def _run(db, authority, *args):
    return subprocess.run(
        [sys.executable, str(SCRIPT), '--db', str(db), '--authority-json', str(authority), *args],
        capture_output=True,
        text=True,
        encoding='utf-8',
        env=_env(),
        cwd=str(SCRIPT.parents[1]),
    )


def _rows(db):
    conn = sqlite3.connect(str(db))
    try:
        return {
            (r[0], r[1]): (r[2], r[3])
            for r in conn.execute('SELECT fund_code, date, unit_nav, acc_nav FROM daily_worth')
        }
    finally:
        conn.close()


#: 一只「分过红」的基金：2026-01-02 起 acc 比 unit 高 0.05（此后相等行必然错）
DIVIDEND_NAVS = [
    ('006717', '2026-01-01', 1.00, 1.00),
    ('006717', '2026-01-02', 1.05, 1.10),  # 首次真实分红（差 0.05）
    ('006717', '2026-01-03', 1.06, 1.11),  # 正常行：本来就不相等
    ('006717', '2026-01-04', 1.07, 1.07),  # 待修：被旧口径写成等于 unit
]

AUTHORITY = {
    '006717': [
        {'date': '2026-01-01', 'unit_nav': 1.00, 'acc_nav': 1.00},
        {'date': '2026-01-02', 'unit_nav': 1.05, 'acc_nav': 1.10},
        {'date': '2026-01-03', 'unit_nav': 1.06, 'acc_nav': 1.11},
        {'date': '2026-01-04', 'unit_nav': 1.07, 'acc_nav': 1.12},
    ]
}


def test_dry_run_writes_nothing(tmp_path):
    db = _make_db(tmp_path, DIVIDEND_NAVS, touched=('006717',))
    before = _rows(db)

    proc = _run(db, _authority(tmp_path, AUTHORITY))

    assert proc.returncode == 0, proc.stderr
    assert '待修 1 行' in proc.stdout
    assert _rows(db) == before, 'dry-run 不得写库'


def test_apply_only_touches_acc(tmp_path):
    db = _make_db(tmp_path, DIVIDEND_NAVS, touched=('006717',))
    before = _rows(db)

    proc = _run(db, _authority(tmp_path, AUTHORITY), '--apply')

    assert proc.returncode == 0, proc.stderr
    after = _rows(db)
    assert after[('006717', '2026-01-04')] == (1.07, 1.12), 'acc 应改回权威值，unit 不动'
    for key, (unit, _acc) in before.items():
        assert after[key][0] == unit, f'{key} 的 unit_nav 被改了'
    assert len(after) == len(before), '不得增删行'


def test_apply_is_idempotent(tmp_path):
    db = _make_db(tmp_path, DIVIDEND_NAVS, touched=('006717',))
    auth = _authority(tmp_path, AUTHORITY)
    assert _run(db, auth, '--apply').returncode == 0

    again = _run(db, auth, '--apply')
    assert '待修 0 行' in again.stdout
    assert _rows(db)[('006717', '2026-01-04')] == (1.07, 1.12)


def test_source_says_local_is_right_so_nothing_written(tmp_path):
    """第一道误报：源里 acc 与本地一致 ⇒ unchanged，不写。"""
    db = _make_db(tmp_path, DIVIDEND_NAVS, touched=('006717',))
    auth = _authority(
        tmp_path,
        {
            '006717': [
                {'date': '2026-01-02', 'unit_nav': 1.05, 'acc_nav': 1.10},
                {'date': '2026-01-04', 'unit_nav': 1.07, 'acc_nav': 1.07},  # 与本地相同
            ]
        },
    )
    before = _rows(db)

    proc = _run(db, auth, '--apply')

    assert proc.returncode == 0, proc.stderr
    assert '待修 0 行' in proc.stdout
    assert _rows(db) == before


def test_unit_conflict_is_reported_not_written(tmp_path):
    db = _make_db(tmp_path, DIVIDEND_NAVS, touched=('006717',))
    auth = _authority(
        tmp_path,
        {
            '006717': [
                {'date': '2026-01-02', 'unit_nav': 1.05, 'acc_nav': 1.10},
                {'date': '2026-01-04', 'unit_nav': 1.99, 'acc_nav': 1.99},  # 单位净值都对不上
            ]
        },
    )
    before = _rows(db)

    proc = _run(db, auth, '--apply')

    assert '单位净值冲突 1' in proc.stdout
    assert _rows(db) == before, '单位净值冲突的行不得被写'


def test_missing_source_day_is_not_written(tmp_path):
    db = _make_db(tmp_path, DIVIDEND_NAVS, touched=('006717',))
    auth = _authority(
        tmp_path,
        {'006717': [{'date': '2026-01-02', 'unit_nav': 1.05, 'acc_nav': 1.10}]},
    )
    before = _rows(db)

    proc = _run(db, auth, '--apply')

    assert '源缺该日 1' in proc.stdout
    assert _rows(db) == before


def test_scope_defaults_to_touched_codes(tmp_path):
    """池外代码默认不修；`--all` 才修。"""
    # 造一只「分过红」但没进触达池的基金
    navs = [('999999', '2026-01-01', 1.0, 1.05), ('999999', '2026-01-02', 1.1, 1.1)]
    db = _make_db(tmp_path, navs, touched=())
    auth = _authority(
        tmp_path,
        {
            '999999': [
                {'date': '2026-01-01', 'unit_nav': 1.0, 'acc_nav': 1.05},
                {'date': '2026-01-02', 'unit_nav': 1.1, 'acc_nav': 1.15},
            ]
        },
    )

    default_run = _run(db, auth, '--apply')
    assert '待修 0 行' in default_run.stdout
    assert _rows(db)[('999999', '2026-01-02')] == (1.1, 1.1)

    forced = _run(db, auth, '--all', '--apply')
    assert '待修 1 行' in forced.stdout
    assert _rows(db)[('999999', '2026-01-02')] == (1.1, 1.15)


def test_truncation_noise_is_not_a_dividend_boundary(tmp_path):
    """1.05 / 1.049 这种两位小数截断（差 0.001）不算首次分红，其后的相等行不判可疑。"""
    navs = [
        ('165517', '2012-07-11', 1.050, 1.050),
        ('165517', '2012-07-12', 1.050, 1.049),  # 截断噪声（差 0.001 < 0.005）
        ('165517', '2012-07-13', 1.051, 1.051),  # 合法相等：不能被判可疑
        ('165517', '2026-12-18', 1.0057, 1.4057),
    ]
    db = _make_db(tmp_path, navs, touched=('165517',))
    auth = _authority(tmp_path, {'165517': [{'date': '2012-07-13', 'unit_nav': 1.051, 'acc_nav': 1.051}]})

    proc = _run(db, auth, '--apply')

    assert '待修 0 行' in proc.stdout, proc.stdout


def test_zero_acc_row_is_not_a_dividend_boundary(tmp_path):
    """`acc = 0` 的脏行（002863 形态）不得把之后的 2000 行全判可疑。"""
    navs = [
        ('002863', '2016-12-22', 1.000, 1.000),
        ('002863', '2016-12-23', 0.998, 0.000),  # 脏行：acc = 0
        ('002863', '2016-12-26', 1.000, 1.000),  # 合法相等
        ('002863', '2026-12-18', 3.4639, 4.1133),
    ]
    db = _make_db(tmp_path, navs, touched=('002863',))
    auth = _authority(tmp_path, {'002863': [{'date': '2016-12-26', 'unit_nav': 1.0, 'acc_nav': 1.0}]})

    proc = _run(db, auth, '--apply')

    assert '待修 0 行' in proc.stdout, proc.stdout


def test_apply_creates_backup(tmp_path):
    db = _make_db(tmp_path, DIVIDEND_NAVS, touched=('006717',))
    proc = _run(db, _authority(tmp_path, AUTHORITY), '--apply')

    assert proc.returncode == 0, proc.stderr
    assert '已备份' in proc.stdout
    backups = list(tmp_path.glob('invest.db.bak.acc_nav.*'))
    assert backups, 'apply 必须先整库备份'

    conn = sqlite3.connect(str(backups[0]))
    try:
        old = conn.execute("select acc_nav from daily_worth where fund_code='006717' and date='2026-01-04'").fetchone()[
            0
        ]
    finally:
        conn.close()
    assert old == 1.07, '备份里应保留修复前的值'
