# -*- coding: utf-8 -*-
"""``mark_already_recorded`` 的金额容差与份额二次判据（#3608）。

真库形态（账本 12，2026-12-13 实测）：同一笔转债买卖被导入两遍——

- 旧那套是 2026-08-29 批量种子：``quantity=0``、``price=0``、``trade_date=NULL``、``source=NULL``；
- 新那套是 2026-11-30 流水同步：``source='ths_stock'``，带真实张数与价格。

两边同 ``position``、同 ``confirm_date``、同方向，**金额差 0.10 ~ 0.69 元**。而
``mark_already_recorded`` 当时写死「金额 1 分钱内」，``is_near_duplicate`` 用 1%，
28 对全部落在两道判据的缝隙里 ⇒ 同一笔记了两遍。

本文件的用例钉三件事：缝补上了（用例 1）、没顺手把「同日同额的真两笔」吞掉
（用例 2/3/6）、被挡的行说得清是被谁挡的（用例 4）。
"""

import json
from datetime import date, datetime

from app.domains.ledgers.models import Ledger
from app.domains.transactions.models import Transaction
from app.services.importer.flow_dedup import (
    is_near_duplicate,
    mark_already_recorded,
    near_local_index,
)

_seq = {'n': 0}


def _ledger(db, name='同花顺', ledger_type='stock'):
    ledger = Ledger(name=name, ledger_type=ledger_type, family_id=1)
    db.add(ledger)
    db.commit()
    return ledger


def _local(db, ledger, **over):
    """本地已有流水（金额存分、份额存 1e4 缩放，与落库后同形）。"""
    _seq['n'] += 1
    data = dict(
        ledger_id=ledger.id,
        family_id=1,
        symbol='SH111016',
        symbol_norm='EXCHANGE:SH111016',
        asset_type='bond',
        txn_type='sell',
        trade_date=None,
        confirm_date=date(2026, 1, 6),
        quantity=0,
        price=0,
        amount=456292,
        status='success',
        import_hash=f'local-{_seq["n"]}',
    )
    data.update(over)
    txn = Transaction(**data)
    db.add(txn)
    db.commit()
    return txn


def _row(ledger_id, **over):
    """上游同步的预览行（金额元 / 份额份，与前端回传同形）。"""
    row = dict(
        ledger_id=ledger_id,
        symbol='SH111016',
        op_type='sell',
        trade_date='2026-01-06',
        confirm_date='2026-01-06',
        amount=4563.15,
        quantity=30.0,
        import_hash=f'sync-{_seq["n"]}-{id(over)}',
        is_duplicate=False,
    )
    row.update(over)
    return row


def test_zero_quantity_old_row_matches_share_bearing_sync_row(db):
    """#3608 本尊：本地零张 ¥4,562.92 vs 同步 30 张 ¥4,563.15（差 0.23 元）⇒ 判重。

    旧判据下这条差 0.23 元 > 1 分钱 ⇒ 放行，于是同一笔在账本里出现两遍。
    """
    ledger = _ledger(db)
    local = _local(db, ledger)
    row = _row(ledger.id)

    assert mark_already_recorded({ledger.id}, [row]) == 1
    assert row['is_duplicate'] is True
    assert row['duplicate_of'] == local.id


def test_two_real_trades_close_amount_but_different_shares_are_kept(db):
    """同日同标同向、金额差 0.5%，但份额差 3.4% ⇒ 是两笔真交易，不许吞。

    这是 #3448 定调「判据分不清真两笔，拦=替用户删账」的守门用例：
    放宽金额容差必须配份额二次判据，否则补缝的代价是吃掉真实流水。
    """
    ledger = _ledger(db)
    _local(db, ledger, quantity=290000, amount=454000)  # 29 张 ¥4,540.00
    row = _row(ledger.id)  # 30 张 ¥4,563.15，金额差 0.5%、份额差 3.4%

    assert mark_already_recorded({ledger.id}, [row]) == 0
    assert not row.get('is_duplicate')


def test_amount_gap_beyond_one_percent_is_still_allowed(db):
    """金额差 1.5% ⇒ 不是同一笔。容差从 1 分钱放宽到 1%，但不是放宽到「随便」。"""
    ledger = _ledger(db)
    _local(db, ledger, quantity=300000, amount=449500)  # ¥4,495.00，比本行低 1.5%
    row = _row(ledger.id)

    assert mark_already_recorded({ledger.id}, [row]) == 0


