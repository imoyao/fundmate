# -*- coding: utf-8 -*-
"""#3724 自选体检：客观事实卡 / 缺数降级 / 只读端点。

不发真实网络、不跨库 JOIN：市场快照造在 market 域会话，用户代码走显式参数。
"""

from __future__ import annotations

from contextlib import closing
from datetime import date

import pytest

from app.core.db_factory import market_session_factory
from app.domains.funds.models import Fund, FundRiskMetrics
from app.services.fund.fund_checkup import (
    HOLDING_HEAVY_PCT,
    HOLDING_LOSS_DRAG_PCT,
    build_checkup,
    holdings_by_fund,
    investment_total_market_value,
)
from app.services.sync.jobs.fund_risk_metrics_job import CALIBER_VERSION

URL = '/api/products/fund-checkup/'


@pytest.fixture(autouse=True)
def _clean():
    def purge():
        with closing(market_session_factory()()) as db:
            db.query(FundRiskMetrics).delete()
            db.query(Fund).filter(Fund.fund_code.in_(['000001', '000002', '999999'])).delete(synchronize_session=False)
            db.commit()

    purge()
    yield
    purge()


def _seed_fund(code, name, scale):
    with closing(market_session_factory()()) as db:
        db.add(Fund(fund_code=code, name=name, scale=scale))
        db.commit()


def _seed_metrics(code, *, max_drawdown=-35.0, sharpe=0.1, basis='acc_nav', fund_type_id=None):
    """快照口径=百分数：max_drawdown=-35.0 表示 -35%（fund_risk_metrics.py `*100`）。

    2026-12-17 前此默认是 -0.35（小数），配合旧阈值 DRAWDOWN_WARN=0.30 才通过；
    那不是测试对，是测试固化了错口径。改阈值到 30（百分数）后必须同步改这里。
    """
    with closing(market_session_factory()()) as db:
        db.add(
            FundRiskMetrics(
                fund_code=code,
                as_of=date(2026, 12, 16),
                fund_type_id=fund_type_id,
                sharpe=sharpe,
                max_drawdown=max_drawdown,
                sample_points=700,
                basis=basis,
                window_label='近3年',
                caliber_version=CALIBER_VERSION,
            )
        )
        db.commit()


class TestBuildCheckup:
    def test_empty_input_has_honest_coverage(self):
        result = build_checkup(None, holding=[], watchlist=[])
        assert result['items'] == []
        assert result['coverage'] == {'requested': 0, 'with_metrics': 0, 'missing': 0, 'abnormal': 0}
        assert result['caveats']

    def test_only_six_digit_codes_and_source_merge(self):
        with closing(market_session_factory()()) as db:
            result = build_checkup(db, holding=['000001', 'MGR_x', 'SH600519'], watchlist=['000001.OF', '000002'])
        assert [item['symbol'] for item in result['items']] == ['000001', '000002']
        assert [item['source'] for item in result['items']] == ['both', 'watchlist']
        assert all(item['data_status'] == 'missing' for item in result['items'])
        assert '风险指标数据不足' in result['items'][0]['labels']

    def test_metrics_are_read_only_and_flags_are_facts(self):
        _seed_fund('000001', '测试基金', 1.5)
        _seed_metrics('000001')
        with closing(market_session_factory()()) as db:
            result = build_checkup(db, holding=['000001'], watchlist=[])
        item = result['items'][0]
        assert result['coverage']['with_metrics'] == 1
        assert item['metrics']['max_drawdown'] == pytest.approx(-35.0)
        assert '近三年最大回撤较大' in item['labels']
        assert '最新规模偏小' in item['labels']
        assert item['managers'] == []
        # 标签是事实提醒，不含任何交易建议
        assert all('建议' not in label for label in item['labels'])

    def test_drawdown_threshold_uses_percent_not_fraction(self):
        """回归：快照是百分数，-5% 不该触发「回撤较大」（旧阈值 0.30 会误亮）。

        反向压测：把 fund_checkup.py 的 DRAWDOWN_WARN 换回 0.30，本例必败。
        """
        _seed_fund('000001', '小额回撤', 100.0)
        _seed_metrics('000001', max_drawdown=-5.0)
        with closing(market_session_factory()()) as db:
            result = build_checkup(db, holding=['000001'], watchlist=[])
        item = result['items'][0]
        assert item['metrics']['max_drawdown'] == pytest.approx(-5.0)
        assert '近三年最大回撤较大' not in item['labels']
        assert not item['is_abnormal']
        assert result['coverage']['abnormal'] == 0

    def test_peer_threshold_uses_0to100_scale(self, monkeypatch):
        """回归：同类分位是 0~100，分位 15 应触发「同类表现靠后」（旧阈值 0.20 不亮）。

        反向压测：把 PEER_WARN 换回 0.20，本例必败。
        """
        _seed_fund('000001', '同类靠后', 100.0)
        _seed_metrics('000001', max_drawdown=-5.0, fund_type_id=1)
        import app.services.fund.fund_checkup as fc

        monkeypatch.setattr(fc, 'peer_percentiles_for', lambda db, codes: {'000001': {'sharpe': 15.0}})
        with closing(market_session_factory()()) as db:
            result = build_checkup(db, holding=['000001'], watchlist=[])
        item = result['items'][0]
        assert '同类表现靠后' in item['labels']
        assert item['is_abnormal']

    def test_abnormal_items_sorted_first(self):
        """异常优先排序：代码在前但纯缺数据的基金，必须排在代码在后的异常基金之后。"""
        _seed_fund('999999', '异常基金', 1.0)
        _seed_metrics('999999', max_drawdown=-35.0)
        with closing(market_session_factory()()) as db:
            result = build_checkup(db, holding=['000001', '999999'], watchlist=[])
        symbols = [item['symbol'] for item in result['items']]
        assert symbols == ['999999', '000001']
        assert result['items'][0]['is_abnormal'] is True
        assert result['items'][1]['is_abnormal'] is False
        assert result['coverage']['abnormal'] == 1

    def test_wrong_caliber_is_missing_not_zero(self):
        _seed_metrics('000001', basis='distorted')
        with closing(market_session_factory()()) as db:
            result = build_checkup(db, holding=['000001'], watchlist=[])
        assert result['items'][0]['data_status'] == 'missing'
        assert result['items'][0]['metrics']['sharpe'] is None


