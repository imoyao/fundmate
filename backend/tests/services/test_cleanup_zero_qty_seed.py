# -*- coding: utf-8 -*-
"""M29/P5 #4293：旧零张 seed 清理工具（cleanup_zero_qty_seed）回归用例。

覆盖：候选判据（零张旧行 + 配对真实行 + 金额差 ≤1% + 日期确认优先）、dry-run 只读、
apply 需 confirm/backup/audit、写前备份、审计 JSON、守恒断言（持仓数量/市值不变、残留 0）。
"""

import json
import sqlite3
from datetime import date

from app.tools.cleanup_zero_qty_seed import main


def _db_path(db) -> str:
    return str(db.get_bind().engine.url.database)


def _seed(db, make_position, make_transaction):
    pos = make_position(
        symbol='SH118006',
        name='阿拉转债',
        asset_type='bond',
        market='CN_A',
        account_name='证券账户',
        quantity=300,
        avg_price=13.52,
        current_price=13.52,
    )
    ledger_id = pos.ledger_id
    # 旧零张 seed（source 空、trade_date NULL、确认日 2026-01-08、金额 4056.20）
    old = make_transaction(
        pos.id,
        ledger_id,
        txn_type='buy',
        quantity=0,
        price=0,
        amount=4056.20,
        confirm_date=date(2026, 1, 8),
        allow_null_trade_date=True,
        position_name='阿拉转债',
        symbol='SH118006',
        source=None,
    )
    # 配对真实行（同 position/type/日，金额差 0.20 元 < 1%）
    real = make_transaction(
        pos.id,
        ledger_id,
        txn_type='buy',
        quantity=300,
        price=13.52,
        confirm_date=date(2026, 1, 8),
        position_name='阿拉转债',
        symbol='SH118006',
        source='ths_stock',
    )
    # 无配对的零张行（不得被误删）
    lone = make_transaction(
        pos.id,
        ledger_id,
        txn_type='sell',
        quantity=0,
        price=0,
        amount=100,
        confirm_date=date(2026, 2, 1),
        allow_null_trade_date=True,
        position_name='阿拉转债',
        symbol='SH118006',
        source=None,
    )
    db.commit()
    return pos, old, real, lone


def _fetch_txn_ids(path: str) -> set[int]:
    con = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
    try:
        return {r[0] for r in con.execute('SELECT id FROM transactions')}
    finally:
        con.close()


def test_dry_run_lists_candidate_but_deletes_nothing(db, make_position, make_transaction, tmp_path):
    pos, old, real, lone = _seed(db, make_position, make_transaction)
    path = _db_path(db)

    rc = main(['--db', path, '--ledger', str(pos.ledger_id)])

    assert rc == 1, '有待清理行 dry-run 应返回 1'
    assert {old.id, real.id, lone.id} <= _fetch_txn_ids(path)


def test_apply_requires_confirm_backup_audit(db, make_position, make_transaction):
    path = _db_path(db)
    try:
        main(['--db', path, '--apply'])
    except SystemExit as exc:
        assert exc.code == 2
    else:  # pragma: no cover - 必须拒绝
        raise AssertionError('--apply 缺 confirm/backup/audit 必须被 argparse 拒绝')


def test_apply_deletes_only_paired_zero_qty_seed_and_writes_audit(db, make_position, make_transaction, tmp_path):
    pos, old, real, lone = _seed(db, make_position, make_transaction)
    pos_id, old_id, real_id, lone_id = pos.id, old.id, real.id, lone.id
    path = _db_path(db)
    backup = tmp_path / 'invest.bak'
    audit = tmp_path / 'audit.json'

    rc = main(
        [
            '--db',
            path,
            '--ledger',
            str(pos.ledger_id),
            '--apply',
            '--confirm',
            '--backup',
            str(backup),
            '--audit',
            str(audit),
        ]
    )

    assert rc == 0
    assert backup.exists(), '写前必须备份'
    ids = _fetch_txn_ids(path)
    assert old_id not in ids, '配对的旧零张行应删除'
    assert real_id in ids, '真实行必须保留'
    assert lone_id in ids, '无配对的零张行不得误删'

    payload = json.loads(audit.read_text(encoding='utf-8'))
    assert payload['deleted_count'] == 1
    assert payload['deleted'][0]['id'] == old_id
    assert any(row['id'] == real_id for row in payload['deleted'][0]['kept_rows'])
    assert payload['before_positions'][str(pos_id)]['quantity'] == payload['after_positions'][str(pos_id)]['quantity']
    assert payload['ledger_value_before'][1] == payload['ledger_value_after'][1]
