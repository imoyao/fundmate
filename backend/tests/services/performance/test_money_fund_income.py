# -*- coding: utf-8 -*-
# Author : imoyao
# Date : 2026/8/14
# File : test_money_fund_income.py
"""货币基金每日收益计算服务与 API 单测。"""

import datetime as dt

import pytest

from app.core.money import Money
from app.domains.funds.models import Fund, MoneyFundDailyWorth
from app.domains.ledgers.models import Ledger
from app.domains.portfolios.models import Portfolio
from app.domains.positions.models import Position
from app.domains.transactions.models import Transaction
from app.services.money_fund.money_fund_income import calculate_money_fund_income

# -------------------- 测试辅助 --------------------


def _make_ledger(db, name='测试账户', family_id=1):
    ledger = Ledger(name=name, ledger_type='bank', family_id=family_id)
    db.add(ledger)
    db.flush()
    return ledger


def _make_fund(db, fund_code, name='测试货基'):
    fund = Fund(fund_code=fund_code, name=name)
    db.add(fund)
    db.flush()
    return fund


def _make_worth(db, fund_code, day, nav_per_10k):
    """构造 MoneyFundDailyWorth 行（nav_per_10k 单位：元）。"""
    db.add(MoneyFundDailyWorth(fund_code=fund_code, date=day, nav_per_10k=nav_per_10k))
    db.flush()


def _make_orphan_flow(db, ledger, fund_code, day, txn_type, amount_yuan, family_id=1, asset_type='money_fund'):
    """构造孤儿流水（position_id IS NULL）。

    asset_type 默认 'money_fund'；传 'reverse_repo' 可验证逆回购并入货基口径
    （#947 验收项：逆回购属现金管理类，与货基合并计算）。
    """
    txn = Transaction(
        position_id=None,
        ledger_id=ledger.id,
        txn_type=txn_type,
        symbol=fund_code,
        amount=Money.yuan_to_cents(amount_yuan),
        confirm_date=day,
        trade_date=dt.datetime.combine(day, dt.time(10, 0)),
        asset_type=asset_type,
        family_id=family_id,
        status='success',
    )
    db.add(txn)
    db.flush()
    return txn


def _make_money_fund_position(db, ledger, fund_code, quantity, current_price_yuan, family_id=1):
    """构造 positions 货基持仓（迁移前兼容口径）。"""
    pos = Position(
        ledger_id=ledger.id,
        symbol=fund_code,
        name='测试货基持仓',
        asset_type='money_fund',
        quantity=Money.shares_to_min_unit(quantity),
        current_price=Money.yuan_to_price_units(current_price_yuan),
        family_id=family_id,
    )
    db.add(pos)
    db.flush()
    return pos


# -------------------- 服务层：计算式 --------------------


