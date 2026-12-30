# -*- coding: utf-8 -*-
"""_validate_buy_inputs 的申购段分支（2026-11-08）。

背景：5 只 2023 年转债中签以申购码（如 SZ072998）进 commit，别名解析失败后
被代码段规则判成 stock，套上「100 股一手」报错——数量规则不是问题所在，
错误必须指到真正的动作（补全上市代码）上。
"""

from datetime import date

import pytest

from app.services.position.position_buy_command import _validate_buy_inputs


def test_subscription_code_lot_failure_names_the_real_problem():
    """申购段代码 + 套错 stock 规则 → 报「未解析上市代码」，不是「一手起买」。"""
    with pytest.raises(ValueError, match='申购码 SZ072998 未能解析上市代码'):
        _validate_buy_inputs(
            {'symbol': 'SZ072998', 'market': 'SZ'},
            'stock',
            'SZ072998',
            10,
            100.0,
            1000.0,
        )


def test_normal_stock_lot_failure_keeps_original_message():
    """普通股票碎股买入仍是原来的「一手起买」措辞（回归保障）。"""
    with pytest.raises(ValueError, match='一手起买'):
        _validate_buy_inputs(
            {'symbol': 'SZ000001', 'market': 'SZ'},
            'stock',
            'SZ000001',
            50,
            10.0,
            500.0,
        )


def test_nav_basis_skips_lot_check_for_lof_subscription():
    """场内 LOF 申购（净值口径）的 390 份碎股不该被整手拦（2026-12-04）。

    真实场景：SZ161715 场外/场内申购确认净值 2.561，份额 390 份 —— 份额由
    「金额 ÷ 净值」决定，本来就不是按手申报出来的。整手是「申报」规则（D139）。
    """
    _validate_buy_inputs(
        {'symbol': 'SZ161715', 'market': 'SZ', 'op_type': 'buy', 'price_basis': 'nav'},
        'etf',
        'SZ161715',
        390,
        2.561,
        998.79,
    )


def test_market_basis_same_quantity_still_blocked():
    """同一笔若声明为撮合价口径，整手照拦——证明上一条不是「关掉了整手校验」。"""
    with pytest.raises(ValueError, match='整数倍'):
        _validate_buy_inputs(
            {'symbol': 'SZ161715', 'market': 'SZ', 'op_type': 'buy'},
            'etf',
            'SZ161715',
            390,
            2.561,
            998.79,
        )


def test_deposit_defaults_to_cost_basis_and_skips_lot_check():
    """股份划转（deposit）缺省按成本结转，1591 股碎股不再被「一手起买」拦。

    对应 D139 的真实失败行：SH603327 转托管转入 1591 股。
    """
    _validate_buy_inputs(
        {'symbol': 'SH603327', 'market': 'SH', 'op_type': 'deposit'},
        'stock',
        'SH603327',
        1591,
        10.0,
        15910.0,
    )


def test_bond_ten_lots_pass_validation():
    """可转债 10 张（1 手）本来就合法——中签行的正确形态是解析成 12x 段走这里。"""
    _validate_buy_inputs(
        {'symbol': 'SZ127078', 'market': 'SZ'},
        'bond',
        'SZ127078',
        10,
        100.0,
        1000.0,
    )


def test_star_market_rule_survives_exchange_prefix():
    """库内 symbol 带交易所前缀时，科创板仍是 200 股起、步长 1 股。

    2026-11-30 真机：590 股科创买入被判「须为 100 股/张的整数倍」——`_get_rule` 直接
    对 ``SH688223`` 做 ``startswith('688')``，带前缀时永远是假命题，规则静默降级成主板。
    """
    _validate_buy_inputs(
        {'symbol': 'SH688223', 'market': 'CN_A'},
        'stock',
        'SH688223',
        590,
        5.8,
        3422.0,
    )


def test_beijing_rule_uses_step_one_with_prefix():
    """北交所（BJ830799）100 股起、步长 1 股：150 股合法；主板同样是 150 股则非法。"""
    _validate_buy_inputs(
        {'symbol': 'BJ830799', 'market': 'CN_A'},
        'stock',
        'BJ830799',
        150,
        10.0,
        1500.0,
    )
    with pytest.raises(ValueError, match='整数倍'):
        _validate_buy_inputs(
            {'symbol': 'SH600001', 'market': 'CN_A'},
            'stock',
            'SH600001',
            150,
            10.0,
            1500.0,
        )


def test_maturity_date_allowed_for_reverse_repo_and_bank_wealth():
    """到期日只对「有到期语义」的品类开放（#931 / D121）。

    银行理财那条是重点：它是 balance 品类，而 `_validate_buy_inputs` 在 balance
    分支里**提前 return** —— 校验若写在那之后，理财自己反而校验不到。
    """
    _validate_buy_inputs(
        {'symbol': 'Z7001234ABCD', 'maturity_date': date(2027, 1, 15)},
        'bank_wealth',
        'Z7001234ABCD',
        0,
        0,
        100000.0,
        is_balance=True,
    )
    _validate_buy_inputs(
        {'symbol': 'SH204001', 'market': 'SH', 'maturity_date': date(2026, 12, 1), 'skip_lot_check': True},
        'reverse_repo',
        'SH204001',
        100,
        100.0,
        10000.0,
    )


def test_maturity_date_rejected_for_other_asset_types():
    """基金/股票没有到期日：传进来是上游接错字段，fail closed 而不是静默丢弃。"""
    with pytest.raises(ValueError, match='到期日仅适用于逆回购与银行理财'):
        _validate_buy_inputs(
            {'symbol': '110011', 'maturity_date': date(2027, 1, 1)},
            'fund',
            '110011',
            100,
            1.5,
            150.0,
        )
