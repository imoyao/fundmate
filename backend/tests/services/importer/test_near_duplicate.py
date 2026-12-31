# -*- coding: utf-8 -*-
"""跨来源近似重复判定的回归网（2026-12-04 010710 事故）。

真实事故形态（本文件的数据就是照那次取的）：
2026-06-11 手工导入的申购是「确认日 + 截图净值保留 3 位」，
2026-12-04 AI 识别补录同一批是「申请日 + 确认净值 4 位小数」，
``compute_record_hash`` 里 source / nav 两个维度都不同 ⇒ 精确指纹必然判不出重复。
"""

from datetime import date, datetime

from app.domains.ledgers.models import Ledger
from app.domains.transactions.models import Transaction
from app.services.importer.near_duplicate import (
    drop_confirmed_duplicates,
    mark_duplicates,
)
from app.services.importer.preview_dedup_refresh import refresh_preview_duplicates

#: 2026-06-11 那条真实旧流水：657.12 份 / 1000.01 元 / 净值 1.5200
_OLD = dict(
    symbol='010710',
    txn_type='buy',
    trade_date=datetime(2025, 9, 24),
    confirm_date=date(2025, 9, 24),
    quantity=6571200,
    price=15200,
    amount=100001,
    import_hash='old-hash-010710',
)


def _ledger(db, name='支付宝', ledger_type='fund'):
    ledger = Ledger(name=name, ledger_type=ledger_type, family_id=1)
    db.add(ledger)
    db.commit()
    return ledger


def _existing(db, ledger, **over):
    data = dict(_OLD, ledger_id=ledger.id, family_id=1, status='success', symbol_norm='OTC:010710')
    data.update(over)
    txn = Transaction(**data)
    db.add(txn)
    db.commit()
    return txn


def _row(ledger_id, **over):
    """AI 识别出来的预览行（金额元 / 份额份 / 日期字符串，与前端回传同形）。"""
    row = dict(
        ledger_id=ledger_id,
        symbol='010710',
        op_type='buy',
        trade_date='2025-09-23',
        confirm_date='2025-09-24',
        amount=1000.01,
        quantity=657.12,
        price=1.5218,
        import_hash='new-hash-010710',
        is_duplicate=False,
    )
    row.update(over)
    return row


def test_near_duplicate_matches_across_source_and_nav_precision(db):
    """事故原形：source 不同（指纹含它）+ 净值精度不同（13.6 万翻倍就是这么来的）。"""
    ledger = _ledger(db)
    old = _existing(db, ledger)
    row = _row(ledger.id)

    mark_duplicates(db, 1, [row])

    assert row['is_duplicate'] is True
    assert row['duplicate_reason'] == 'near'
    assert row['duplicate_of'] == {'id': old.id, 'confirm_date': '2025-09-24', 'amount': 1000.01}


def test_near_duplicate_matches_dividend_cash_against_old_dividend(db):
    """#142 派息重复（家庭级链路）：库内旧口径 ``dividend`` vs AI 导入行
    ``dividend_cash``——归一键（:func:`mappings.dup_type_key`）两侧共用。"""
    ledger = _ledger(db)
    old = _existing(
        db,
        ledger,
        symbol='OF017787',
        txn_type='dividend',
        trade_date=datetime(2026, 12, 10),
        confirm_date=date(2026, 12, 10),
        quantity=0,
        price=0,
        amount=25000,
        import_hash='old-dividend',
    )
    row = _row(
        ledger.id,
        symbol='OF017787',
        op_type='dividend_cash',
        trade_date='2026-12-10',
        confirm_date='2026-12-10',
        amount=250.0,
        quantity=0.0,
        price=0,
        import_hash='new-dividend',
    )

    mark_duplicates(db, 1, [row])

    assert row['is_duplicate'] is True
    assert row['duplicate_of']['id'] == old.id