class TestDailyIncome:
    def test_example_50000_x_35(self, db):
        """规格示例：H=50000 分、w=0.35 元 → 50000×0.35/10000=1.75 分 → round 到 2 分。"""
        ledger = _make_ledger(db)
        _make_fund(db, '511880')
        day = dt.date(2026, 8, 1)
        _make_worth(db, '511880', day, 0.35)
        _make_orphan_flow(db, ledger, '511880', day, 'buy', 500.0)  # 500元 = 50000分

        result = calculate_money_fund_income(db, start_date=day, end_date=day, scope='family', family_id=1)

        # 精确值 1.75 分，round half-up 到分 = 2 分 = 0.02 元
        assert result['daily_series'] == [{'date': '2026-08-01', 'income': 0.02}]
        assert result['today_income'] == 0.02
        assert result['total_income'] == 0.02

    def test_multi_day_cumulative_with_flows(self, db):
        """跨多日累计：D1 买 500 元、D2 追加 300 元，逐日收益随持有金额变化。"""
        ledger = _make_ledger(db)
        _make_fund(db, '511880')
        d1, d2, d3 = dt.date(2026, 8, 1), dt.date(2026, 8, 2), dt.date(2026, 8, 3)
        _make_worth(db, '511880', d1, 0.35)
        _make_worth(db, '511880', d2, 0.40)
        _make_worth(db, '511880', d3, 0.20)
        _make_orphan_flow(db, ledger, '511880', d1, 'buy', 500.0)  # 50000分
        _make_orphan_flow(db, ledger, '511880', d2, 'buy', 300.0)  # 追加 30000分

        result = calculate_money_fund_income(db, start_date=d1, end_date=d3, scope='family', family_id=1)

        # D1: 50000×0.35/10000=1.75→2分；D2: 80000×0.40/10000=3.2→3分；D3: 80000×0.20/10000=1.6→2分
        assert result['daily_series'] == [
            {'date': '2026-08-01', 'income': 0.02},
            {'date': '2026-08-02', 'income': 0.03},
            {'date': '2026-08-03', 'income': 0.02},
        ]
        assert result['today_income'] == 0.02
        assert result['total_income'] == 0.07

    def test_sell_reduces_holding(self, db):
        """卖出减少持有：D1 买 500 元、D2 卖 200 元 → D2 持有 30000 分。"""
        ledger = _make_ledger(db)
        _make_fund(db, '511880')
        d1, d2 = dt.date(2026, 8, 1), dt.date(2026, 8, 2)
        _make_worth(db, '511880', d1, 0.35)
        _make_worth(db, '511880', d2, 0.40)
        _make_orphan_flow(db, ledger, '511880', d1, 'buy', 500.0)
        _make_orphan_flow(db, ledger, '511880', d2, 'sell', 200.0)

        result = calculate_money_fund_income(db, start_date=d1, end_date=d2, scope='family', family_id=1)

        # D1: 50000×0.35/10000=1.75→2分；D2: 30000×0.40/10000=1.2→1分
        assert result['daily_series'] == [
            {'date': '2026-08-01', 'income': 0.02},
            {'date': '2026-08-02', 'income': 0.01},
        ]
        assert result['total_income'] == 0.03

    def test_zero_holding(self, db):
        """零持有：无流水无持仓，序列仍含全部日期，收益全 0。"""
        _make_fund(db, '511880')
        d1, d2, d3 = dt.date(2026, 8, 1), dt.date(2026, 8, 2), dt.date(2026, 8, 3)
        _make_worth(db, '511880', d1, 0.35)
        _make_worth(db, '511880', d2, 0.40)
        _make_worth(db, '511880', d3, 0.20)

        result = calculate_money_fund_income(db, start_date=d1, end_date=d3, scope='family', family_id=1)

        assert len(result['daily_series']) == 3
        assert all(item['income'] == 0.0 for item in result['daily_series'])
        assert result['today_income'] == 0.0
        assert result['total_income'] == 0.0

    def test_missing_nav_day_fallback(self, db):
        """nav_per_10k 缺失日：当日收益记 0，序列仍含该日。"""
        ledger = _make_ledger(db)
        _make_fund(db, '511880')
        d1, d2, d3 = dt.date(2026, 8, 1), dt.date(2026, 8, 2), dt.date(2026, 8, 3)
        _make_worth(db, '511880', d1, 0.35)  # 仅 D1 有万份收益
        _make_orphan_flow(db, ledger, '511880', d1, 'buy', 500.0)

        result = calculate_money_fund_income(db, start_date=d1, end_date=d3, scope='family', family_id=1)

        assert result['daily_series'] == [
            {'date': '2026-08-01', 'income': 0.02},
            {'date': '2026-08-02', 'income': 0.0},
            {'date': '2026-08-03', 'income': 0.0},
        ]
        assert result['total_income'] == 0.02

    def test_merged_orphan_and_position(self, db):
        """合并口径：孤儿流水（基金A）+ positions 货基（基金B）并存，收益相加。"""
        ledger = _make_ledger(db)
        _make_fund(db, '511880')
        _make_fund(db, '511990')
        day = dt.date(2026, 8, 1)
        _make_worth(db, '511880', day, 0.35)
        _make_worth(db, '511990', day, 0.40)
        _make_orphan_flow(db, ledger, '511880', day, 'buy', 500.0)  # 50000分
        _make_money_fund_position(db, ledger, '511990', quantity=1000, current_price_yuan=1.0)  # 100000分

        result = calculate_money_fund_income(db, start_date=day, end_date=day, scope='family', family_id=1)

        # 孤儿: 50000×0.35/10000=1.75→2分；持仓: 100000×0.40/10000=4分；合计 6 分 = 0.06 元
        assert result['daily_series'] == [{'date': '2026-08-01', 'income': 0.06}]
        assert result['total_income'] == 0.06

    def test_reverse_repo_orphan_flow_counted(self, db):
        """逆回购（reverse_repo）并入货基口径（#947 验收项3）。

        逆回购是现金管理类、同样按万份收益计息，故与货基合并计算；
        若哪天 `_ORPHAN_ASSET_TYPES` 被收窄回仅 money_fund，本用例会红。
        """
        ledger = _make_ledger(db)
        day = dt.date(2026, 8, 1)
        # 逆回购与货基各一笔，symbol 不同、万份收益不同，便于分辨求和是否正确
        _make_worth(db, '511880', day, 0.35)  # 货基
        _make_worth(db, '131810', day, 0.10)  # 逆回购
        _make_orphan_flow(db, ledger, '511880', day, 'buy', 500.0, asset_type='money_fund')
        _make_orphan_flow(db, ledger, '131810', day, 'buy', 1000.0, asset_type='reverse_repo')

        result = calculate_money_fund_income(db, start_date=day, end_date=day, scope='family', family_id=1)

        # 货基 50000×0.35/10000 = 1.75 → 2 分；逆回购 100000×0.10/10000 = 1 分；合计 3 分
        assert result['daily_series'] == [{'date': '2026-08-01', 'income': 0.03}]
        assert result['total_income'] == 0.03

    def test_reverse_repo_withdraw_reduces_holding(self, db):
        """逆回购的卖出/赎回同样冲减持有金额（方向口径与货基一致）。"""
        ledger = _make_ledger(db)
        day = dt.date(2026, 8, 1)
        _make_worth(db, '131810', day, 0.10)
        _make_orphan_flow(db, ledger, '131810', day, 'buy', 1000.0, asset_type='reverse_repo')
        _make_orphan_flow(db, ledger, '131810', day, 'sell', 400.0, asset_type='reverse_repo')

        result = calculate_money_fund_income(db, start_date=day, end_date=day, scope='family', family_id=1)

        # 净持有 600 元 = 60000 分 → 60000×0.10/10000 = 0.6 分 → round half-up 到 1 分
        assert result['daily_series'] == [{'date': '2026-08-01', 'income': 0.01}]
        assert result['total_income'] == 0.01

    def test_stock_asset_type_not_counted(self, db):
        """对照组：非现金管理类（股票）不进货基口径——防 `_ORPHAN_ASSET_TYPES` 收窄过头。"""
        ledger = _make_ledger(db)
        day = dt.date(2026, 8, 1)
        _make_worth(db, '600519', day, 0.35)
        _make_orphan_flow(db, ledger, '600519', day, 'buy', 500.0, asset_type='stock')

        result = calculate_money_fund_income(db, start_date=day, end_date=day, scope='family', family_id=1)

        assert result['daily_series'] == [{'date': '2026-08-01', 'income': 0.0}]
        assert result['total_income'] == 0.0

    def test_position_baseline_applies_all_days(self, db):
        """迁移前兼容：positions 货基市值作为恒定基线，覆盖整个区间。"""
        ledger = _make_ledger(db)
        _make_fund(db, '511990')
        d1, d2 = dt.date(2026, 8, 1), dt.date(2026, 8, 2)
        _make_worth(db, '511990', d1, 0.40)
        _make_worth(db, '511990', d2, 0.40)
        _make_money_fund_position(db, ledger, '511990', quantity=1000, current_price_yuan=1.0)  # 100000分

        result = calculate_money_fund_income(db, start_date=d1, end_date=d2, scope='family', family_id=1)

        # 两天均为 100000×0.40/10000=4分
        assert result['daily_series'] == [
            {'date': '2026-08-01', 'income': 0.04},
            {'date': '2026-08-02', 'income': 0.04},
        ]
        assert result['total_income'] == 0.08

    def test_fund_typed_money_fund_with_flag_baseline(self, db):
        """#863：type='fund' + is_money_fund=True 的存量货基持仓也计入收益基线。"""
        ledger = _make_ledger(db)
        _make_fund(db, 'MFX')
        day = dt.date(2026, 8, 1)
        _make_worth(db, 'MFX', day, 0.40)
        pos = Position(
            ledger_id=ledger.id,
            symbol='MFX',
            name='存量货基(fund型)',
            asset_type='fund',
            is_money_fund=True,
            quantity=Money.shares_to_min_unit(1000),  # 1000 份 = 1000 元
            current_price=Money.yuan_to_price_units(1.0),
            family_id=1,
        )
        db.add(pos)
        db.flush()

        result = calculate_money_fund_income(db, start_date=day, end_date=day, scope='family', family_id=1)

        # 1000 元 × 0.40 / 10000 = 0.04 元；修复前该持仓被漏算 → 0
        assert result['today_income'] == 0.04


