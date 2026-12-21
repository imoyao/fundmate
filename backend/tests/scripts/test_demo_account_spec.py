# -*- coding: utf-8 -*-
"""演示账户的**纯数据规格**与**重置守卫**回归（不碰真库）。

种子脚本会往真库写 200 万的演示数据，它的安全性全部压在两条静态事实上：

1. `spec` 的目标市值合计必须恰好等于 `TOTAL_TARGET_YUAN`（verify 判据 1 的锚）；
   权重/比例/引用关系任何一处写错，seed 都会在中途炸或造出偏 targets 的数据；
2. `reset` 的删除清单不能重复、不能删家庭 1——这是「一键重置不伤真账」的根。

这两条如果只靠 seed 跑一遍来验证，任何漂移都藏在几百行输出里；这里把它们
钉成独立断言，红了直接指向 spec.py / reset.py 的具体行。
"""

import argparse
import contextlib

import pytest

from scripts.demo import cli, spec
from scripts.demo import reset as reset_mod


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
        """自选三张子表的删除口径：两张按父行 id 挂，`watchlist_alerts` 按 family_id（#3854）。

        规则自 #3854 起不再依赖自选行（可只挂持仓、`item_id` 为 NULL），
        按 `item_id` 删会漏掉这些行 —— 演示家庭重置后它们会留在库里。
        """
        by_table = dict(reset_mod._WATCHLIST_CHILD_SQL)
        assert by_table['watchlist_item_tags'].startswith('item_id'), '按父行 id 挂'
        assert by_table['watchlist_item_group'].startswith('item_id'), '按父行 id 挂'
        assert by_table['watchlist_alerts'] == 'family_id = :f', '提醒规则按家庭删（item_id 可能为 NULL）'

    def test_reset_keeps_account_and_user_traces(self):
        """账目重置绝不能碰身份 / 权益 / 用户留痕。

        演示账户是**真实账户**（用户会在里面聊出会话、被记住偏好、改昵称），
        删了 users 行再重建等于换一个人：id 变、`VITE_DEMO_USER_ID` 失效、
        历史会话永远读不回来。要整户铲掉只能走 `reset --purge`。
        """
        forbidden = {'users', 'families', 'agent_session', 'agent_memory', 'user_preferences'} | set(
            reset_mod.KEPT_ON_RESET
        )
        overlap = forbidden & set(reset_mod.BUSINESS_TABLES)
        assert not overlap, f'账目重置清单里混入了账户级表：{sorted(overlap)}'

    def test_business_and_kept_tables_partition_family_tables(self):
        """两张清单必须严丝合缝：漏一张留孤儿行，多一张删掉账户属性。"""
        business, kept = set(reset_mod.BUSINESS_TABLES), set(reset_mod.KEPT_ON_RESET)
        assert not business & kept, f'同一张表同时出现在两份清单：{sorted(business & kept)}'
        assert business | kept == set(reset_mod.FAMILY_TABLES), '账目表 + 保留表 != 全部 family 表'

    def test_describe_tables_purge_no_duplicates(self):
        tables = reset_mod.describe_tables(purge=True)
        assert len(tables) == len(set(tables)), 'purge 清单有重复表名'
        assert set(reset_mod.USER_TABLES) <= set(tables), 'purge 必须包含用户留痕表'


class TestResetCommand:
    """`reset` 只有一个对外语义：**回到初始状态**（清 + 播），不是「留下一个空账户」。

    旧实现清完就返回，用户拿到空账户还得自己想起来再跑一次 seed；这条行为
    没有判据咬住，改回去谁也不会发现。这里用替身钉住调用形状（不碰真库）。
    """

    @staticmethod
    def _args(**overrides):
        base = {'purge': False, 'yes': True, 'no_http': True}
        base.update(overrides)
        return argparse.Namespace(**base)

    def test_default_path_replays_after_clearing(self, monkeypatch):
        seen = {}

        def record(**kwargs):
            seen['seed'] = kwargs
            return 0

        monkeypatch.setattr(cli, '_open_db', lambda: contextlib.nullcontext(object()))
        monkeypatch.setattr(cli, '_run_seed', record)
        monkeypatch.setattr(cli.reset_mod, 'reset', _unexpected_clear)

        assert cli._cmd_reset(self._args()) == 0
        assert seen['seed'] == {'no_http': True}, '重置必须走重播编排，否则留下的只是空账户'

    def test_purge_deletes_without_replay(self, monkeypatch):
        monkeypatch.setattr(cli, '_open_db', lambda: contextlib.nullcontext(object()))
        monkeypatch.setattr(cli, '_run_seed', _unexpected_replay)
        monkeypatch.setattr(cli.reset_mod, 'reset', lambda db, purge=False: {'users': 1} if purge else {})

        assert cli._cmd_reset(self._args(purge=True)) == 0

    def test_without_yes_touches_nothing(self, monkeypatch):
        monkeypatch.setattr(cli, '_open_db', _unexpected_open)
        monkeypatch.setattr(cli, '_run_seed', _unexpected_replay)
        monkeypatch.setattr(cli.reset_mod, 'reset', _unexpected_clear)

        assert cli._cmd_reset(self._args(yes=False)) == 1
        assert cli._cmd_reset(self._args(yes=False, purge=True)) == 1


def _unexpected_clear(*_args, **_kwargs):
    raise AssertionError('reset 默认路径不应单独清空：清空必须由 seed.seed() 内部完成，清完即播')


def _unexpected_replay(*_args, **_kwargs):
    raise AssertionError('--purge 只删除，不应触发重播')


def _unexpected_open(*_args, **_kwargs):
    raise AssertionError('未加 --yes 不应打开数据库')
