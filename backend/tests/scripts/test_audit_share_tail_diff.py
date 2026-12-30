# -*- coding: utf-8 -*-
"""只读统计脚本 audit_share_tail_diff 的单测（源 CNB #1967）。

覆盖：
- 正向：场外尾差（0.0004 / 0.005 份）判 within；超上限判 beyond；场所判不出判 unknown；
- 反向：非 `quantity` 差异 / 非 pending / 非份额级流水 不得计入；
- 锚点：有锚点时只计快照日之后的流水（口径与 reconciliation_theory 一致）；
- 只读性 + 常量一致性：CLI 跑完库零变化；脚本常量与 app 侧真相源逐值相等。
"""

import os
import sqlite3
import sys

import pytest

_SCRIPTS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', 'scripts'))
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

import audit_share_tail_diff as m  # noqa: E402

_TXN_COLS = 'id, ledger_id, symbol, symbol_norm, type, quantity, confirm_date, trade_date, position_id'
_POS_COLS = 'id, ledger_id, symbol, symbol_norm, type, quantity, snapshot_quantity, snapshot_date'
_DISC_COLS = 'id, ledger_id, symbol, discrepancy_type, status, diff'

# positions: (id, ledger_id, symbol, symbol_norm, type, quantity, snapshot_quantity, snapshot_date)
_POSITIONS = [
    # 1 场外无锚点 / 2 场内 / 3 无流水 / 4 有锚点（快照日 2026-01-01）
    (1, 13, '020106', 'OTC:020106', 'fund', 1000000, None, None),
    (2, 12, 'SH600519', 'EXCHANGE:SH600519', 'stock', 1000000, None, None),
    (3, 13, '015916', 'OTC:015916', 'fund', 1000000, None, None),
    (4, 13, '110001', 'OTC:110001', 'fund', 1000000, 900000, '2026-01-01'),
]

# transactions: (id, ledger_id, symbol, symbol_norm, type, quantity, confirm_date, trade_date, position_id)
_TXNS = [
    # 场外 020106：2 笔买入（0.005×2 = 0.01 份上限）
    (1, 13, '020106', 'OTC:020106', 'buy', 600000, '2026-02-01', None, 1),
    (2, 13, '020106', 'OTC:020106', 'buy', 400000, '2026-03-01', None, 1),
    # 场内 SH600519：3 笔 · 整份
    (3, 12, 'SH600519', 'EXCHANGE:SH600519', 'buy', 500000, '2026-02-01', None, 2),
    (4, 12, 'SH600519', 'EXCHANGE:SH600519', 'sell', 200000, '2026-03-01', None, 2),
    (5, 12, 'SH600519', 'EXCHANGE:SH600519', 'buy', 100000, '2026-04-01', None, 2),
    # 有锚点 110001：快照日之前 1 笔 + 之后 1 笔（只有之后那笔参与）
    (6, 13, '110001', 'OTC:110001', 'buy', 100000, '2025-12-01', None, 4),
    (7, 13, '110001', 'OTC:110001', 'buy', 100000, '2026-02-01', None, 4),
    # 非份额级流水（现金分红）不得计入
    (8, 13, '020106', 'OTC:020106', 'dividend', 0, '2026-03-05', None, 1),
]

# discrepancies: (id, ledger_id, symbol, discrepancy_type, status, diff 最小单位)
_DISCS = [
    (1, 13, '020106', 'quantity', 'pending', 5),  # 0.0005 份，上限 100 ⇒ within
    (2, 12, 'SH600519', 'quantity', 'pending', 5000),  # 0.5 份，上限 5000 ⇒ within
    (3, 13, '015916', 'quantity', 'pending', 99999),  # 无流水 ⇒ 1 笔的上限 50 ⇒ beyond
    (4, 13, '110001', 'quantity', 'pending', 60),  # 锚点后期 1 笔 ⇒ 上限 50 ⇒ beyond
    (5, 13, '020106', 'no_anchor', 'pending', 5),  # 非 quantity ⇒ 不计
    (6, 13, '020106', 'quantity', 'ignored', 5),  # 非 pending ⇒ 不计
    (7, 13, 'MGR_0001', 'quantity', 'pending', 7),  # 场所判不出 ⇒ unknown
]


def _make_db(conn: sqlite3.Connection) -> None:
    conn.execute(
        'CREATE TABLE positions (id INTEGER PRIMARY KEY, ledger_id INTEGER, symbol VARCHAR, '
        'symbol_norm VARCHAR, type VARCHAR, quantity INTEGER, '
        'snapshot_quantity INTEGER, snapshot_date DATE)'
    )
    conn.execute(
        'CREATE TABLE transactions (id INTEGER PRIMARY KEY, ledger_id INTEGER, symbol VARCHAR, '
        'symbol_norm VARCHAR, type VARCHAR, quantity INTEGER, confirm_date DATE, '
        'trade_date DATETIME, position_id INTEGER)'
    )
    conn.execute(
        'CREATE TABLE discrepancies (id INTEGER PRIMARY KEY, ledger_id INTEGER, symbol VARCHAR, '
        'discrepancy_type VARCHAR, status VARCHAR, diff INTEGER)'
    )
    conn.executemany('INSERT INTO positions VALUES (?,?,?,?,?,?,?,?)', _POSITIONS)
    conn.executemany('INSERT INTO transactions VALUES (?,?,?,?,?,?,?,?,?)', _TXNS)
    conn.executemany('INSERT INTO discrepancies VALUES (?,?,?,?,?,?)', _DISCS)
    conn.commit()


@pytest.fixture()
def conn():
    c = sqlite3.connect(':memory:')
    _make_db(c)
    try:
        yield c
    finally:
        c.close()


def _by_id(result):
    return {it['discrepancy_id']: it for it in result['items']}