class TestShadowPositionExcluded:
    """E账户镜像行不算货基存量（D132 第三处）。

    镜像行（`ownership_status='shadow'`，`ledger_id` 恒 NULL）没有买入流水，
    它的市值一旦进了「存量基线」，就会在**每一天**乘上万份收益变成伪收益——
    不是市值虚高，是凭空长出来的收益。真库实测 93 条镜像行里有 8 条货基
    （合计约 320 元），量级小但口径与 D128 同型。
    """

    def test_shadow_money_fund_position_excluded(self, db):
        """只算 active 那条：100000 分 × 0.40 / 10000 = 4 分，混入镜像行会变 6 分。"""
        ledger = _make_ledger(db)
        _make_fund(db, '511990')
        day = dt.date(2026, 8, 1)
        _make_worth(db, '511990', day, 0.40)
        _make_money_fund_position(db, ledger, '511990', quantity=1000, current_price_yuan=1.0)  # 100000 分
        shadow = Position(
            ledger_id=None,
            symbol='511990',
            name='E账户镜像(货基)',
            asset_type='money_fund',
            quantity=Money.shares_to_min_unit(500),  # 50000 分
            current_price=Money.yuan_to_price_units(1.0),
            ownership_status='shadow',
            family_id=1,
        )
        db.add(shadow)
        db.flush()

        result = calculate_money_fund_income(db, start_date=day, end_date=day, scope='family', family_id=1)
        assert result['today_income'] == 0.04

        # 反向：只改状态、数量不动 ⇒ 基线立刻多 50000 分（6 分/日）
        shadow.ownership_status = 'active'
        db.flush()
        after = calculate_money_fund_income(db, start_date=day, end_date=day, scope='family', family_id=1)
        assert after['today_income'] == 0.06

    def test_ledger_scope_still_excludes_shadow(self, db):
        """scope=ledger 走 ledger_id 过滤，镜像行的 ledger_id 是 NULL —— 两条口子都要没漏。"""
        ledger = _make_ledger(db)
        _make_fund(db, '511991')
        day = dt.date(2026, 8, 1)
        _make_worth(db, '511991', day, 0.40)
        _make_money_fund_position(db, ledger, '511991', quantity=1000, current_price_yuan=1.0)
        db.add(
            Position(
                ledger_id=None,
                symbol='511991',
                name='E账户镜像(货基)',
                asset_type='money_fund',
                quantity=Money.shares_to_min_unit(500),
                current_price=Money.yuan_to_price_units(1.0),
                ownership_status='shadow',
                family_id=1,
            )
        )
        db.flush()

        result = calculate_money_fund_income(
            db, start_date=day, end_date=day, scope='ledger', ledger_id=ledger.id, family_id=1
        )
        assert result['today_income'] == 0.04