class TestHoldingsByFund:
    """user 域持仓汇总：只认 active 基金持仓，跨账户/跨日期合并。"""

    def test_aggregates_across_accounts(self, db, make_position):
        make_position(
            symbol='000001',
            asset_type='fund',
            account_name='天天基金',
            quantity=100.0,
            avg_price=1.0,
            current_price=1.2,
            confirm_date=date(2026, 1, 1),
        )
        make_position(
            symbol='000001',
            asset_type='fund',
            account_name='支付宝',
            quantity=50.0,
            avg_price=1.2,
            current_price=1.2,
            confirm_date=date(2026, 2, 1),
        )
        summary = holdings_by_fund(db, family_id=1, today=date(2026, 3, 1))['000001']
        assert summary['market_value'] == pytest.approx(180.0)
        assert summary['pnl'] == pytest.approx(20.0)
        assert summary['pnl_percent'] == pytest.approx(12.5)
        assert summary['quantity'] == pytest.approx(150.0)
        assert summary['cost_price'] == pytest.approx(1.0667)
        assert set(summary['accounts']) == {'天天基金', '支付宝'}
        # 最早确认日起算持有天数（2026-01-01 → 2026-03-01 = 59 天）
        assert summary['holding_days'] == 59

    def test_excludes_cleared_and_shadow(self, db, make_position):
        make_position(
            symbol='000001',
            asset_type='fund',
            account_name='天天基金',
            quantity=100.0,
            avg_price=1.0,
            current_price=1.2,
        )
        make_position(
            symbol='000002',
            asset_type='fund',
            account_name='天天基金',
            quantity=0,
            avg_price=1.0,
            current_price=1.2,
            ownership_status='cleared',
        )
        make_position(
            symbol='000009',
            asset_type='fund',
            account_name='基金E账户',
            quantity=100.0,
            avg_price=1.0,
            current_price=1.2,
            ownership_status='shadow',
        )
        summary = holdings_by_fund(db, family_id=1)
        assert '000001' in summary
        assert '000002' not in summary
        assert '000009' not in summary

    def test_only_fund_asset_type_and_family_scope(self, db, make_position):
        make_position(
            symbol='600519',
            asset_type='stock',
            account_name='券商',
            quantity=100.0,
            avg_price=10.0,
            current_price=12.0,
        )
        make_position(
            symbol='000001',
            asset_type='fund',
            account_name='别人家',
            quantity=100.0,
            avg_price=1.0,
            current_price=1.2,
            family_id=2,
        )
        assert holdings_by_fund(db, family_id=1) == {}

    def test_none_family_returns_empty(self, db):
        assert holdings_by_fund(db, family_id=None) == {}

    def test_build_checkup_attaches_holding_only_for_held_items(self, db, make_position):
        make_position(
            symbol='000001',
            asset_type='fund',
            account_name='天天基金',
            quantity=100.0,
            avg_price=1.0,
            current_price=1.2,
        )
        holdings = holdings_by_fund(db, family_id=1)
        with closing(market_session_factory()()) as market_db:
            result = build_checkup(
                market_db,
                holding=['000001'],
                watchlist=['000001', '000002'],
                holdings=holdings,
            )
        by_symbol = {item['symbol']: item for item in result['items']}
        assert by_symbol['000001']['source'] == 'both'
        assert by_symbol['000001']['holding']['market_value'] == pytest.approx(120.0)
        assert by_symbol['000002']['source'] == 'watchlist'
        assert by_symbol['000002']['holding'] is None

    def test_explicit_symbols_have_no_holding(self, db, make_position):
        make_position(
            symbol='000001',
            asset_type='fund',
            account_name='天天基金',
            quantity=100.0,
            avg_price=1.0,
            current_price=1.2,
        )
        with closing(market_session_factory()()) as market_db:
            result = build_checkup(market_db, holding=[], watchlist=['000001'])
        assert result['items'][0]['holding'] is None

    def test_weight_is_share_of_investment_total(self, db, make_position):
        """占比分母是投资类总市值（与自选页同源），不是本表合计；盈利时拖累为 0。"""
        make_position(
            symbol='000001',
            asset_type='fund',
            account_name='天天基金',
            quantity=100.0,
            avg_price=1.0,
            current_price=1.2,
        )
        summary = holdings_by_fund(db, family_id=1, investment_total_mv=1000.0)['000001']
        assert summary['market_value'] == pytest.approx(120.0)
        assert summary['weight_pct'] == pytest.approx(12.0)
        assert summary['loss_drag_pct'] == pytest.approx(0.0)

    def test_loss_drag_is_portfolio_share_not_own_return(self, db, make_position):
        """3 元仓位跌 46% 对组合几乎无影响：拖累按组合占比算，不按自身收益率。"""
        make_position(
            symbol='000002',
            asset_type='fund',
            account_name='天天基金',
            quantity=100.0,
            avg_price=1.0,
            current_price=0.5,
        )
        # 市值 50、成本 100 → 亏 50；投资类总市值 10000 → 权重 0.5%、拖累 0.5%
        summary = holdings_by_fund(db, family_id=1, investment_total_mv=10000.0)['000002']
        assert summary['pnl'] == pytest.approx(-50.0)
        assert summary['weight_pct'] == pytest.approx(0.5)
        assert summary['loss_drag_pct'] == pytest.approx(0.5)

    def test_missing_denominator_leaves_ratio_null(self, db, make_position):
        """分母未知时不猜、不拿本表合计顶替：比例留空（不是 0）。"""
        make_position(
            symbol='000001',
            asset_type='fund',
            account_name='天天基金',
            quantity=100.0,
            avg_price=1.0,
            current_price=1.2,
        )
        summary = holdings_by_fund(db, family_id=1)['000001']
        assert summary['weight_pct'] is None
        assert summary['loss_drag_pct'] is None

    def test_zero_or_negative_denominator_is_unknown(self, db, make_position):
        make_position(
            symbol='000001',
            asset_type='fund',
            account_name='天天基金',
            quantity=100.0,
            avg_price=1.0,
            current_price=1.2,
        )
        for bad in (0, -5.0, None):
            summary = holdings_by_fund(db, family_id=1, investment_total_mv=bad)['000001']
            assert summary['weight_pct'] is None


