# -*- coding: utf-8 -*-
# Author : imoyao
# Date : 2026/8/14
# File : test_summary_money_fund.py
"""孤儿货基/逆回购流水净额并入总资产 / 账户汇总的聚合测试。

背景：position_service 对 money_fund / reverse_repo 只建孤立流水
（position_id=None、entry_status='orphan'、amount=净额分），不建 positions。
本测试验证四处聚合（get_summary_data / get_sankey_data / get_account_groups /
get_overview_stats）把孤儿流水净额正确并入，且与 positions/assets 并存不重复计数。
"""

from datetime import date

from app.domains.ledgers.models import Ledger
from app.services.analytics.sankey_service import get_sankey_data
from app.services.ledger.ledger_service import LedgerService
from app.services.summary_service import get_account_groups, get_summary_data


def _make_orphan_txn(make_transaction, ledger_id, txn_type, amount_yuan):
    """创建一条孤儿货基流水（position_id=None、entry_status='orphan'、asset_type='money_fund'）。

    amount_yuan 为元，make_transaction fixture 会自动转分落库。
    """
    return make_transaction(
        None,
        ledger_id,
        txn_type=txn_type,
        amount=amount_yuan,
        asset_type='money_fund',
        entry_status='orphan',
    )


def _make_bank_ledger(db, name='招商银行'):
    ledger = Ledger(name=name, ledger_type='bank')
    db.add(ledger)
    db.commit()
    return ledger


class TestSummaryDataOrphanNet:
    """get_summary_data：孤儿净额并入总资产"""

    def test_positive_net_included_in_total_assets(self, db, make_transaction):
        """正净额（买入/存入）孤儿流水并入总资产"""
        _make_orphan_txn(make_transaction, None, 'buy', 100)  # 100 元
        _make_orphan_txn(make_transaction, None, 'buy', 50)  # 50 元
        data = get_summary_data(db, 1)
        assert data['total_assets_cny'] == 150.0
        assert data['net_assets_cny'] == 150.0
        assert data['total_liabilities_cny'] == 0.0

    def test_negative_net_reduces_assets(self, db, make_transaction):
        """卖出/取现负净额按负数处理（归入资产负值，不特殊处理）"""
        _make_orphan_txn(make_transaction, None, 'buy', 100)  # 买入 100 元
        _make_orphan_txn(make_transaction, None, 'sell', 300)  # 卖出 300 元
        data = get_summary_data(db, 1)
        assert data['total_assets_cny'] == -200.0
        assert data['net_assets_cny'] == -200.0

    def test_withdraw_negative(self, db, make_transaction):
        """取现类型同样按负向计入"""
        _make_orphan_txn(make_transaction, None, 'deposit', 100)
        _make_orphan_txn(make_transaction, None, 'withdraw', 40)
        data = get_summary_data(db, 1)
        assert data['total_assets_cny'] == 60.0

    def test_orphan_net_combined_with_positions_and_assets(self, db, make_position, make_asset, make_transaction):
        """与 positions/assets 并存，孤儿净额只计一次，不重复计数"""
        make_position(symbol='S1', name='股1', quantity=100, avg_price=10.0, current_price=12.0)
        make_asset(major_category='cash', name='活期', amount=500)
        _make_orphan_txn(make_transaction, None, 'buy', 100)
        data = get_summary_data(db, 1)
        # 持仓 1200 + 资产 500 + 孤儿净额 100 = 1800
        assert data['total_assets_cny'] == 1800.0

    def test_non_orphan_money_fund_position_not_double_counted(self, db, make_transaction, make_position):
        """有持仓的货基（positions 表）不走孤儿口径，只按持仓市值计一次"""
        make_position(
            symbol='MF001', name='货基', quantity=1000, avg_price=1.0, current_price=1.0, asset_type='money_fund'
        )
        _make_orphan_txn(make_transaction, None, 'buy', 100)
        data = get_summary_data(db, 1)
        # 持仓市值 1000 + 孤儿净额 100 = 1100
        assert data['total_assets_cny'] == 1100.0