# -------------------- 服务层：scope 过滤与参数校验 --------------------


class TestScopeAndParams:
    def test_scope_ledger_filters_by_ledger(self, db):
        """scope=ledger 只统计指定账户；scope=family 统计家庭全量。"""
        ledger_a = _make_ledger(db, name='账户A')
        ledger_b = _make_ledger(db, name='账户B')
        _make_fund(db, '511880')
        day = dt.date(2026, 8, 1)
        _make_worth(db, '511880', day, 0.35)
        _make_orphan_flow(db, ledger_a, '511880', day, 'buy', 500.0)
        _make_orphan_flow(db, ledger_b, '511880', day, 'buy', 1000.0)

        ledger_result = calculate_money_fund_income(
            db, start_date=day, end_date=day, scope='ledger', ledger_id=ledger_a.id, family_id=1
        )
        family_result = calculate_money_fund_income(db, start_date=day, end_date=day, scope='family', family_id=1)

        # 账户A: 50000×0.35/10000=1.75→2分；家庭: (50000+100000)×0.35/10000=5.25→5分
        assert ledger_result['total_income'] == 0.02
        assert family_result['total_income'] == 0.05

    def test_default_window_is_30_days(self, db):
        """不传日期时默认近 30 天（含首尾），序列长度 30。"""
        ledger = _make_ledger(db)
        _make_fund(db, '511880')
        today = dt.date.today()
        _make_worth(db, '511880', today, 0.35)
        _make_orphan_flow(db, ledger, '511880', today, 'buy', 500.0)

        result = calculate_money_fund_income(db, scope='family', family_id=1)

        assert len(result['daily_series']) == 30
        assert result['daily_series'][-1]['date'] == today.isoformat()
        assert result['today_income'] == 0.02

    def test_invalid_scope_raises(self, db):
        with pytest.raises(ValueError, match='scope'):
            calculate_money_fund_income(db, scope='bad', family_id=1)

    def test_ledger_scope_requires_ledger_id(self, db):
        with pytest.raises(ValueError, match='ledger_id'):
            calculate_money_fund_income(db, scope='ledger', family_id=1)

    def test_inverted_range_returns_empty(self, db):
        """范围倒挂（start > end）返回空序列，不报错。"""
        result = calculate_money_fund_income(
            db,
            start_date=dt.date(2026, 8, 10),
            end_date=dt.date(2026, 8, 1),
            scope='family',
            family_id=1,
        )
        assert result == {'today_income': 0.0, 'total_income': 0.0, 'daily_series': []}

    def test_portfolio_scope_sums_member_ledgers(self, db):
        """scope=portfolio 按 ledger_ids 求和：组合收益 = 成员账户之和（口径 A）。"""
        ledger_a = _make_ledger(db, name='账户A')
        ledger_b = _make_ledger(db, name='账户B')
        _make_fund(db, '511880')
        day = dt.date(2026, 8, 1)
        _make_worth(db, '511880', day, 0.35)
        _make_orphan_flow(db, ledger_a, '511880', day, 'buy', 500.0)
        _make_orphan_flow(db, ledger_b, '511880', day, 'buy', 1000.0)

        result = calculate_money_fund_income(
            db, start_date=day, end_date=day, scope='portfolio', ledger_ids=[ledger_a.id, ledger_b.id], family_id=1
        )
        # (50000+100000)×0.35/10000 = 5.25 分 → round 到 5 分 = 0.05 元
        assert result['total_income'] == 0.05