def test_duplicate_reason_names_the_local_row(db):
    """被挡的行必须说清「被谁的哪一条挡的、差多少」——提交后用户没有预览页可改。"""
    ledger = _ledger(db)
    local = _local(db, ledger)
    row = _row(ledger.id)

    mark_already_recorded({ledger.id}, [row])

    assert row['duplicate_reason'] == f'库内已有同一笔（流水 id={local.id}：本地 ¥4562.92 / 本行 ¥4563.15，相差 ¥0.23）'


def test_one_local_row_absorbs_only_one_incoming_row(db):
    """一对一消费：本地只有 1 条，批内来了 2 条近似行 ⇒ 第 2 条必须放行。

    同一天分两笔卖出是真实现象；一条本地行抵掉两条等于让账变少。
    """
    ledger = _ledger(db)
    _local(db, ledger)
    first = _row(ledger.id, import_hash='sync-a')
    second = _row(ledger.id, import_hash='sync-b', amount=4563.20)

    assert mark_already_recorded({ledger.id}, [first, second]) == 1
    assert first['is_duplicate'] is True
    assert not second.get('is_duplicate')


def test_cross_ledger_same_flow_is_not_duplicate(db):
    """另一个账本导过同一笔，不等于本账本导过（同 `uq_txn_import_hash` 的账本隔离）。"""
    other = _ledger(db, name='银河')
    _local(db, other)
    mine = _ledger(db, name='同花顺')
    row = _row(mine.id)

    assert mark_already_recorded({mine.id}, [row]) == 0


def test_keep_duplicate_row_is_left_alone(db):
    """用户显式勾了「保留」⇒ 不再标重（逃生门）。"""
    ledger = _ledger(db)
    _local(db, ledger)
    row = _row(ledger.id, keep_duplicate=True)

    assert mark_already_recorded({ledger.id}, [row]) == 0
    assert not row.get('is_duplicate')


def test_preview_judgement_also_uses_shares(db):
    """预览阶段（`is_near_duplicate`）走同一个匹配函数，份额判据同样生效。"""
    ledger = _ledger(db)
    _local(db, ledger, quantity=290000, amount=454000)
    index = near_local_index(db, ledger.id)

    assert is_near_duplicate(_row(ledger.id), index) is False
    assert is_near_duplicate(_row(ledger.id, quantity=0.0, amount=4540.00), index) is True


def test_trade_date_null_local_row_still_matches(db):
    """本地行 `trade_date IS NULL`（历史导入签名）不影响判重：有效日走确认日。"""
    ledger = _ledger(db)
    local = _local(db, ledger, trade_date=None, confirm_date=date(2026, 1, 6))
    row = _row(ledger.id, trade_date='2026-01-06')

    assert mark_already_recorded({ledger.id}, [row]) == 1
    assert row['duplicate_of'] == local.id


def test_same_day_across_trade_and_confirm_day_is_not_matched(db):
    """已知边界：行侧交易日优先、库内 COALESCE 同序，**日期差一天不匹配**。

    跨来源的「T 申请 / T+1 确认」记法差异不在本卡范围（#3608 的 28 对日期本就相同）；
    这里把边界写成用例，免得以后有人以为「已经按确认日兜底」。
    """
    ledger = _ledger(db)
    _local(db, ledger, trade_date=None, confirm_date=date(2026, 1, 5))
    row = _row(ledger.id, trade_date='2026-01-06')

    assert mark_already_recorded({ledger.id}, [row]) == 0


def test_conversion_leg_is_matched_by_shares_despite_rewritten_amount(db):
    """转股腿（extra.conversion）结转后金额是账面成本、上游原值是 0 ⇒ 仍必须判重。

    真库实测：SH113672（130 张）/ SH603327（1591 股）确认转股后再次同步，金额与
    上游差 100%，金额判据认不出；若不按「转股腿 + 同日同标同向 + 份额一致」兜住，
    每换一次账户名（指纹随之变化）就会把结转腿再导一遍、并且会在结转日志上再叠一层。
    """
    ledger = _ledger(db)
    extra = json.dumps({'conversion': {'v': 1, 'role': 'out', 'status': 'applied'}})
    local = _local(
        db,
        ledger,
        txn_type='withdraw',
        quantity=1300000,
        amount=1896404,
        confirm_date=date(2026, 1, 26),
        extra=extra,
    )
    row = _row(
        ledger.id,
        op_type='withdraw',
        trade_date='2026-01-26',
        confirm_date='2026-01-26',
        quantity=130.0,
        amount=0.0,
        import_hash='sync-conv-withdraw',
    )

    assert mark_already_recorded({ledger.id}, [row]) == 1
    assert row['is_duplicate'] is True
    assert row['duplicate_of'] == local.id