class TestInvestmentTotalMv:
    """分母与自选页同源：走 summary_service 的「投资理财」切片。"""

    def test_reads_investment_slice_and_excludes_cash_equivalents(self, db, make_position):
        make_position(
            symbol='000001',
            asset_type='fund',
            account_name='天天基金',
            quantity=100.0,
            avg_price=1.0,
            current_price=1.2,
        )
        make_position(
            symbol='003003',
            asset_type='money_fund',
            account_name='天天基金',
            quantity=1000.0,
            avg_price=1.0,
            current_price=1.0,
        )
        assert investment_total_market_value(db, 1) == pytest.approx(120.0)

    def test_none_family_or_empty_portfolio_is_none(self, db):
        assert investment_total_market_value(db, None) is None
        assert investment_total_market_value(db, 1) is None


class TestHoldingLabels:
    """持仓维度标签：大仓位浮亏 / 浮亏拖累较大（#3724 补充）。"""

    def _holding(self, **over):
        base = {
            'market_value': 120.0,
            'pnl': 20.0,
            'pnl_percent': 20.0,
            'weight_pct': 10.0,
            'loss_drag_pct': 0.0,
            'quantity': 100.0,
            'cost_price': 1.0,
            'accounts': ['天天基金'],
            'holding_days': 30,
        }
        base.update(over)
        return base

    def test_heavy_losing_position_gets_label(self):
        from app.services.fund.fund_checkup import _holding_labels

        assert _holding_labels(self._holding(pnl=-50.0, weight_pct=HOLDING_HEAVY_PCT)) == ['大仓位浮亏']

    def test_small_losing_position_is_not_heavy(self):
        from app.services.fund.fund_checkup import _holding_labels

        assert _holding_labels(self._holding(pnl=-50.0, weight_pct=HOLDING_HEAVY_PCT - 0.01)) == []

    def test_big_loss_drag_gets_label_even_with_small_weight(self):
        from app.services.fund.fund_checkup import _holding_labels

        # 仓位只有 2%，但亏掉组合的 1% → 拖累大，权重不大
        holding = self._holding(pnl=-100.0, weight_pct=2.0, loss_drag_pct=1.0)
        assert _holding_labels(holding) == ['浮亏拖累较大']

    def test_profitable_position_gets_no_loss_label(self):
        from app.services.fund.fund_checkup import _holding_labels

        holding = self._holding(pnl=50.0, weight_pct=30.0, loss_drag_pct=0.0)
        assert _holding_labels(holding) == []

    def test_missing_weight_does_not_claim_heavy_position(self):
        from app.services.fund.fund_checkup import _holding_labels

        # 分母未知（weight_pct=None）但拖累字段有值：只报能证明的那条
        holding = self._holding(pnl=-100.0, weight_pct=None, loss_drag_pct=HOLDING_LOSS_DRAG_PCT)
        assert _holding_labels(holding) == ['浮亏拖累较大']

    def test_build_checkup_merges_holding_labels_into_abnormal(self, db, make_position):
        """持仓标签必须进 abnormal_labels / is_abnormal，默认「需要关注」组才看得到。"""
        make_position(
            symbol='000001',
            asset_type='fund',
            account_name='天天基金',
            quantity=100.0,
            avg_price=1.0,
            current_price=0.8,
        )
        holdings = holdings_by_fund(db, family_id=1, investment_total_mv=1000.0)
        with closing(market_session_factory()()) as market_db:
            result = build_checkup(
                market_db,
                holding=['000001'],
                watchlist=[],
                holdings=holdings,
            )
        item = result['items'][0]
        # 市值 80、成本 100 → 权重 8%（≥5%）且亏 20（拖累 2%）
        assert item['holding']['weight_pct'] == pytest.approx(8.0)
        assert item['abnormal_labels'] == ['大仓位浮亏', '浮亏拖累较大']
        assert item['is_abnormal'] is True
        assert item['labels'][0] == '大仓位浮亏'

    def test_watch_only_item_has_no_holding_labels(self, db):
        with closing(market_session_factory()()) as market_db:
            result = build_checkup(market_db, holding=[], watchlist=['000001'])
        item = result['items'][0]
        assert item['holding'] is None
        assert '大仓位浮亏' not in item['abnormal_labels']
        assert '浮亏拖累较大' not in item['abnormal_labels']