# -------------------- API 端点 --------------------


class TestMoneyFundIncomeEndpoint:
    def test_family_scope_ok(self, client, db):
        ledger = _make_ledger(db)
        _make_fund(db, '511880')
        day = dt.date(2026, 8, 1)
        _make_worth(db, '511880', day, 0.35)
        _make_orphan_flow(db, ledger, '511880', day, 'buy', 500.0)
        db.commit()

        resp = client.get(f'/api/performance/money-fund-income/?scope=family&start_date={day}&end_date={day}')

        assert resp.status_code == 200
        body = resp.get_json()
        assert body['message'] == 'ok'
        assert body['data']['today_income'] == 0.02
        assert body['data']['total_income'] == 0.02
        assert body['data']['daily_series'] == [{'date': '2026-08-01', 'income': 0.02}]

    def test_ledger_scope_ok(self, client, db):
        ledger = _make_ledger(db)
        _make_fund(db, '511880')
        day = dt.date(2026, 8, 1)
        _make_worth(db, '511880', day, 0.35)
        _make_orphan_flow(db, ledger, '511880', day, 'buy', 500.0)
        db.commit()

        resp = client.get(
            f'/api/performance/money-fund-income/?scope=ledger&ledger_id={ledger.id}&start_date={day}&end_date={day}'
        )

        assert resp.status_code == 200
        assert resp.get_json()['data']['total_income'] == 0.02

    def test_invalid_scope_400(self, client):
        resp = client.get('/api/performance/money-fund-income/?scope=bad')
        assert resp.status_code == 400
        body = resp.get_json()
        assert body['data'] is None
        assert 'scope' in body['message']
        assert body['error_code']

    def test_missing_scope_400(self, client):
        resp = client.get('/api/performance/money-fund-income/')
        assert resp.status_code == 400
        assert 'scope' in resp.get_json()['message']

    def test_missing_ledger_id_400(self, client):
        resp = client.get('/api/performance/money-fund-income/?scope=ledger')
        assert resp.status_code == 400
        assert 'ledger_id' in resp.get_json()['message']

    def test_ledger_not_found_404(self, client, db):
        resp = client.get('/api/performance/money-fund-income/?scope=ledger&ledger_id=999')
        assert resp.status_code == 404

    def test_no_data_returns_zero_structure(self, client, db):
        """无数据 → 正常返回零值结构（不报错）。"""
        resp = client.get('/api/performance/money-fund-income/?scope=family&start_date=2026-08-01&end_date=2026-08-03')
        assert resp.status_code == 200
        body = resp.get_json()
        assert body['data']['today_income'] == 0.0
        assert body['data']['total_income'] == 0.0
        assert len(body['data']['daily_series']) == 3
        assert all(item['income'] == 0.0 for item in body['data']['daily_series'])

    def test_date_range_respected(self, client, db):
        """start_date/end_date 参数生效：只返回区间内日期。"""
        ledger = _make_ledger(db)
        _make_fund(db, '511880')
        d1, d2, d3 = dt.date(2026, 8, 1), dt.date(2026, 8, 2), dt.date(2026, 8, 3)
        _make_worth(db, '511880', d1, 0.35)
        _make_worth(db, '511880', d2, 0.40)
        _make_worth(db, '511880', d3, 0.20)
        _make_orphan_flow(db, ledger, '511880', d1, 'buy', 500.0)
        db.commit()

        resp = client.get(f'/api/performance/money-fund-income/?scope=family&start_date={d1}&end_date={d2}')

        assert resp.status_code == 200
        series = resp.get_json()['data']['daily_series']
        assert [item['date'] for item in series] == ['2026-08-01', '2026-08-02']
        assert resp.get_json()['data']['total_income'] == 0.04  # D1: 2分 + D2: 2分

    def test_portfolio_scope_ok(self, client, db):
        """scope=portfolio：路由解析组合关联账户后求和，并做组合归属校验。"""
        ledger_a = _make_ledger(db, name='账户A')
        ledger_b = _make_ledger(db, name='账户B')
        portfolio = Portfolio(name='组合1', family_id=1)
        db.add(portfolio)
        db.flush()
        ledger_a.portfolio_id = portfolio.id
        ledger_b.portfolio_id = portfolio.id
        db.flush()
        _make_fund(db, '511880')
        day = dt.date(2026, 8, 1)
        _make_worth(db, '511880', day, 0.35)
        _make_orphan_flow(db, ledger_a, '511880', day, 'buy', 500.0)
        _make_orphan_flow(db, ledger_b, '511880', day, 'buy', 1000.0)
        db.commit()

        resp = client.get(
            f'/api/performance/money-fund-income/?scope=portfolio&portfolio_id={portfolio.id}'
            f'&start_date={day}&end_date={day}'
        )
        assert resp.status_code == 200
        assert resp.get_json()['data']['total_income'] == 0.05

    def test_portfolio_not_found_404(self, client, db):
        """越权/不存在的组合统一 404。"""
        resp = client.get('/api/performance/money-fund-income/?scope=portfolio&portfolio_id=999')
        assert resp.status_code == 404

    def test_same_name_ledgers_no_cross_contamination(self, client, db):
        """回归（account_name 同名 bug 修复）：两账户同名（不同 ledger_id）分属不同组合，
        组合 A 的货基收益不得串入组合 B 的交易。"""
        ledger_a = _make_ledger(db, name='同名账户')
        ledger_b = _make_ledger(db, name='同名账户')
        portfolio_a = Portfolio(name='组合A', family_id=1)
        portfolio_b = Portfolio(name='组合B', family_id=1)
        db.add_all([portfolio_a, portfolio_b])
        db.flush()
        ledger_a.portfolio_id = portfolio_a.id
        ledger_b.portfolio_id = portfolio_b.id
        db.flush()
        _make_fund(db, '511880')
        day = dt.date(2026, 8, 1)
        _make_worth(db, '511880', day, 0.35)
        _make_orphan_flow(db, ledger_a, '511880', day, 'buy', 500.0)
        _make_orphan_flow(db, ledger_b, '511880', day, 'buy', 1000.0)
        db.commit()

        # 组合 A 只应含 ledger_a 的 500 元 → 2 分，不得串入 ledger_b 的 1000 元
        resp_a = client.get(
            f'/api/performance/money-fund-income/?scope=portfolio&portfolio_id={portfolio_a.id}'
            f'&start_date={day}&end_date={day}'
        )
        assert resp_a.status_code == 200
        assert resp_a.get_json()['data']['total_income'] == 0.02