class TestAccountGroupsOrphanNet:
    """get_account_groups：孤儿净额按 ledger_id 归组"""

    def test_grouped_by_ledger_name(self, db, make_transaction):
        """有 ledger 的孤儿净额归入对应账户名分组"""
        ledger = _make_bank_ledger(db)
        _make_orphan_txn(make_transaction, ledger.id, 'buy', 100)
        _make_orphan_txn(make_transaction, ledger.id, 'buy', 50)
        groups = get_account_groups(db, 1)
        assert len(groups) == 1
        assert groups[0]['name'] == '招商银行'
        assert groups[0]['total'] == 150.0
        assert groups[0]['count'] == 1  # 同一 ledger 聚合成一组

    def test_no_ledger_goes_to_orphan_group(self, db, make_transaction):
        """无 ledger 的孤儿净额归「游离」分组"""
        _make_orphan_txn(make_transaction, None, 'buy', 100)
        groups = get_account_groups(db, 1)
        assert len(groups) == 1
        assert groups[0]['name'] == '游离'
        assert groups[0]['total'] == 100.0

    def test_merged_with_positions_and_assets_same_ledger(self, db, make_position, make_asset, make_transaction):
        """同一账户下 positions/assets/孤儿净额合并，不重复计数"""
        ledger = _make_bank_ledger(db)
        make_position(
            symbol='S1',
            name='股1',
            ledger_id=ledger.id,
            account_name='招商银行',
            quantity=100,
            avg_price=10.0,
            current_price=12.0,
        )
        make_asset(major_category='cash', name='活期', amount=500, ledger_id=ledger.id, account_name='招商银行')
        _make_orphan_txn(make_transaction, ledger.id, 'buy', 100)
        groups = get_account_groups(db, 1)
        assert len(groups) == 1
        assert groups[0]['name'] == '招商银行'
        assert groups[0]['total'] == 1200.0 + 500.0 + 100.0
        assert groups[0]['count'] == 3


class TestSankeyOrphanNet:
    """get_sankey_data：孤儿净额归入「流动资金/cash」大类"""

    def test_orphan_net_in_cash_category(self, db, make_transaction):
        """正净额孤儿流水 → 流动资金大类 → 货基/逆回购净额明细（D94：大类→明细两级）"""
        _make_orphan_txn(make_transaction, None, 'buy', 100)
        data = get_sankey_data(db, 1)
        node_names = {n['name'] for n in data['nodes']}
        assert '流动资金' in node_names
        # D94：总资产 → 流动资金（大类汇总）
        center_to_cash = [lnk for lnk in data['links'] if lnk['source'] == '总资产' and lnk['target'] == '流动资金']
        assert len(center_to_cash) == 1
        assert center_to_cash[0]['value'] == 100.0
        # D94：流动资金 → 货基/逆回购净额（明细）
        cash_to_detail = [
            lnk for lnk in data['links'] if lnk['source'] == '流动资金' and lnk['target'] == '货基/逆回购净额'
        ]
        assert len(cash_to_detail) == 1
        assert cash_to_detail[0]['value'] == 100.0

    def test_negative_net_not_shown_as_positive_link(self, db, make_transaction):
        """负净额不产生正向流动资金连线（按负数处理，不特殊生成负债）"""
        _make_orphan_txn(make_transaction, None, 'buy', 100)
        _make_orphan_txn(make_transaction, None, 'sell', 300)
        data = get_sankey_data(db, 1)
        # 总资产为负，无任何正向连线（符合既有负资产行为，不特殊处理）
        assert all(lnk['value'] > 0 for lnk in data['links'])

    def test_orphan_merged_with_assets_cash_category(self, db, make_asset, make_transaction):
        """孤儿净额与通用现金资产合并进同一「流动资金」大类，不重复计数（D94）"""
        make_asset(major_category='cash', name='活期', amount=500)
        _make_orphan_txn(make_transaction, None, 'buy', 100)
        data = get_sankey_data(db, 1)
        # D94：流动资金 大类的所有明细出边之和 = 通用现金（活期 500）+ 孤儿净额（100）
        cash_out = [lnk for lnk in data['links'] if lnk['source'] == '流动资金']
        assert len(cash_out) == 2  # 活期 + 货基/逆回购净额
        assert round(sum(lnk['value'] for lnk in cash_out), 2) == 600.0


