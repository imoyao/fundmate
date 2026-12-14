# -*- coding: utf-8 -*-
"""交易编辑的审计留痕（`transaction_edit` 动作）。

## 背景（2026-11-15 实测）

排查「补录日志记 115 份 @30 元、落库行是 30 份 @115 元」时，唯一线索是
`transactions.updated_at` 比 `created_at` 晚 3 分钟——**改的人、改前改后都查不到**。
补录/回补/重建/删除都写 `adjustment_logs`，唯独最常走的「编辑交易」不写。

本文件锁住三件事：
1. 改了哪几个字段，日志里就只有哪几个（不塞整行，避免「改了什么」被噪声淹没）；
2. 值没变化时不写日志（重复提交同一份表单不该留痕）；
3. `import_hash` 被清空是编辑的**后果**，不进日志字段（记录它会误导排查）。
"""

import json
from datetime import date, datetime

import pytest

from app.core.money import Money
from app.domains.ledgers.models import Ledger
from app.domains.reconciliation.models import AdjustmentLog
from app.domains.transactions.models import Transaction
from app.services.ledger.ledger_write_service import update_ledger_transaction


@pytest.fixture
def ledger(db):
    lg = Ledger(name='同花顺（银河证券）', ledger_type='stock', family_id=1)
    db.add(lg)
    db.flush()
    return lg


def _txn(db, ledger, **overrides):
    txn = Transaction(
        family_id=1,
        ledger_id=ledger.id,
        symbol='SH600027',
        txn_type='buy',
        confirm_date=date(2026, 1, 5),
        quantity=Money.shares_to_min_unit(1000),
        price=Money.yuan_to_price_units(5.49),
        amount=Money.yuan_to_cents(5490),
        position_name='华电国际',
        account_name=ledger.name,
        asset_type='stock',
        status='success',
    )
    for key, value in overrides.items():
        setattr(txn, key, value)
    db.add(txn)
    db.flush()
    return txn


def _log(db) -> AdjustmentLog:
    logs = db.query(AdjustmentLog).filter(AdjustmentLog.action == 'transaction_edit').all()
    assert len(logs) == 1, f'应当只写一条审计，实际 {len(logs)} 条'
    return logs[0]


def test_edit_quantity_records_only_that_field(db, ledger):
    txn = _txn(db, ledger)

    update_ledger_transaction(db, ledger, txn, {'quantity': 1200})

    log = _log(db)
    before = json.loads(log.before_json)
    after = json.loads(log.after_json)
    assert before['transaction_id'] == txn.id
    assert before['fields']['quantity'] == Money.shares_to_min_unit(1000)
    # 改数量会按「价格×数量」重算金额，故 amount 也是**真的变了**，必须一并留痕；
    # 但除这两个字段外不许出现别的（否则「改了什么」被噪声淹没）。
    assert set(after['changed']) == {'quantity', 'amount'}
    assert after['fields']['quantity'] == Money.shares_to_min_unit(1200)


def test_edit_multiple_fields_lists_each_change(db, ledger):
    txn = _txn(db, ledger)

    update_ledger_transaction(db, ledger, txn, {'price': 6.1, 'notes': '按对账单更正'})

    after = json.loads(_log(db).after_json)
    assert set(after['changed']) == {'price', 'amount', 'notes'}
    assert after['fields']['notes'] == '按对账单更正'


def test_no_change_writes_no_audit(db, ledger):
    """重复提交同一份表单（值没变）不该留痕——否则日志会被空转动作淹没。"""
    txn = _txn(db, ledger)

    update_ledger_transaction(db, ledger, txn, {'quantity': 1000, 'price': 5.49})

    assert db.query(AdjustmentLog).count() == 0


def test_import_hash_clearing_is_not_audited_as_user_field(db, ledger):
    """`import_hash` 被清空是编辑的后果，不是用户输入：记进日志只会误导排查。"""
    txn = _txn(db, ledger, import_hash='deadbeef')

    update_ledger_transaction(db, ledger, txn, {'notes': '手工更正'})

    after = json.loads(_log(db).after_json)
    assert 'import_hash' not in after['fields']
    assert txn.import_hash is None


# ── 确认日编辑入口的一致性守卫 ──────────────────────────────────────────
# 确认日是交易日之后份额登记的那天（场外基金 T+1/T+2，场内同日）。
# 两列都开放编辑后，单改一列就可能把另一列落在过去，必须在服务层统一把关。


def test_edit_confirm_date_earlier_than_trade_date_rejected(db, ledger):
    """确认日早于交易日 ⇒ 400（口径错乱，不允许落库）。"""
    from app.services.ledger.ledger_write_service import LedgerWriteError

    txn = _txn(db, ledger, trade_date=date(2026, 1, 6))
    with pytest.raises(LedgerWriteError, match='确认日不能早于交易日期'):
        update_ledger_transaction(db, ledger, txn, {'confirm_date': '2026-01-05'})


def test_edit_trade_date_earlier_than_existing_confirm_date_rejected(db, ledger):
    """只改交易日、把既有确认日落在过去 ⇒ 同样 400（终值把关，不区分改的是哪列）。"""
    from app.services.ledger.ledger_write_service import LedgerWriteError

    txn = _txn(db, ledger, confirm_date=date(2026, 1, 8))
    with pytest.raises(LedgerWriteError, match='确认日不能早于交易日期'):
        update_ledger_transaction(db, ledger, txn, {'trade_date': '2026-01-09'})


def test_edit_confirm_date_equal_or_after_trade_date_ok(db, ledger):
    """确认日 ≥ 交易日（含 T+1）合法；确认日仍可独立修正。"""
    txn = _txn(db, ledger, trade_date=date(2026, 1, 6))
    update_ledger_transaction(db, ledger, txn, {'confirm_date': '2026-01-07'})
    assert txn.confirm_date == date(2026, 1, 7)


def test_edit_confirm_date_guard_skips_null_trade_date(db, ledger):
    """历史行 trade_date 为 NULL（只有确认日）不受守卫影响，照常可编辑。"""
    txn = _txn(db, ledger, trade_date=None)
    update_ledger_transaction(db, ledger, txn, {'confirm_date': '2025-12-31'})
    assert txn.confirm_date == date(2025, 12, 31)


def test_edit_confirm_date_guard_handles_datetime_trade_date(db, ledger):
    """存量 trade_date 带时分秒（DateTime 列）时归一成 date 再比较，不抛 TypeError。"""
    txn = _txn(db, ledger, trade_date=datetime(2026, 1, 6, 0, 0, 0))
    update_ledger_transaction(db, ledger, txn, {'confirm_date': '2026-01-07'})
    assert txn.confirm_date == date(2026, 1, 7)