def test_near_duplicate_matches_dividend_tax_without_symbol(db):
    """2026-12-16 真实重复：红利税落库没存 symbol，同一份交割单重导必须被拦住。

    旧判重要求 ``symbol`` 非空；红利税是「有名字、无代码」的孤儿流水，
    于是每次重导都算新行（紫金矿业 2026-07-23 一天被写了三笔）。
    """
    ledger = _ledger(db, name='同花顺', ledger_type='stock')
    old = _existing(
        db,
        ledger,
        symbol=None,
        symbol_norm='',
        position_name='紫金矿业',
        txn_type='dividend_tax',
        trade_date=datetime(2026, 7, 23),
        confirm_date=date(2026, 7, 23),
        quantity=0,
        price=0,
        amount=-380,
        import_hash='old-tax',
    )
    row = _row(
        ledger.id,
        symbol='SH601899',
        name='紫金矿业',
        op_type='dividend_tax',
        trade_date='2026-07-23',
        confirm_date='2026-07-23',
        amount=-3.8,
        quantity=0.0,
        price=0,
        import_hash='new-tax',
    )

    mark_duplicates(db, 1, [row])

    assert row['is_duplicate'] is True
    assert row['duplicate_reason'] == 'near'
    assert row['duplicate_of']['id'] == old.id


def test_near_duplicate_tax_consumes_local_row_once(db):
    """同一天两笔一模一样的税只能抵掉一条旧行，第二条必须放行。"""
    ledger = _ledger(db, name='同花顺', ledger_type='stock')
    _existing(
        db,
        ledger,
        symbol=None,
        symbol_norm='',
        position_name='紫金矿业',
        txn_type='dividend_tax',
        trade_date=datetime(2026, 7, 23),
        confirm_date=date(2026, 7, 23),
        amount=-380,
        import_hash='old-tax',
    )
    first = _row(
        ledger.id,
        symbol='SH601899',
        name='紫金矿业',
        op_type='dividend_tax',
        confirm_date='2026-07-23',
        amount=-3.8,
        import_hash='new-tax-1',
    )
    second = _row(
        ledger.id,
        symbol='SH601899',
        name='紫金矿业',
        op_type='dividend_tax',
        confirm_date='2026-07-23',
        amount=-3.8,
        import_hash='new-tax-2',
    )

    mark_duplicates(db, 1, [first, second])

    assert first['is_duplicate'] is True
    assert second['is_duplicate'] is False


def test_near_duplicate_ignores_trade_date_drift(db):
    """申请日差一天不算不同：各来源对 T / T+1 的记法不一致，只有确认日可比。"""
    ledger = _ledger(db)
    _existing(db, ledger, trade_date=datetime(2025, 9, 25))
    row = _row(ledger.id, trade_date='2025-09-23')

    mark_duplicates(db, 1, [row])

    assert row['is_duplicate'] is True


def test_near_duplicate_rejects_amount_outside_tolerance(db):
    """金额差 2% 不是四舍五入，是真另一笔。"""
    ledger = _ledger(db)
    _existing(db, ledger)
    row = _row(ledger.id, amount=1020.0)

    mark_duplicates(db, 1, [row])

    assert row['is_duplicate'] is False


def test_near_duplicate_rejects_share_mismatch(db):
    """金额相同但份额差 6%：同日同额的两笔真实申购必须能分开（份额是第二道闸）。"""
    ledger = _ledger(db)
    _existing(db, ledger)
    row = _row(ledger.id, quantity=700.0)

    mark_duplicates(db, 1, [row])

    assert row['is_duplicate'] is False


def test_near_duplicate_matches_exact_amount_with_nav_precision_share_drift(db):
    """金额完全相同、份额差 1.5%：同一笔因两次净值口径不同（2 位 vs 4 位）。

    2026-12-14 ledger 15 实测 21/30 组落在这个缝隙：金额完全一致，份额只因一次按
    2 位净值、一次按 4 位确认净值换算而差 1%~2%。同一天同一基金确认净值只有一个，
    同额却份额不同只可能是净值来源不同 ⇒ 是同一笔，不是两笔真实申购。
    """
    ledger = _ledger(db)
    _existing(db, ledger)  # 657.12 份 / 1000.01 元
    row = _row(ledger.id, quantity=667.0)  # 差 1.48%，金额仍 1000.01

    mark_duplicates(db, 1, [row])

    assert row['is_duplicate'] is True
    assert row['duplicate_reason'] == 'near'