class TestOverviewStatsOrphanNet:
    """LedgerService.get_overview_stats：孤儿净额按 ledger_id 归组"""

    def test_grouped_into_ledger_type(self, db, make_transaction):
        """有 ledger 的孤儿净额并入对应账户类型分组"""
        ledger = _make_bank_ledger(db)
        _make_orphan_txn(make_transaction, ledger.id, 'buy', 100)
        stats = LedgerService.get_overview_stats(db, 1)
        bank_group = next(g for g in stats['groups'] if g['type'] == 'bank')
        assert bank_group['total'] == 100.0
        assert stats['net_worth'] == 100.0

    def test_no_ledger_goes_to_deleted_group(self, db, make_transaction):
        """无 ledger 的孤儿净额与游离数据统一归入 deleted 分组"""
        _make_orphan_txn(make_transaction, None, 'buy', 100)
        stats = LedgerService.get_overview_stats(db, 1)
        deleted = next(g for g in stats['groups'] if g['type'] == 'deleted')
        assert deleted['total'] == 100.0
        assert deleted['count'] == 1
        assert stats['net_worth'] == 100.0

    def test_negative_net(self, db, make_transaction):
        """卖出/取现负净额按负数计入账户分组"""
        ledger = _make_bank_ledger(db)
        _make_orphan_txn(make_transaction, ledger.id, 'buy', 100)
        _make_orphan_txn(make_transaction, ledger.id, 'sell', 300)
        stats = LedgerService.get_overview_stats(db, 1)
        bank_group = next(g for g in stats['groups'] if g['type'] == 'bank')
        assert bank_group['total'] == -200.0
        assert stats['net_worth'] == -200.0

    def test_merged_with_orphan_positions_no_double_count(self, db, make_position, make_transaction):
        """游离持仓 + 无 ledger 孤儿净额合并进 deleted，不重复计数"""
        make_position(symbol='S1', name='股1', quantity=100, avg_price=10.0, current_price=12.0)  # ledger_id=None
        _make_orphan_txn(make_transaction, None, 'buy', 100)
        stats = LedgerService.get_overview_stats(db, 1)
        deleted = next(g for g in stats['groups'] if g['type'] == 'deleted')
        assert deleted['total'] == 1200.0 + 100.0
        assert deleted['count'] == 1  # 0 键只有一个（游离合并）
        assert stats['net_worth'] == 1300.0


class TestIncomeBucketIsolation:
    """#863 D1 不变量：is_income 收益行只进收益桶，不膨胀本金/孤儿净额"""

    def _income_orphan_txn(self, make_transaction, ledger_id, amount_yuan):
        return make_transaction(
            None,
            ledger_id,
            txn_type='buy',
            amount=amount_yuan,
            asset_type='money_fund',
            entry_status='orphan',
            is_income=True,
        )

    def test_income_row_excluded_from_principal_net(self, db, make_transaction):
        from app.services.summary_service import orphan_money_fund_totals_by_ledger

        _make_orphan_txn(make_transaction, None, 'buy', 100)  # 本金 100
        self._income_orphan_txn(make_transaction, None, 5)  # 收益 5
        net, income = orphan_money_fund_totals_by_ledger(db, 1)
        # 本金桶不含收益行；收益只进收益桶
        assert net == {0: 10000}
        assert income == {0: 500}

    def test_tristate_is_income_split_is_exact(self, db, make_transaction):
        """#1305 #16：合并后靠 `bool(is_income)` 做三态切分，必须与原两条 SQL 完全等价。

        `is_income` 是三态：NULL（未标记）/ False（显式非收益）/ True（收益）。
        NULL 与 False 都进本金桶、True 进收益桶 —— 三态里切错任意一条都会在这里被抓到
        （比如写成 `is_income is not None` 就把 False 错分进收益桶）。
        """
        from app.services.summary_service import orphan_money_fund_totals_by_ledger

        _make_orphan_txn(make_transaction, None, 'buy', 100)  # is_income=NULL → 本金
        make_transaction(  # is_income=False → 仍然是本金
            None,
            None,
            txn_type='buy',
            amount=20,
            asset_type='money_fund',
            entry_status='orphan',
            is_income=False,
        )
        self._income_orphan_txn(make_transaction, None, 5)  # is_income=True → 收益

        net, income = orphan_money_fund_totals_by_ledger(db, 1)
        assert net == {0: 12000}  # (100 + 20) 元
        assert income == {0: 500}  # 5 元

    def test_total_assets_includes_income_once(self, db, make_transaction):
        """总资产 = 本金 + 收益（只加一次）：漏加或重复加都会被断言捕捉。"""
        _make_orphan_txn(make_transaction, None, 'buy', 100)  # 本金 100
        self._income_orphan_txn(make_transaction, None, 5)  # 收益 5
        data = get_summary_data(db, 1)
        # 旧行为（收益混入本金净额）→ 110；本实现 net100 + income5 → 105
        assert data['total_assets_cny'] == 105.0