def test_non_conversion_withdrawal_with_different_amount_is_still_kept(db):
    """同形但不是转股腿：金额对不上就是两笔（别把转股腿的豁免放成全局）。"""
    ledger = _ledger(db)
    _local(db, ledger, txn_type='withdraw', quantity=1300000, amount=1896404, confirm_date=date(2026, 1, 26))
    row = _row(
        ledger.id,
        op_type='withdraw',
        trade_date='2026-01-26',
        confirm_date='2026-01-26',
        quantity=130.0,
        amount=0.0,
        import_hash='sync-plain-withdraw',
    )

    assert mark_already_recorded({ledger.id}, [row]) == 0


def test_conversion_leg_preview_is_near_duplicate_by_shares(db):
    """预览侧（近重复索引）同样认转股腿，避免预览说「新增」、提交才被拦。"""
    ledger = _ledger(db)
    extra = json.dumps({'conversion': {'v': 1, 'role': 'in', 'status': 'applied'}})
    _local(
        db,
        ledger,
        txn_type='deposit',
        quantity=15910000,
        amount=1896251,
        confirm_date=date(2026, 1, 26),
        extra=extra,
    )
    index = near_local_index(db, ledger.id)
    row = _row(
        ledger.id,
        op_type='deposit',
        trade_date='2026-01-26',
        confirm_date='2026-01-26',
        quantity=1591.0,
        amount=0.0,
        import_hash='sync-conv-deposit',
    )

    assert is_near_duplicate(row, index) is True


def test_local_row_with_trade_date_uses_it_before_confirm_date(db):
    """有效日「交易日优先」是设计（显示口径），不是这里该改的方向。"""
    ledger = _ledger(db)
    _local(db, ledger, trade_date=datetime(2026, 1, 7), confirm_date=date(2026, 1, 6))
    row = _row(ledger.id, trade_date='2026-01-06')

    assert mark_already_recorded({ledger.id}, [row]) == 0


def test_dividend_cash_preview_matches_old_dividend_local_row(db):
    """#142 派息重复：库内旧口径 ``txn_type='dividend'``（459 条）与同步预览行
    ``op_type='dividend_cash'``（新细分，39 条）键不同形 ⇒ 近重复判据整体失效。

    修复口径：判重键把 ``dividend_cash`` 归一到 ``dividend``（同一笔现金分红的
    两代写法）；``dividend_reinvest`` 不参与归一（再投会加份额，与现金分红不是
    同一笔，拦了等于替用户删账）。日期/金额/份额判据不变。
    """
    ledger = _ledger(db)
    _local(
        db,
        ledger,
        txn_type='dividend',
        symbol='OF017787',
        asset_type='fund',
        amount=25000,
        quantity=0,
        price=0,
        trade_date=None,
        confirm_date=date(2026, 12, 10),
    )
    row = _row(
        ledger.id,
        op_type='dividend_cash',
        symbol='OF017787',
        trade_date='2026-12-10',
        confirm_date='2026-12-10',
        amount=250.0,
        quantity=0.0,
    )

    assert mark_already_recorded({ledger.id}, [row]) == 1


def test_tax_preview_matches_old_tax_local_row(db):
    """#142 另一半：库内旧口径 ``tax``（20 条）与预览行 ``dividend_tax``（205 条）。"""
    ledger = _ledger(db)
    _local(
        db,
        ledger,
        txn_type='tax',
        symbol='OF017787',
        asset_type='fund',
        amount=-1234,
        quantity=0,
        price=0,
        trade_date=None,
        confirm_date=date(2026, 12, 10),
    )
    row = _row(
        ledger.id,
        op_type='dividend_tax',
        symbol='OF017787',
        trade_date='2026-12-10',
        confirm_date='2026-12-10',
        amount=-12.34,
        quantity=0.0,
    )

    assert mark_already_recorded({ledger.id}, [row]) == 1


def test_dividend_reinvest_is_not_folded_into_dividend(db):
    """红利再投与现金分红是两件事（再投加份额）：归一只限两代同形，不做语义合并。"""
    ledger = _ledger(db)
    _local(
        db,
        ledger,
        txn_type='dividend',
        symbol='OF019053',
        asset_type='fund',
        amount=10000,
        quantity=0,
        price=0,
        trade_date=None,
        confirm_date=date(2026, 12, 10),
    )
    row = _row(
        ledger.id,
        op_type='dividend_reinvest',
        symbol='OF019053',
        trade_date='2026-12-10',
        confirm_date='2026-12-10',
        amount=100.0,
        quantity=55.56,
    )

    assert mark_already_recorded({ledger.id}, [row]) == 0