def test_near_duplicate_keeps_tight_share_tol_when_amount_only_close(db):
    """金额只差 0.5%（未精确相同）时份额仍按 0.5% 判：两笔真交易不能被吞。

    放宽份额容差只对「金额完全相同」生效；金额只落在 1% 容差里时，份额差异
    才可能是另一笔交易，保持原 0.5% 档（#3448：判不出真两笔就不许拦）。
    """
    ledger = _ledger(db)
    _existing(db, ledger)
    row = _row(ledger.id, amount=1005.01, quantity=667.0)  # 金额差 0.5%、份额差 1.5%

    mark_duplicates(db, 1, [row])

    assert row['is_duplicate'] is False


def test_near_duplicate_consumes_local_row_once(db):
    """本地 1 条、批内 2 条相同：只剔 1 条，第二条放行（宁可少剔，不可错杀）。"""
    ledger = _ledger(db)
    _existing(db, ledger)
    first, second = _row(ledger.id, import_hash='h1'), _row(ledger.id, import_hash='h2')

    mark_duplicates(db, 1, [first, second])

    assert [first['is_duplicate'], second['is_duplicate']] == [True, False]


def test_near_duplicate_is_ledger_scoped(db):
    """别的账本同日同额不算重复（去重作用域仍是 ledger 级，#1065）。"""
    ledger = _ledger(db, name='支付宝')
    other = _ledger(db, name='天天基金')
    _existing(db, other)
    row = _row(ledger.id)

    mark_duplicates(db, 1, [row])

    assert row['is_duplicate'] is False


def test_near_duplicate_requires_same_direction(db):
    """买入不会抵掉卖出。"""
    ledger = _ledger(db)
    _existing(db, ledger)
    row = _row(ledger.id, op_type='sell')

    mark_duplicates(db, 1, [row])

    assert row['is_duplicate'] is False


def test_near_duplicate_respects_confirm_date_window(db):
    """确认日差 2 天超出窗口（T+1 之外不是同一笔）。"""
    ledger = _ledger(db)
    _existing(db, ledger)
    row = _row(ledger.id, confirm_date='2025-09-26', trade_date='2025-09-25')

    mark_duplicates(db, 1, [row])

    assert row['is_duplicate'] is False


def test_hash_hit_still_wins_before_near_scan(db):
    """精确指纹命中的行不再进近似段（同一来源重跑的原有语义不变）。"""
    ledger = _ledger(db)
    _existing(db, ledger, import_hash='same-hash')
    row = _row(ledger.id, import_hash='same-hash')

    mark_duplicates(db, 1, [row])

    assert row['is_duplicate'] is True
    assert row['duplicate_reason'] == 'hash'


def test_drop_confirmed_duplicates_blocks_new_hit(db):
    """落库前复核：预览没标、库里已存在 ⇒ 提交时也要拦住（后端不信任前端）。"""
    ledger = _ledger(db)
    _existing(db, ledger)
    rows = [_row(ledger.id, is_duplicate=False)]

    blocked = drop_confirmed_duplicates(db, 1, rows)

    assert blocked == 1
    assert rows == []


def test_drop_confirmed_duplicates_keeps_user_override(db):
    """用户勾选保留（keep_duplicate）是逃生门，复核不得吃掉这个选择（#1882）。"""
    ledger = _ledger(db)
    _existing(db, ledger)
    rows = [_row(ledger.id, is_duplicate=True, keep_duplicate=True)]

    blocked = drop_confirmed_duplicates(db, 1, rows)

    assert blocked == 0
    assert len(rows) == 1