class TestCashEquivalentClassification:
    """#863 口径 A：货基持仓市值归「流动资金」分类，不进「投资理财」"""

    def test_money_fund_position_into_cash_category(self, db, make_position, make_transaction):
        from app.core.constants import CATEGORY_META
        from app.services.summary_service import get_distributions

        make_position(symbol='F1', name='普通基金', quantity=100, avg_price=10.0, current_price=12.0, asset_type='fund')
        make_position(
            symbol='MF1', name='货基', quantity=1000, avg_price=1.0, current_price=1.0, asset_type='money_fund'
        )
        _make_orphan_txn(make_transaction, None, 'buy', 100)
        data = get_distributions(db, 1)
        cat = {d['name']: d['value'] for d in data['category_distribution']}
        cash_label = CATEGORY_META['cash'][0]
        invest_label = CATEGORY_META['investment'][0]
        # 货基持仓 1000 + 孤儿净额 100 → 流动资金；普通基金 1200 → 投资理财
        assert cat[cash_label] == 1000.0 + 100.0
        assert cat[invest_label] == 1200.0
        assert data['total_assets'] == 1000.0 + 100.0 + 1200.0

    def test_fund_typed_money_fund_via_is_money_fund_flag(self, db, make_position, make_transaction):
        """存量 type='fund' 货基经 is_money_fund=True 冗余标记同样归现金桶（#863 关键判定）。"""
        from app.core.constants import CATEGORY_META
        from app.services.summary_service import get_distributions

        make_position(
            symbol='001010',
            name='货基(fund 型)',
            quantity=1000,
            avg_price=1.0,
            current_price=1.0,
            asset_type='fund',
            is_money_fund=True,
        )
        data = get_distributions(db, 1)
        cat = {d['name']: d['value'] for d in data['category_distribution']}
        assert cat[CATEGORY_META['cash'][0]] == 1000.0
        assert CATEGORY_META['investment'][0] not in cat


