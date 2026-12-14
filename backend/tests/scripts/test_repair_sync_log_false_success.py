# -*- coding: utf-8 -*-
"""``sync_logs`` 假绿修复脚本（``scripts/repair_sync_log_false_success.py``）的护栏测试。

每条用例对应一条「不能被脚本做掉」的保证：

1. 只改 ``status`` 一列：``stats`` / ``error_detail`` / 时间戳逐行不变（审计原文不可篡改）；
2. ``skipped > 0`` 的轮次**不改** —— 那是「部分失败 + 有正常处理」，按设计就该绿（fund_style 实测形态）；
3. 无 ``errors`` / 有落库（``success > 0``）的轮次不改；
4. 幂等：``--apply`` 后重跑命中 0 行；
5. dry-run 一行都不写；``stats`` 坏格式不炸（跳过）。
"""

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / 'scripts' / 'repair_sync_log_false_success.py'

SCHEMA = (
    'CREATE TABLE sync_logs ('
    '  id INTEGER PRIMARY KEY, job_name TEXT, status TEXT, full_sync INTEGER,'
    '  stats TEXT, error_detail TEXT, started_at TEXT, finished_at TEXT'
    ');'
)


def _row(log_id, status, stats, *, job_name='advisor_portfolio_nav', started_at='2026-12-09 22:37:26'):
    return {
        'id': log_id,
        'job_name': job_name,
        'status': status,
        'full_sync': 1,
        'stats': stats,
        'error_detail': "['ZH012926 取数失败：且慢 返回结构异常，已记录']",
        'started_at': started_at,
        'finished_at': '2026-12-09 22:38:00',
    }


def _make_db(path, rows):
    conn = sqlite3.connect(str(path))
    conn.executescript(SCHEMA)
    for r in rows:
        conn.execute(
            'INSERT INTO sync_logs (id, job_name, status, full_sync, stats, error_detail, started_at, finished_at) '
            'VALUES (:id, :job_name, :status, :full_sync, :stats, :error_detail, :started_at, :finished_at)',
            r,
        )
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
            r[0]: {'status': r[1], 'stats': r[2], 'error_detail': r[3], 'started_at': r[4], 'finished_at': r[5]}
            for r in conn.execute('SELECT id, status, stats, error_detail, started_at, finished_at FROM sync_logs')
        }
    finally:
        conn.close()


def test_rewrites_only_status(tmp_path):
    """核心保证：只把 status 改成 failed，审计原文（stats/error_detail/时间）一个都不动。"""
    db = tmp_path / 't.db'
    stats = str(
        {
            'total': 4,
            'success': 0,
            'skipped': 0,
            'failed': 3,
            'errors': ['ZH012926 取数失败：且慢 返回结构异常，已记录'],
            'empty_series': ['XCOVSEX'],
        }
    )
    _make_db(db, [_row(1418, 'success', stats)])
    before = _rows(db)

    proc = _run(db, '--apply')
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert '待修复 1 行' in proc.stdout
    assert '修复完成：1 行' in proc.stdout

    after = _rows(db)
    assert after[1418]['status'] == 'failed'
    for col in ('stats', 'error_detail', 'started_at', 'finished_at'):
        assert after[1418][col] == before[1418][col], f'{col} 被改动'


def test_skipped_rows_keep_success(tmp_path):
    """skipped>0 = 「部分失败 + 有正常处理」，按设计就该绿（fund_style 的 193 skipped 形态）。"""
    db = tmp_path / 't.db'
    stats = str(
        {
            'total': 194,
            'success': 0,
            'skipped': 193,
            'failed': 1,
            'errors': [{'fund_code': '034567', 'stage': 'fetch_style', 'error': '无数据'}],
        }
    )
    _make_db(db, [_row(1246, 'success', stats, job_name='fund_style')])

    proc = _run(db, '--apply')
    assert '待修复 0 行' in proc.stdout
    assert '保留 success 1 行' in proc.stdout
    assert _rows(db)[1246]['status'] == 'success'


def test_no_errors_not_touched(tmp_path):
    """errors 为空（例如纯空序列轮次）⇒ 不是假绿，不改。"""
    db = tmp_path / 't.db'
    stats = str({'total': 1, 'success': 0, 'skipped': 0, 'failed': 0, 'errors': [], 'empty_series': ['LONG_WIN']})
    _make_db(db, [_row(1, 'success', stats)])

    proc = _run(db, '--apply')
    assert '待修复 0 行' in proc.stdout
    assert _rows(db)[1]['status'] == 'success'


def test_rows_with_output_not_touched(tmp_path):
    """有落库（success>0）⇒ 部分失败仍按设计保持 success。"""
    db = tmp_path / 't.db'
    stats = str({'total': 2, 'success': 5, 'skipped': 0, 'failed': 1, 'errors': ['ZH000001 取数失败']})
    _make_db(db, [_row(2, 'success', stats)])

    proc = _run(db, '--apply')
    assert '待修复 0 行' in proc.stdout
    assert _rows(db)[2]['status'] == 'success'


def test_idempotent(tmp_path):
    db = tmp_path / 't.db'
    stats = str({'total': 4, 'success': 0, 'skipped': 0, 'failed': 3, 'errors': ['x']})
    _make_db(db, [_row(1418, 'success', stats)])

    assert _run(db, '--apply').returncode == 0
    proc = _run(db, '--apply')
    assert '待修复 0 行' in proc.stdout
    assert '无需修复' in proc.stdout


def test_dry_run_writes_nothing(tmp_path):
    db = tmp_path / 't.db'
    stats = str({'total': 4, 'success': 0, 'skipped': 0, 'failed': 3, 'errors': ['x']})
    _make_db(db, [_row(1418, 'success', stats)])

    proc = _run(db)
    assert proc.returncode == 0
    assert '待修复 1 行' in proc.stdout
    assert 'dry-run' in proc.stdout
    assert _rows(db)[1418]['status'] == 'success'


def test_broken_stats_is_ignored(tmp_path):
    """stats 不是可解析的 dict ⇒ 跳过该行，不炸整轮。"""
    db = tmp_path / 't.db'
    _make_db(db, [_row(9, 'success', 'not a dict'), _row(10, 'success', None)])

    proc = _run(db, '--apply')
    assert proc.returncode == 0
    assert '待修复 0 行' in proc.stdout
    assert _rows(db)[9]['status'] == 'success'