# -------------------- 组合 XIRR：ledger_id 维度回归 --------------------


class TestPortfolioXirrLedgerId:
    """#1929 配套：组合 XIRR 聚合统一按 ledger_id（修复 account_name 同名串味）。"""

    def test_same_name_ledgers_no_cross_contamination(self, db, make_position, make_transaction):
        """两账户同名（account_name 相同）分属不同组合，组合 A 的 XIRR 现金流不得串入 B。

        口径变更（D20 二期，2026-10-29）
            原用例造的是 `position_id=None` 的裸流水——那是「组合 = 账户集合」时代的形态，
            按 ledger_id 过滤即可命中。组合成员改成持仓后，裸流水没有持仓归属、不属于任何组合
            （这是刻意的：入金/无持仓流水不该被某个组合认领），故本用例补上各自持仓再断言。
            被验证的意图不变：**同名账户不得因字符串匹配而互相串味**。

        旧 bug 形态：按 `account_name.in_()` 过滤时两笔都被两个组合同时匹配（各 = 2）。
        """
        from app.services.performance.calculators import calculate_portfolio_xirr_by_id

        ledger_a = _make_ledger(db, name='同名账户')
        ledger_b = _make_ledger(db, name='同名账户')
        portfolio_a = Portfolio(name='组合A', family_id=1)
        portfolio_b = Portfolio(name='组合B', family_id=1)
        db.add_all([portfolio_a, portfolio_b])
        db.flush()
        ledger_a.portfolio_id = portfolio_a.id
        ledger_b.portfolio_id = portfolio_b.id
        db.flush()

        day = dt.date(2026, 8, 1)
        # 各造一个持仓并显式归属本组合；quantity=0 使市值为 0，cashflow_count 只数买入这一笔
        pos_a = make_position(
            ledger_id=ledger_a.id,
            portfolio_id=portfolio_a.id,
            symbol='600519',
            name='同名标的',
            asset_type='bond',
            quantity=0,
            avg_price=1.0,
            current_price=1.0,
        )
        pos_b = make_position(
            ledger_id=ledger_b.id,
            portfolio_id=portfolio_b.id,
            symbol='600519',
            name='同名标的',
            asset_type='bond',
            quantity=0,
            avg_price=1.0,
            current_price=1.0,
        )
        make_transaction(
            pos_a.id, ledger_a.id, txn_type='buy', asset_type='bond', amount=1000, confirm_date=day, symbol='600519'
        )
        make_transaction(
            pos_b.id, ledger_b.id, txn_type='buy', asset_type='bond', amount=1000, confirm_date=day, symbol='600519'
        )
        db.commit()

        res_a = calculate_portfolio_xirr_by_id(db, portfolio_a.id, family_id=1)
        res_b = calculate_portfolio_xirr_by_id(db, portfolio_b.id, family_id=1)
        # 各自只计入本组合持仓的 1 笔
        assert res_a['cashflow_count'] == 1
        assert res_b['cashflow_count'] == 1