class TestFamilyCashLikeBreakdown:
    """家庭级账外类现金明细（持仓页「类现金」分组，2026-10-17）。

    这张表是**只读展示**：不得把它的金额再加进总资产（孤儿净额已并入）。
    因此关键断言有两条：① 与 `orphan_money_fund_totals_by_ledger` 的合计严格相等；
    ② 有持仓的货基（position_id 非空）不出现，避免与持仓表重复。
    """

    def test_grouped_by_ledger_and_product(self, db, make_transaction):
        from app.services.summary_service import orphan_cash_like_breakdown_all

        ledger = _make_bank_ledger(db)
        _make_orphan_txn(make_transaction, ledger.id, 'buy', 100)
        _make_orphan_txn(make_transaction, ledger.id, 'sell', 30)
        items, net_cents, income_cents = orphan_cash_like_breakdown_all(db, 1)

        assert len(items) == 1
        item = items[0]
        assert item['ledger_id'] == ledger.id
        assert item['ledger_name'] == '招商银行'
        assert item['net_amount'] == 70.0
        assert item['total_amount'] == 70.0
        assert item['txn_count'] == 2
        assert net_cents == 7000
        assert income_cents == 0

    def test_income_bucket_kept_separate(self, db, make_transaction):
        """收益行只进收益桶，合计 = 本金 + 收益（三态切分与汇总函数一致）。"""
        from app.services.summary_service import orphan_cash_like_breakdown_all

        ledger = _make_bank_ledger(db)
        _make_orphan_txn(make_transaction, ledger.id, 'buy', 100)
        make_transaction(
            None,
            ledger.id,
            txn_type='buy',
            amount=5,
            asset_type='money_fund',
            entry_status='orphan',
            is_income=True,
        )
        items, net_cents, income_cents = orphan_cash_like_breakdown_all(db, 1)

        assert items[0]['net_amount'] == 100.0
        assert items[0]['income_amount'] == 5.0
        assert items[0]['total_amount'] == 105.0
        assert (net_cents, income_cents) == (10000, 500)

    def test_zero_net_product_dropped(self, db, make_transaction):
        """买卖冲平的产品的组应被丢弃（已清仓不占一行）。"""
        from app.services.summary_service import orphan_cash_like_breakdown_all

        ledger = _make_bank_ledger(db)
        _make_orphan_txn(make_transaction, ledger.id, 'buy', 100)
        _make_orphan_txn(make_transaction, ledger.id, 'sell', 100)
        items, _, _ = orphan_cash_like_breakdown_all(db, 1)
        assert items == []

    def test_position_backed_money_fund_excluded(self, db, make_transaction, make_position):
        """有持仓的货基走 positions 口径，不能在「类现金」分组里再出现一次。"""
        from app.services.summary_service import orphan_cash_like_breakdown_all

        ledger = _make_bank_ledger(db)
        make_position(
            symbol='MF001',
            name='货基',
            ledger_id=ledger.id,
            account_name='招商银行',
            quantity=1000,
            avg_price=1.0,
            current_price=1.0,
            asset_type='money_fund',
        )
        _make_orphan_txn(make_transaction, ledger.id, 'buy', 100)
        items, _, _ = orphan_cash_like_breakdown_all(db, 1)
        assert len(items) == 1
        assert items[0]['symbol'] != 'MF001'
        assert items[0]['total_amount'] == 100.0

    def test_api_envelope(self, client, db, make_transaction):
        """接口契约：`{data:{items,total_*},message}`，金额为元。"""
        ledger = _make_bank_ledger(db, '天天基金')
        _make_orphan_txn(make_transaction, ledger.id, 'buy', 88)
        db.commit()  # 接口走独立 session，未提交的行读不到
        resp = client.get('/api/summary/cash-like/')

        assert resp.status_code == 200
        body = resp.get_json()
        assert body['message'] == 'ok'
        data = body['data']
        assert data['total_amount'] == 88.0
        assert data['total_net_amount'] == 88.0
        assert data['items'][0]['ledger_name'] == '天天基金'
        assert data['items'][0]['asset_type_label'] == '货币基金'

    def test_reverse_repo_lots_carry_repo_date(self, client, db, make_transaction):
        """持仓页类现金接口：逆回购项带逐笔 lot（回购日期 + 在途本金），供按笔结清。

        家庭级明细与账户级同口径（同一份 `orphan_flow_delta` 判据 + `cash_like_lots`）。
        """
        ledger = _make_bank_ledger(db, '华泰证券')
        make_transaction(
            None,
            ledger.id,
            txn_type='buy',
            amount=60000.3,
            symbol='SH204007',
            position_name='GC007',
            asset_type='reverse_repo',
            entry_status='orphan',
            trade_date=None,
            allow_null_trade_date=True,
            confirm_date=date(2022, 12, 27),
        )
        db.commit()  # 接口走独立 session，未提交的行读不到

        resp = client.get('/api/summary/cash-like/')
        item = resp.get_json()['data']['items'][0]
        lot = item['lots'][0]
        assert (lot['date'], lot['amount'], lot['outstanding_amount']) == ('2022-12-27', 60000.3, 60000.3)

    def test_totals_match_summary_aggregation(self, db, make_transaction):
        """与 `orphan_money_fund_totals_by_ledger` 同源同值——两条口径漂移必红。"""
        from app.services.summary_service import (
            orphan_cash_like_breakdown_all,
            orphan_money_fund_totals_by_ledger,
        )

        l1 = _make_bank_ledger(db, '招商银行')
        l2 = _make_bank_ledger(db, '天天基金')
        _make_orphan_txn(make_transaction, l1.id, 'buy', 100)
        _make_orphan_txn(make_transaction, l2.id, 'buy', 50)
        _make_orphan_txn(make_transaction, l2.id, 'sell', 20)

        items, net_cents, income_cents = orphan_cash_like_breakdown_all(db, 1)
        net_map, income_map = orphan_money_fund_totals_by_ledger(db, 1)

        assert len(items) == 2
        assert net_cents == sum(net_map.values())
        assert income_cents == sum(income_map.values())


