# -*- coding: utf-8 -*-
"""演示账户的**纯数据规格**与**重置守卫**回归（不碰真库）。

种子脚本会往真库写 200 万的演示数据，它的安全性全部压在两条静态事实上：

1. `spec` 的目标市值合计必须恰好等于 `TOTAL_TARGET_YUAN`（verify 判据 1 的锚）；
   权重/比例/引用关系任何一处写错，seed 都会在中途炸或造出偏 targets 的数据；
2. `reset` 的删除清单不能重复、不能删家庭 1——这是「一键重置不伤真账」的根。

这两条如果只靠 seed 跑一遍来验证，任何漂移都藏在几百行输出里；这里把它们
钉成独立断言，红了直接指向 spec.py / reset.py 的具体行。
"""

import pytest

from scripts.demo import reset as reset_mod
from scripts.demo import spec


class TestSpecInvariants:
    def test_target_total_equals_constant(self):
        """verify 判据 1（±2%）的锚就是 expected_total()：漂了它就失去意义。"""
        assert spec.expected_total() == spec.TOTAL_TARGET_YUAN

    def test_symbols_unique(self):
        symbols = [item.symbol for item in spec.INSTRUMENTS]
        assert len(symbols) == len(set(symbols)), 'INSTRUMENTS 里有重复标的'

    def test_buy_weights_sum_to_one(self):
        for item in spec.INSTRUMENTS:
            if not item.buys:
                continue
            total = sum(weight for _, weight in item.buys)
            assert abs(total - 1.0) < 1e-9, f'{item.symbol} 的 buys 权重和为 {total}，不等于 1'

    def test_sell_fraction_in_range(self):
        for item in spec.INSTRUMENTS:
            if item.sell is None:
                continue
            _, fraction = item.sell
            assert 0 < fraction < 1, f'{item.symbol} 的卖出比例 {fraction} 越界'

    def test_conversion_target_exists(self):
        symbols = {item.symbol for item in spec.INSTRUMENTS}
        for item in spec.INSTRUMENTS:
            if item.conversion is None:
                continue
            assert item.conversion['to_symbol'] in symbols, (
                f'{item.symbol} 转换目标 {item.conversion["to_symbol"]} 不在 INSTRUMENTS 里'
            )
            assert 0 < item.conversion['out_fraction'] < 1

    def test_accounts_and_portfolios_referenced(self):
        account_keys = {account.key for account in spec.ACCOUNTS}
        portfolio_keys = {portfolio.key for portfolio in spec.PORTFOLIOS}
        for item in spec.INSTRUMENTS:
            assert item.account in account_keys, f'{item.symbol} 引用了不存在的账户 {item.account}'
        for account in spec.ACCOUNTS:
            assert account.portfolio in portfolio_keys, f'{account.key} 引用了不存在的组合 {account.portfolio}'

    def test_balance_mode_no_share_semantics_ops(self):
        """balance 品类（理财/投顾/活期）没有份额语义：卖出/分红/转换都不该配。"""
        for item in spec.INSTRUMENTS:
            if item.mode != 'balance':
                continue
            assert item.sell is None, f'{item.symbol} 是 balance 模式却配了卖出'
            assert item.dividend is None, f'{item.symbol} 是 balance 模式却配了分红'
            assert item.conversion is None, f'{item.symbol} 是 balance 模式却配了转换'

    def test_target_allocations_reference_instruments(self):
        symbols = {item.symbol for item in spec.INSTRUMENTS}
        for symbol, _weight, _label in spec.TARGET_ALLOCATIONS:
            assert symbol in symbols, f'目标配比引用了不存在的标的 {symbol}'

    def test_recon_orphan_not_a_holding(self):
        """孤儿流水样本绝不能与真实持仓同码：同码就不是孤儿，pending 判据会假绿。"""
        symbols = {item.symbol for item in spec.INSTRUMENTS}
        assert spec.RECON_ORPHAN['symbol'] not in symbols


class TestResetGuards:
    def test_family_tables_no_duplicates(self):
        assert len(reset_mod.FAMILY_TABLES) == len(set(reset_mod.FAMILY_TABLES))

    def test_describe_tables_no_duplicates(self):
        tables = reset_mod.describe_tables()
        assert len(tables) == len(set(tables)), 'describe_tables 输出有重复表名'

    def test_refuse_family_1(self):
        with pytest.raises(SystemExit):
            reset_mod.assert_deletable(1)

    def test_allow_demo_family_id(self):
        reset_mod.assert_deletable(2)  # 不抛即通过

    def test_core_tables_present(self):
        """漏掉任何一张 family 表都会留下孤儿行：钉住最容易被漏的几张。"""
        required = {
            'positions',
            'transactions',
            'ledgers',
            'assets',
            'portfolios',
            'watchlist',
            'recurring_plans',
            'target_allocations',
            'asset_snapshots',
            'pnl_daily_snapshots',
        }
        missing = required - set(reset_mod.FAMILY_TABLES)
        assert not missing, f'重置清单缺表：{sorted(missing)}'

    def test_watchlist_child_columns(self):
        for _name, column in reset_mod._WATCHLIST_CHILD_SQL:
            assert column == 'item_id', '自选子表必须按 item_id 挂父行'