def test_drop_confirmed_duplicates_leaves_clean_batch_untouched(db):
    """库里没有对应流水时一条都不许动（回归：复核不能变成新的丢数据源）。"""
    ledger = _ledger(db)
    rows = [_row(ledger.id, amount=888.88)]

    blocked = drop_confirmed_duplicates(db, 1, rows)

    assert blocked == 0
    assert len(rows) == 1


def test_tool_thresholds_match_service():
    """清理工具与判重服务必须用同一组阈值。

    两套口径漂移的后果很实际：服务判「重复」把它们标成 is_duplicate，
    清理工具却因为窗口更窄漏掉它，用户看到「标了重复、库里还在」。
    """
    from decimal import Decimal

    from app.services.importer import near_duplicate
    from app.tools import cleanup_ai_import_duplicates as tool

    assert tool.DATE_WINDOW == near_duplicate.DATE_WINDOW
    assert Decimal(str(tool.AMOUNT_TOL)) == near_duplicate.AMOUNT_TOL
    assert Decimal(str(tool.SHARES_TOL)) == near_duplicate.SHARES_TOL
    assert Decimal(str(tool.EXACT_AMOUNT_TOL)) == near_duplicate.EXACT_AMOUNT_TOL
    assert Decimal(str(tool.SHARES_TOL_EXACT)) == near_duplicate.SHARES_TOL_EXACT


def test_trade_date_only_local_flow_is_matchable(db):
    """#3453 同族：本地流水只有 trade_date（渠道导入形态）同样要进近似判重候选。

    此前 SQL 窗口只看 confirm_date（NULL 恒假）⇒ 这类本地流水整批被排除在候选集
    外，Python 侧的 trade_date 兜底根本轮不到执行；同一笔经 MCP / AI 再导入一次
    判不出重复 → 静默双记。import_hash 置空，确保只有近似段能拦住它。
    """
    ledger = _ledger(db)
    txn = _existing(db, ledger, confirm_date=None, trade_date=datetime(2025, 9, 24), import_hash=None)
    row = _row(ledger.id, import_hash=None)

    mark_duplicates(db, 1, [row])

    assert row['is_duplicate'] is True
    assert row['duplicate_reason'] == 'near'
    assert row['duplicate_of']['id'] == txn.id


def test_refresh_preview_duplicates_marks_row_after_code_fill(db):
    """补码后预览判重前移：旧行是 is_duplicate=False，按新字段重判后应标重复。

    2026-12-14 事故：预览阶段 symbol=UNKNOWN 判不出重复、默认勾选；用户补码后
    前端没重判，提交时后台用新代码判出重复静默拦掉 → 成功 0 条。本测试钉住
    「刷新后当场标重复」这个前移行为。
    """
    ledger = _ledger(db)
    _existing(db, ledger)
    # 模拟补码后的预览行：hash_stale=True、旧 hash 是按空 symbol 算的
    row = _row(ledger.id, import_hash='old-stale-hash')
    row['hash_stale'] = True

    marked = refresh_preview_duplicates(db, 1, [row])

    assert len(marked) == 1
    assert row['is_duplicate'] is True
    assert row['duplicate_reason'] == 'near'
    # 指纹按新 symbol 重算后不再是旧值，hash_stale 已消费
    assert row['import_hash'] != 'old-stale-hash'
    assert row['hash_stale'] is False


def test_refresh_preview_duplicates_unmarks_when_code_cleared(db):
    """反向：清码后（symbol 变空）原重复行应被洗回干净，不该继续挂着旧重复标。"""
    ledger = _ledger(db)
    _existing(db, ledger)
    row = _row(ledger.id, symbol='', is_duplicate=True, duplicate_reason='near', hash_stale=True)

    marked = refresh_preview_duplicates(db, 1, [row])

    assert marked == []
    assert row['is_duplicate'] is False