class TestOrphanFlowReattach:
    """#863 口径 A 写入层互斥：建货基持仓时把同 (ledger, symbol) 孤儿流水挂回持仓"""

    def test_reattach_orphan_flow_on_position(self, db):
        import datetime as dt

        from app.domains.ledgers.models import Ledger
        from app.domains.positions.models import Position
        from app.domains.transactions.models import Transaction
        from app.services.position.position_service import _reattach_orphan_flows

        ledger = Ledger(name='货基账户', ledger_type='fund', family_id=1)
        db.add(ledger)
        db.flush()
        txn = Transaction(
            ledger_id=ledger.id,
            symbol='MF001',
            asset_type='money_fund',
            txn_type='buy',
            amount=50000,  # 500 元
            confirm_date=dt.date.today(),
            trade_date=dt.datetime.combine(dt.date.today(), dt.time(10, 0)),
            family_id=1,
            status='success',
        )
        db.add(txn)
        db.flush()

        pos = Position(
            ledger_id=ledger.id,
            symbol='MF001',
            name='货基',
            asset_type='money_fund',
            quantity=5000000,
            current_price=10000,
            family_id=1,
        )
        db.add(pos)
        db.flush()
        _reattach_orphan_flows(db, ledger.id, 'MF001', pos.id, 1)
        db.flush()
        db.refresh(txn)
        assert txn.position_id == pos.id
        # 挂回后不再计入孤儿净额（本金桶），金额由持仓表达承接
        data = get_summary_data(db, 1)
        assert data['total_assets_cny'] == 500.0

    def test_income_flow_not_reattached(self, db):
        """收益行（is_income）不挂回持仓——收益桶独立于本金表达（#863 D1）。"""
        import datetime as dt

        from app.domains.ledgers.models import Ledger
        from app.domains.positions.models import Position
        from app.domains.transactions.models import Transaction
        from app.services.position.position_service import _reattach_orphan_flows

        ledger = Ledger(name='货基账户', ledger_type='fund', family_id=1)
        db.add(ledger)
        db.flush()
        income_txn = Transaction(
            ledger_id=ledger.id,
            symbol='MF001',
            asset_type='money_fund',
            txn_type='buy',
            amount=500,  # 收益 5 元
            confirm_date=dt.date.today(),
            trade_date=dt.datetime.combine(dt.date.today(), dt.time(10, 0)),
            family_id=1,
            status='success',
            is_income=True,
        )
        db.add(income_txn)
        db.flush()
        pos = Position(
            ledger_id=ledger.id,
            symbol='MF001',
            name='货基',
            asset_type='money_fund',
            quantity=5000000,
            current_price=10000,
            family_id=1,
        )
        db.add(pos)
        db.flush()
        _reattach_orphan_flows(db, ledger.id, 'MF001', pos.id, 1)
        db.flush()
        db.refresh(income_txn)
        assert income_txn.position_id is None
        data = get_summary_data(db, 1)
        # 收益行仍留在收益桶并入总资产（500 分 = 5 元）
        assert data['total_assets_cny'] == 500.0 + 5.0