class TestEndpoint:
    def test_anonymous_returns_empty_honest_state(self, client):
        resp = client.get(f'{URL}?symbols=MGR_x')
        assert resp.status_code == 200
        body = resp.get_json()['data']
        assert body['items'] == []
        assert body['coverage']['requested'] == 0

    def test_explicit_symbols_query_has_no_holding(self, client, db, make_position):
        make_position(
            symbol='000001',
            asset_type='fund',
            account_name='天天基金',
            quantity=100.0,
            avg_price=1.0,
            current_price=1.2,
        )
        resp = client.get(f'{URL}?symbols=000001')
        assert resp.status_code == 200
        item = resp.get_json()['data']['items'][0]
        assert item['symbol'] == '000001'
        assert item['source'] == 'watchlist'
        assert item['holding'] is None

    def test_authenticated_endpoint_attaches_holding(self, client, db, make_position):
        from app.domains.families.models import Family
        from app.domains.users.models import User

        if db.query(Family).filter(Family.id == 1).first() is None:
            db.add(Family(id=1, name='测试家庭1'))
            db.flush()
        user = User(
            supabase_id='fund-checkup-user',
            family_id=1,
            role='member',
            username='fund_checkup_user',
            is_active=1,
        )
        db.add(user)
        db.commit()
        make_position(
            symbol='000001',
            asset_type='fund',
            account_name='天天基金',
            quantity=100.0,
            avg_price=1.0,
            current_price=1.2,
        )
        resp = client.get(URL, headers={'X-User-Id': str(user.id)})
        assert resp.status_code == 200
        item = resp.get_json()['data']['items'][0]
        assert item['symbol'] == '000001'
        assert item['source'] == 'holding'
        assert item['holding']['market_value'] == pytest.approx(120.0)
