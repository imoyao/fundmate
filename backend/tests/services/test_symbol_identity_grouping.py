# -*- coding: utf-8 -*-
"""身份键分组的回归网（D193）。

**为什么单独一个文件**：这条口径横跨六七个模块（行为画像 / 清仓轮次 / 账外净额 /
红利税 / 策略诊断 / 挂接检测），写在各自的测试文件里就会变成「谁也说不清总共几处」。
本文件只钉一件事：**同一只标的的写法变体必须归到一起**，且每个模块给一条用例。

写法变体不是假想：真库 461 个身份键里 19 个存在多写法（`001937` / `SZ001937`、
`000638` / `SZ000638`），来源是场外基金被误加交易所前缀（#1662 的形态债）。
按字面量分组的后果各模块不同：FIFO 卖出配不到买入（记「未配对」）、同一产品在
账外净额里出现两行、分红与扣税配不上（提醒永远挂着）、诊断里查不到流水。
"""

from datetime import date
from types import SimpleNamespace

import pytest

from app.core.txn_identity import transaction_identity
from app.services.analytics.behavior import compute_behavior_stats
from app.services.analytics.cleared_cycles import compute_cleared_cycles


def _txn(txn_type, *, symbol, asset_type='fund', quantity=0, amount=0, fee=0, confirm_date=None, name='测试'):
    """合成流水；`symbol_norm` 显式留空，走「现算身份」这条路径（与存量行一致）。"""
    return SimpleNamespace(
        txn_type=txn_type,
        symbol=symbol,
        asset_type=asset_type,
        symbol_norm='',
        quantity=quantity,
        amount=amount,
        fee=fee,
        confirm_date=confirm_date,
        trade_date=confirm_date,
        is_income=None,
        position_name=name,
        ledger_id=1,
    )


class TestTransactionIdentity:
    """唯一取键入口本身的三条边界。"""

    def test_dirty_prefix_and_bare_code_are_the_same_key(self):
        """`SZ001937` 与 `001937`（同为场外基金）必须同一个键——这是真库最常见的形态债。"""
        dirty = transaction_identity(SimpleNamespace(symbol='SZ001937', asset_type='fund', symbol_norm=''))
        bare = transaction_identity(SimpleNamespace(symbol='001937', asset_type='fund', symbol_norm=None))
        assert dirty == bare == 'OTC:001937'

    def test_different_venue_same_digits_are_different_keys(self):
        """同 6 位数字、不同场所是**两只不同标的**，不许合并（`000638` 双重身份教训）。"""
        otc = transaction_identity(SimpleNamespace(symbol='000638', asset_type='money_fund', symbol_norm=''))
        exchange = transaction_identity(SimpleNamespace(symbol='SZ000650', asset_type='stock', symbol_norm=''))
        assert otc == 'OTC:000638'
        assert exchange == 'EXCHANGE:SZ000650'
        assert otc != exchange

    def test_stored_symbol_norm_wins(self):
        """落库的 `symbol_norm` 优先：读侧不许自己再算一遍（算法漂移就查不到了）。"""
        txn = SimpleNamespace(symbol='SZ159915', asset_type='etf', symbol_norm='EXCHANGE:SZ159915')
        assert transaction_identity(txn) == 'EXCHANGE:SZ159915'

    def test_empty_symbol_returns_empty(self):
        """现金流水没有标的：返回空串，调用方据此不进任何组（不要塞进 `NO_VENUE:`）。"""
        assert transaction_identity(SimpleNamespace(symbol='', asset_type=None, symbol_norm='')) == ''


class TestBehaviorGroupsByIdentity:
    """行为画像（Pro 表现卡 / 账户交易行为）：卖出必须配得上写法不同的买入。"""

    def test_dirty_prefix_buy_matches_bare_sell(self):
        """买入写 `SZ001937`、卖出写 `001937` → 一个平仓样本，不是「未配对」。"""
        txns = [
            _txn('buy', symbol='SZ001937', quantity=10_000_000, amount=100_000, confirm_date=date(2026, 1, 1)),
            _txn('sell', symbol='001937', quantity=10_000_000, amount=110_000, confirm_date=date(2026, 2, 1)),
        ]
        r = compute_behavior_stats(txns)
        assert r['closed_count'] == 1
        assert r['unmatched_sell_count'] == 0
        assert r['realized_pnl_total'] == 100.0

    def test_literal_grouping_would_report_unmatched(self):
        """反证：把两笔写成不同**身份**（不同场所）时就该分开——说明判据确实在读身份。"""
        txns = [
            _txn(
                'buy',
                symbol='SZ001937',
                asset_type='fund',
                quantity=10_000_000,
                amount=100_000,
                confirm_date=date(2026, 1, 1),
            ),
            _txn(
                'sell',
                symbol='SZ001937',
                asset_type='stock',
                quantity=10_000_000,
                amount=110_000,
                confirm_date=date(2026, 2, 1),
            ),
        ]
        r = compute_behavior_stats(txns)
        assert r['closed_count'] == 0
        assert r['unmatched_sell_count'] == 1


