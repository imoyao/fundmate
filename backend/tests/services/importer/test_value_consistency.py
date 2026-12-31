# -*- coding: utf-8 -*-
"""导入期三值自洽校验（``importer/value_consistency``）。

用例全部取自真实数据：天天基金「确认净值」列只到 2 位，而同一行的确认份额是官方值，
故 ``金额 ÷ 份额`` 能反推出更精确的成交净值（014330 是 0.9316 而非 0.9300）。
这类偏差必须在容差内被提精度，而真正的列错位 / 认错数字必须被拦成告警。
"""

from decimal import Decimal

from app.services.common.import_records import StandardTransactionRecord
from app.services.importer.value_consistency import (
    implied_nav,
    reconcile_amount_share_nav,
    tolerance_ratio,
)


def _rec(**kw) -> StandardTransactionRecord:
    base = dict(
        confirm_date=None,
        asset_type='fund',
        symbol='014330',
        name='国联优势产业混合C',
        business_type='buy',
        amount=Decimal('40.88'),
        account_name='天天基金',
        shares=Decimal('43.8800'),
        nav=Decimal('0.9300'),
        source='standard_fund',
    )
    base.update(kw)
    return StandardTransactionRecord(**base)


def test_two_decimal_nav_is_refined_by_implied_value():
    """源列 2 位净值（0.9300）在容差内，用反推值 0.9316 提精度。

    真实行：确认金额 40.88、份额 43.88 ⇒ 0.9316，官方 4 位净值正是 0.9316。
    这条偏差会一路渗进 avg_price（成本被低估），必须修。
    """
    rec = _rec()

    assert reconcile_amount_share_nav([rec]) == 0
    assert rec.nav == Decimal('0.9316')
    assert rec.nav_basis == 'implied'
    # #3565 溯源：nav_source 记下被覆盖前的源列 2 位原值
    assert rec.nav_source == Decimal('0.9300')
    assert rec.nav_warning == ''


def test_high_priced_fund_refined_within_tighter_tolerance():
    """净值越大，2 位截断的相对误差越小，容差随之收紧——同一套判据不能一刀切。"""
    rec = _rec(symbol='016600', amount=Decimal('10.88'), shares=Decimal('3.6400'), nav=Decimal('2.9900'))

    assert reconcile_amount_share_nav([rec]) == 0
    assert rec.nav == Decimal('2.9890')

    # 2.99 元的容差约为 0.37%，远小于 0.93 元的 1.12%
    assert tolerance_ratio(Decimal('2.99'), Decimal('3.64')) < tolerance_ratio(Decimal('0.93'), Decimal('43.88'))


def test_real_contradiction_keeps_nav_and_warns():
    """三值真矛盾：金额 100 元 ÷ 10 份 = 10 元/份，与净值 1.00 差 9 倍。

    这类偏差是列错位或认错数字，**不许**静默覆盖；保留源列值并留提示交用户核对。
    """
    rec = _rec(amount=Decimal('100.00'), shares=Decimal('10.0000'), nav=Decimal('1.0000'))

    assert reconcile_amount_share_nav([rec]) == 1
    assert rec.nav == Decimal('1.0000')  # 没被改
    assert rec.nav_basis == ''
    assert '请核对' in rec.nav_warning
    # 偏差以反推值为基准：|10 - 1| / 10 = 90%
    assert '90.00%' in rec.nav_warning


def test_missing_nav_is_filled_from_amount_and_shares():
    """净值列缺失但金额、份额齐全时，反推值是唯一可用的净值来源。"""
    rec = _rec(nav=None)

    assert reconcile_amount_share_nav([rec]) == 0
    assert rec.nav == Decimal('0.9316')
    assert rec.nav_basis == 'implied'
    # nav 原本缺失 ⇒ 没有「被覆盖的源值」，nav_source 保持 None
    assert rec.nav_source is None


def test_nav_source_stays_none_when_source_nav_already_accurate():
    """源列净值已经等于反推值（4 位对齐）时不改写，nav_source 保持 None。"""
    rec = _rec(nav=Decimal('0.9316'))

    assert reconcile_amount_share_nav([rec]) == 0
    assert rec.nav == Decimal('0.9316')
    assert rec.nav_basis == ''
    assert rec.nav_source is None


def test_calculated_shares_are_skipped():
    """is_calculated 的份额本就是 amount÷nav 算出来的，反推只是恒等式，跳过。"""
    rec = _rec(is_calculated=True, nav=Decimal('0.9300'))

    assert reconcile_amount_share_nav([rec]) == 0
    assert rec.nav == Decimal('0.9300')
    assert rec.nav_basis == ''


def test_zero_shares_or_amount_is_skipped():
    """份额为 0（货基收益行、红利再投）或金额为 0 时没有校验条件。"""
    zero_shares = _rec(shares=Decimal('0'), nav=Decimal('1.0000'))
    zero_amount = _rec(amount=Decimal('0'), nav=Decimal('0.9300'))

    assert reconcile_amount_share_nav([zero_shares, zero_amount]) == 0
    assert zero_shares.nav == Decimal('1.0000')
    assert zero_amount.nav == Decimal('0.9300')


def test_money_fund_nav_one_is_untouched():
    """货基净值恒 1，反推恒得 1.0000，不该被改写也不该告警。"""
    rec = _rec(asset_type='money_fund', amount=Decimal('100.00'), shares=Decimal('100.0000'), nav=Decimal('1.0000'))

    assert reconcile_amount_share_nav([rec]) == 0
    assert rec.nav == Decimal('1.0000')
    assert rec.nav_basis == ''


def test_sell_with_fee_deduction_stays_within_tolerance():
    """卖出回款是净额（已扣赎回费），偏差仍远小于容差，不该误报。

    真实行：011341 卖出 4.95 元 / 5.06 份 = 0.9783，源列净值 0.98。
    """
    rec = _rec(
        symbol='011341', business_type='sell', amount=Decimal('4.95'), shares=Decimal('5.0600'), nav=Decimal('0.9800')
    )

    assert reconcile_amount_share_nav([rec]) == 0
    assert rec.nav_warning == ''
    assert rec.nav_basis == 'implied'


def test_error_rows_are_skipped():
    """解析失败的行不参与校验：它的字段本来就不可信。"""
    rec = _rec(error='金额格式错误')

    assert reconcile_amount_share_nav([rec]) == 0
    assert rec.nav == Decimal('0.9300')


def test_implied_nav_returns_none_without_both_legs():
    assert implied_nav(None, Decimal('10')) is None
    assert implied_nav(Decimal('10'), None) is None
    assert implied_nav(Decimal('0'), Decimal('10')) is None
    assert implied_nav(Decimal('10'), Decimal('0')) is None