def test_refresh_preview_duplicates_respects_keep_override(db):
    """用户勾保留的逃生门行：重判仍可标记，但不计入「本次新拦截」回执。"""
    ledger = _ledger(db)
    _existing(db, ledger)
    row = _row(ledger.id)
    row['keep_duplicate'] = True

    marked = refresh_preview_duplicates(db, 1, [row])

    # 2026-12-14 关闭逃生门：keep 标被清、行照常判重并计入受影响集合
    assert row['is_duplicate'] is True
    assert len(marked) == 1
    assert 'keep_duplicate' not in row


def test_finalize_preview_marks_dup_when_apply_day_differs_from_confirm_day(db):
    """2026-12-16「预览说新增、导入 0 笔」根因回归。

    天天基金基金流水的申请日 T 与确认日 T+1~T+5 常年不同：预览旧判据按
    trade_date 精确同日认不出库内已有同笔，判「新增」默认勾选；提交闸按
    confirm_date ±1 天认出 → 全拦，用户看到「导入 0 笔」。
    finalize_preview 追加 near 判据后，预览当场就能把它标为重复。
    """
    from app.services.importer.flow_pipeline import finalize_preview

    ledger = _ledger(db)
    # 库内已有：申请日 2025-09-24、确认日 2025-09-24（旧导入）
    txn = _existing(db, ledger, trade_date=datetime(2025, 9, 24), confirm_date=date(2025, 9, 24))
    # 预览行：申请日漂移 2 天（上游 T 记法），确认日相同 → 旧 flow_dedup 按申请日判不出
    row = _row(ledger.id, trade_date='2025-09-22', confirm_date='2025-09-24', import_hash='drifted-hash')

    # 不带 family_id（旧行为）：只有 flow_dedup 精确同日判据，申请日漂移 → 判新增。
    rows_old, counts_old = finalize_preview(
        [_row(ledger.id, trade_date='2025-09-22', confirm_date='2025-09-24', import_hash='drifted-hash')],
        ledger_id=ledger.id,
        opening_date=None,
    )
    assert counts_old['new'] == 1, '旧判据应漏判（对照组，证明新增 near 判据确有必要）'

    # 带 family_id：near 判据前移，申请日漂移的重复行在预览即判出。
    rows, counts = finalize_preview([row], ledger_id=ledger.id, opening_date=None, family_id=1)

    marked = [r for r in rows if r.get('is_duplicate')]
    assert len(marked) == 1, '申请日漂移的重复行应在预览就判出'
    assert marked[0]['duplicate_of']['id'] == txn.id
    assert counts['new'] == 0 and counts['duplicate'] == 1


def test_near_duplicate_matches_conversion_leg_by_shares_when_amount_rewritten(db):
    """转股腿结转后本地金额=账面成本、上游原值=0；金额判据失效，份额与同日同向仍能认出。

    真库实测：SH603327 转入 1591 股（结转后 ¥18,962.51）再同步一次，上游给的是
    amount=0；若判不出，就会在 5055 旁边再长一条 8219 并让下游已实现重算两遍。
    """
    import json

    ledger = _ledger(db, name='同花顺', ledger_type='stock')
    extra = json.dumps({'conversion': {'v': 1, 'role': 'in', 'status': 'applied'}})
    old = _existing(
        db,
        ledger,
        symbol='SH603327',
        txn_type='deposit',
        trade_date=datetime(2026, 1, 26),
        confirm_date=date(2026, 1, 26),
        quantity=15910000,
        amount=1896251,
        extra=extra,
        symbol_norm='EXCHANGE:SH603327',
    )
    row = _row(
        ledger.id,
        symbol='SH603327',
        op_type='deposit',
        trade_date='2026-01-26',
        confirm_date='2026-01-26',
        amount=0.0,
        quantity=1591.0,
        import_hash='sync-conv-in-603327',
    )

    mark_duplicates(db, 1, [row])

    assert row['is_duplicate'] is True
    assert row['duplicate_of']['id'] == old.id
