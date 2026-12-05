# -*- coding: utf-8 -*-
"""fix_reverse_repo_principal_fee 脚本单测（2026-12-02）。

覆盖：
- 正向：沪市 1000 元 / 深市 100 元整数倍之外的差额记为手续费，本金随之收正；
- 反向：差额 > 1 元（不是手续费形态）跳过并报告；货基 / 收益行 / 已挂持仓行不碰；
- dry-run 零写入；`--apply` 落库且幂等；回滚 SQL 与修复项逐行对应。
"""

import os
import sys

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

_SCRIPTS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', 'scripts'))
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

import fix_reverse_repo_principal_fee as m  # noqa: E402

from app.domains.transactions.models import Transaction  # noqa: E402


@pytest.fixture
def db_file(tmp_path):
    path = tmp_path / 'invest.db'
    engine = create_engine(f'sqlite:///{path.as_posix()}')
    Transaction.__table__.create(engine)
    engine.dispose()
    return path


def _insert(db_file, txns):
    engine = create_engine(f'sqlite:///{db_file.as_posix()}')
    session = sessionmaker(bind=engine)()
    try:
        for txn_id, symbol, asset_type, txn_type, amount, fee, position_id in txns:
            session.add(
                Transaction(
                    id=txn_id,
                    symbol=symbol,
                    asset_type=asset_type,
                    txn_type=txn_type,
                    amount=amount,
                    fee=fee,
                    position_id=position_id,
                    family_id=1,
                    status='success',
                )
            )
        session.commit()
    finally:
        session.close()
        engine.dispose()


def _rows(db_file):
    engine = create_engine(f'sqlite:///{db_file.as_posix()}')
    session = sessionmaker(bind=engine)()
    try:
        return {row.id: (row.amount, row.fee) for row in session.query(Transaction).order_by(Transaction.id).all()}
    finally:
        session.close()
        engine.dispose()


def test_dry_run_reports_without_writing(db_file, capsys):
    _insert(
        db_file,
        [
            (1, 'SH204001', 'reverse_repo', 'buy', 2_100_002, 0, None),
            (2, 'SZ131801', 'reverse_repo', 'buy', 10_000_050, 0, None),
        ],
    )

    assert m.main(['--db', str(db_file)]) == 0

    out = capsys.readouterr().out
    assert '#1 SH204001 buy' in out and '#2 SZ131801 buy' in out
    assert _rows(db_file) == {1: (2_100_002, 0), 2: (10_000_050, 0)}, 'dry-run 不得写库'


def test_apply_fixes_principal_and_is_idempotent(db_file, tmp_path, capsys):
    _insert(db_file, [(1, 'SH204001', 'reverse_repo', 'buy', 2_100_002, 0, None)])

    rollback = tmp_path / 'rollback.sql'
    assert m.main(['--db', str(db_file), '--apply', '--rollback-out', str(rollback)]) == 0
    assert _rows(db_file) == {1: (2_100_000, 2)}
    assert 'UPDATE transactions SET amount=2100002, fee=0 WHERE id=1;' in rollback.read_text(encoding='utf-8')

    # 再跑一次：fee 已非 0，不再命中
    capsys.readouterr()
    assert m.main(['--db', str(db_file), '--apply']) == 0
    assert '合计：0 行可修复' in capsys.readouterr().out


def test_skips_non_fee_shaped_and_non_orphan_rows(db_file, capsys):
    _insert(
        db_file,
        [
            (1, 'SH204001', 'reverse_repo', 'buy', 2_100_500, 0, None),  # 5 元差额：不是费
            (2, 'SH204001', 'reverse_repo', 'buy', 2_100_002, 0, 99),  # 已挂持仓
            (3, 'SH204001', 'reverse_repo', 'dividend', 2_100_002, 0, None),  # 收益行
            (4, '000198', 'money_fund', 'buy', 2_100_002, 0, None),  # 货基不按整数倍
            (5, 'SH204001', 'reverse_repo', 'buy', 2_100_002, 2, None),  # 已带 fee
        ],
    )

    assert m.main(['--db', str(db_file)]) == 0

    out = capsys.readouterr().out
    assert '合计：0 行可修复，1 行跳过' in out
    assert '跳过 #1' in out