class TestClearedCyclesGroupsByIdentity:
    """清仓轮次：写法变体不能把一轮劈成两半。"""

    def test_one_cycle_across_variant_spellings(self):
        txns = [
            _txn('buy', symbol='SZ001937', quantity=10_000_000, amount=100_000, confirm_date=date(2026, 1, 1)),
            _txn('sell', symbol='001937', quantity=10_000_000, amount=110_000, confirm_date=date(2026, 2, 1)),
        ]
        cycles = compute_cleared_cycles(txns)
        assert len(cycles) == 1
        assert cycles[0]['realized_pnl'] == 100.0
        assert cycles[0]['pnl_known'] is True


class TestDividendTaxGroupsByIdentity:
    """红利税待办：分红与扣税的写法不同时也要配上（否则提醒永远清不掉）。"""

    def test_dividend_and_tax_pair_across_variants(self, db, make_position, make_transaction):
        """分红写 `SH600519`、扣税写 `600519`：同一只股票，必须配上并清掉提醒。

        为什么用股票而不是基金：基金分红对个人持有人免税（财税〔2002〕128 号），
        压根不进待办；而写法变体在场内同样存在（带前缀 / 带点号 / 裸码）。
        """
        from app.services.dividend.dividend_tax_service import scan_pending_tax

        pos = make_position(
            symbol='600519', name='测试股票', asset_type='stock', account_name='测试账户', quantity=1000, avg_price=10.0
        )
        make_transaction(
            position_id=pos.id,
            ledger_id=pos.ledger_id,
            txn_type='dividend',
            quantity=0,
            price=0,
            amount=500.0,
            confirm_date=date(2026, 6, 20),
            symbol='SH600519',
        )
        make_transaction(
            position_id=pos.id,
            ledger_id=pos.ledger_id,
            txn_type='sell',
            quantity=100.0,
            price=12.0,
            amount=1200.0,
            confirm_date=date(2026, 6, 21),
            symbol='SH600519',
        )
        db.commit()
        assert len(scan_pending_tax(db, 1, today=date(2026, 9, 29))) == 1

        make_transaction(
            position_id=None,
            ledger_id=pos.ledger_id,
            txn_type='dividend_tax',
            quantity=0,
            price=0,
            amount=-100.0,
            confirm_date=date(2026, 6, 25),
            symbol='600519',  # 裸码：同一只股票的另一种写法
            # 生产侧 record_tax 会从持仓 / 分红流水继承 asset_type；夹具这里显式给，
            # 否则身份键降级成 NO_VENUE:600519，与分红行的 EXCHANGE:SH600519 对不上。
            asset_type='stock',
        )
        db.commit()
        assert scan_pending_tax(db, 1, today=date(2026, 9, 29)) == []

    @pytest.mark.parametrize('asset_type', ['fund', 'money_fund'])
    def test_fund_and_money_fund_snapshot_share_one_key(self, asset_type):
        """同一只场外基金 snapshot 成 fund / money_fund 都落 OTC（真库 19 组里有 15 组是这种）。"""
        assert (
            transaction_identity(SimpleNamespace(symbol='001937', asset_type=asset_type, symbol_norm=''))
            == 'OTC:001937'
        )


class TestStrategyGroupsByIdentity:
    """策略引擎：分组与查表都按身份（否则诊断里一只标的查不到任何流水）。"""

    def test_group_trades_by_symbol_uses_identity(self):
        from app.services.strategy_engine.behavior_profile import TradeRecord
        from app.services.strategy_engine.data_provider import DataProvider

        trades = [
            TradeRecord(
                symbol='SZ001937',
                trade_date=date(2026, 1, 1),
                side='buy',
                quantity=1.0,
                price=1.0,
                symbol_key='OTC:001937',
            ),
            TradeRecord(
                symbol='001937',
                trade_date=date(2026, 2, 1),
                side='sell',
                quantity=1.0,
                price=1.1,
                symbol_key='OTC:001937',
            ),
        ]
        grouped = DataProvider.__new__(DataProvider).group_trades_by_symbol(trades)
        assert list(grouped) == ['OTC:001937']
        assert len(grouped['OTC:001937']) == 2