# ─────────────── 正向 ───────────────


def test_only_pending_quantity_rows_are_counted(conn):
    result = m.collect(conn)
    assert sorted(_by_id(result)) == [1, 2, 3, 4, 7]


def test_otc_tail_diff_within_per_flow_tolerance(conn):
    it = _by_id(m.collect(conn))[1]
    assert it['venue'] == 'OTC'
    assert it['n_flows'] == 2  # 现金分红（quantity=0）与 dividend 类型不计
    assert it['tolerance_units'] == 100  # 0.005 份 × 2 笔
    assert it['verdict'] == 'within'
    assert it['abs_diff_shares'] == pytest.approx(0.0005)


def test_exchange_tolerance_is_half_share_not_per_flow(conn):
    it = _by_id(m.collect(conn))[2]
    assert it['venue'] == 'EXCHANGE'
    assert it['n_flows'] == 3
    assert it['tolerance_units'] == 5000  # 0.5 份，不随笔数累积
    assert it['verdict'] == 'within'


def test_no_flows_still_uses_one_flow_floor(conn):
    """无流水持仓：n_flows=0，上限按 1 笔（0.005 份）取，大差额必判 beyond。"""
    it = _by_id(m.collect(conn))[3]
    assert it['n_flows'] == 0
    assert it['tolerance_units'] == 50
    assert it['verdict'] == 'beyond'


def test_anchor_only_counts_flows_after_snapshot_date(conn):
    """有锚点：快照日（2026-01-01）之前那笔 buy 不参与，只数之后的 1 笔。"""
    it = _by_id(m.collect(conn))[4]
    assert it['n_flows'] == 1
    assert it['tolerance_units'] == 50
    assert it['verdict'] == 'beyond'


def test_unknown_venue_is_not_guessed(conn):
    it = _by_id(m.collect(conn))[7]
    assert it['venue'] is None
    assert it['tolerance_units'] is None
    assert it['verdict'] == 'unknown'


def test_counts_and_buckets_add_up(conn):
    result = m.collect(conn)
    assert result['total'] == 5
    assert result['counts'] == {'within': 2, 'beyond': 2, 'unknown': 1}
    assert sum(result['buckets'].values()) == 5


# ─────────────── 分类函数 ───────────────


def test_tolerance_uses_flow_count_not_constant():
    """20 笔时上限必须是 0.005×20 = 0.1 份（1000 毫份）——固定 0.01 不够也不说得清。"""
    assert m.tolerance_units('OTC', 20) == 1000
    assert m.tolerance_units('EXCHANGE', 20) == 5000
    assert m.tolerance_units('', 20) is None


def test_classify_boundary_is_inclusive():
    assert m.classify(100, 100) == 'within'
    assert m.classify(101, 100) == 'beyond'
    assert m.classify(1, None) == 'unknown'


# ─────────────── 只读性 ───────────────


def _snapshot(conn: sqlite3.Connection) -> list:
    return sorted(conn.execute('SELECT %s FROM discrepancies' % _DISC_COLS).fetchall())


def test_cli_is_read_only(tmp_path, monkeypatch):
    db_file = tmp_path / 'invest.db'
    src = sqlite3.connect(str(db_file))
    try:
        _make_db(src)
    finally:
        src.close()
    before = _snapshot(sqlite3.connect(str(db_file)))

    json_out = tmp_path / 'tail.json'
    monkeypatch.setattr(sys, 'argv', ['audit', '--db', str(db_file), '--json-out', str(json_out)])
    assert m.main() == 0
    assert _snapshot(sqlite3.connect(str(db_file))) == before
    assert json_out.exists()


def test_cli_missing_tables_returns_1(tmp_path, monkeypatch, capsys):
    db_file = tmp_path / 'empty.db'
    sqlite3.connect(str(db_file)).close()
    monkeypatch.setattr(sys, 'argv', ['audit', '--db', str(db_file)])
    assert m.main() == 1
    assert '缺少表' in capsys.readouterr().out


# ─────────────── 常量一致性（防漂移） ───────────────


def test_constants_match_application_truth_source():
    from app.core.money import Money
    from app.services.reconciliation.reconciliation_theory import (
        _ADD_TYPES,
        _SELL_TYPES,
        EXCHANGE_TOL_UNITS,
        OTC_TOL_UNITS_PER_FLOW,
    )

    assert tuple(m.ADD_TYPES) == tuple(_ADD_TYPES)
    assert tuple(m.SELL_TYPES) == tuple(_SELL_TYPES)
    assert int(m.SHARE_SCALE) == int(Money.SHARE_FACTOR)
    assert int(m.OTC_TOL_UNITS_PER_FLOW) == int(OTC_TOL_UNITS_PER_FLOW)
    assert int(m.EXCHANGE_TOL_UNITS) == int(EXCHANGE_TOL_UNITS)


@pytest.mark.parametrize(
    'symbol,asset_type,expected',
    [
        ('020106', 'fund', 'OTC'),
        ('004369', 'money_fund', 'OTC'),
        ('SH600519', 'stock', 'EXCHANGE'),
        ('SZ159915', 'etf', 'EXCHANGE'),
        ('SH970164', 'money_fund', 'EXCHANGE'),  # 场内货基特例
        ('__CASH__', 'stock', ''),  # 哨兵恒无场所
        ('MGR_0001', 'manager', ''),
        ('', '', ''),
    ],
)
def test_venue_of_row_matches_application(symbol, asset_type, expected):
    from app.core.venues import venue_of_row as app_venue

    assert m.venue_of_row(symbol, asset_type) == app_venue(symbol, asset_type) == expected


def test_venue_of_row_unknown_asset_type_not_guessed():
    assert m.venue_of_row('123456', None) == ''
