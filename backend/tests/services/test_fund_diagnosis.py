# -*- coding: utf-8 -*-
"""#1942 基金诊断证据卡：红旗阈值 / 基准偏离三层 / 持有成本账 / 同源一致性。

纯函数用合成输入断言边界；集成用例在临时市场库里造基金 + 净值 + 基准 + 经理 +
持仓 + 费率，验证与 ``build_fund_performance`` 逐位同源、缺数如实降级。
"""

from __future__ import annotations

from contextlib import closing
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from app.core.db_factory import market_session_factory
from app.core.time_utils import today_shanghai
from app.domains.funds.models import (
    DailyWorth,
    FeeRatio,
    Fund,
    FundCompany,
    FundHolding,
    FundManager,
    FundScaleHistory,
    FundType,
    Manager,
    ManagerTenure,
    PurchaseRule,
    RedeemRule,
)
from app.domains.indices.models import IndexDaily
from app.services.fund.fund_diagnosis import (
    DISCLAIMER,
    _concentration_layer,
    _position_layer,
    build_fund_diagnosis,
    cumulative_excess_pct,
    current_tenure_days,
    evaluate_red_flags,
    manager_change_events,
)
from app.services.fund.fund_fee_ledger import ac_balance_days, build_fee_ledger, short_term_redeem_penalty
from app.services.fund.fund_performance import build_fund_performance
from app.services.fund.fund_service import FundService

CODE = '900001'
BENCH = '885001.WI'


@pytest.fixture(autouse=True)
def _clean():
    def purge():
        with closing(market_session_factory()()) as db:
            db.query(FeeRatio).filter(FeeRatio.fund_code == CODE).delete(synchronize_session=False)
            db.query(FundScaleHistory).filter(FundScaleHistory.fund_code == CODE).delete(synchronize_session=False)
            db.query(FundHolding).filter(FundHolding.fund_code == CODE).delete(synchronize_session=False)
            db.query(DailyWorth).filter(DailyWorth.fund_code == CODE).delete(synchronize_session=False)
            db.query(IndexDaily).filter(IndexDaily.index_code == BENCH).delete(synchronize_session=False)
            fund_ids = [row[0] for row in db.query(Fund.id).filter(Fund.fund_code == CODE).all()]
            if fund_ids:
                db.query(ManagerTenure).filter(ManagerTenure.fund_id.in_(fund_ids)).delete(synchronize_session=False)
                db.query(FundManager).filter(FundManager.fund_id.in_(fund_ids)).delete(synchronize_session=False)
            db.query(Fund).filter(Fund.fund_code == CODE).delete(synchronize_session=False)
            db.query(Manager).filter(Manager.mgr_code == '9001M1').delete(synchronize_session=False)
            db.commit()

    purge()
    yield
    purge()


def _seed_fund(
    code: str = CODE,
    *,
    scale: float = 10.0,
    equity_position: float | None = 85.0,
    create_time: date | None = date(2020, 1, 1),
):
    with closing(market_session_factory()()) as db:
        ft = db.query(FundType).filter_by(name='混合型-偏股').first()
        if ft is None:
            ft = FundType(name='混合型-偏股')
            db.add(ft)
            db.flush()
        company = db.query(FundCompany).filter_by(code='9001').first()
        if company is None:
            company = FundCompany(code='9001', name='测试基金公司')
            db.add(company)
            db.flush()
        fund = Fund(
            fund_code=code,
            name='测试诊断基金',
            fund_type_id=ft.id,
            company_id=company.id,
            scale=scale,
            equity_position=equity_position,
            equity_position_period='2026Q3',
            create_time=create_time,
            benchmark='沪深300指数收益率×95%+银行活期存款利率×5%',
        )
        db.add(fund)
        db.commit()
        return fund.id, company.id


def _seed_series(code: str = CODE, days: int = 130):
    today = today_shanghai()
    dates = []
    d = today - timedelta(days=days * 2)
    while len(dates) < days:
        if d.weekday() < 5:
            dates.append(d)
        d += timedelta(days=1)
    with closing(market_session_factory()()) as db:
        for i, day in enumerate(dates):
            nav = round(1.0 + i * 0.003, 4)
            db.add(DailyWorth(fund_code=code, date=day, acc_nav=nav, unit_nav=nav))
            db.add(IndexDaily(index_code=BENCH, trade_date=day, close=round(1000 + i * 2.0, 4)))
        db.commit()


def _seed_manager(fund_id: int, *, name: str = '张三', start: date | None = None, current: bool = True, end=None):
    with closing(market_session_factory()()) as db:
        mgr = db.query(Manager).filter_by(mgr_code='9001M1').first()
        if mgr is None:
            mgr = Manager(mgr_code='9001M1', name=name)
            db.add(mgr)
            db.flush()
        db.add(FundManager(fund_id=fund_id, mgr_id=mgr.id))
        db.add(
            ManagerTenure(
                fund_id=fund_id,
                mgr_id=mgr.id,
                start_date=start or date(2020, 1, 1),
                end_date=end,
                current=current,
                source='test',
            )
        )
        db.commit()


def _seed_holdings(code: str = CODE, ratios=None):
    ratios = ratios if ratios is not None else [9, 8, 7, 6, 5, 4, 3, 2, 1, 1]
    with closing(market_session_factory()()) as db:
        for idx, ratio in enumerate(ratios, 1):
            db.add(
                FundHolding(
                    fund_code=code,
                    report_period='2026Q3',
                    report_date=date(2026, 9, 30),
                    holding_basis='top10',
                    stock_code=f'60{idx:04d}',
                    stock_name=f'股票{idx}',
                    ratio=ratio,
                    rank=idx,
                    source='test',
                )
            )
        db.commit()


def _seed_fees(code: str = CODE):
    with closing(market_session_factory()()) as db:
        purchase = PurchaseRule(start_quota=0, end_quota=100_000_00)
        r1 = RedeemRule(start_day=0, end_day=7)
        r2 = RedeemRule(start_day=7, end_day=None)
        db.add_all([purchase, r1, r2])
        db.flush()
        db.add(FeeRatio(fund_code=code, fee_type='purchase', rate=0.015, purchase_rule_id=purchase.id))
        db.add(FeeRatio(fund_code=code, fee_type='redeem', rate=0.015, redeem_rule_id=r1.id))
        db.add(FeeRatio(fund_code=code, fee_type='redeem', rate=0.0, redeem_rule_id=r2.id))
        db.commit()


def _seed_scale_history(code: str = CODE, rows=None):
    """季频规模/份额（**降序**传）：默认 4 期前 10 亿份 → 期末 20 亿份（+100%）。"""
    rows = rows if rows is not None else [(20.0, 40.0), (15.0, 30.0), (12.0, 24.0), (11.0, 22.0), (10.0, 20.0)]
    with closing(market_session_factory()()) as db:
        for idx, (shares, assets) in enumerate(rows):
            db.add(
                FundScaleHistory(
                    fund_code=code,
                    report_date=date(2025, 12 - idx * 3, 30) if idx < 4 else date(2024, 12, 31),
                    total_shares=shares,
                    net_assets=assets,
                    source='test',
                )
            )
        db.commit()


# ── 红旗阈值 ──────────────────────────────────────────────────────────────


def test_manager_change_boundary_and_new_fund_exclusion():
    today = date(2026, 12, 22)
    old_fund = date(2020, 1, 1)
    t_recent = SimpleNamespace(start_date=today - timedelta(days=179), end_date=None, current=True)
    t_boundary = SimpleNamespace(start_date=today - timedelta(days=180), end_date=None, current=True)
    t_old = SimpleNamespace(start_date=today - timedelta(days=181), end_date=None, current=True)
    assert manager_change_events([(t_recent, '甲')], old_fund, today)['changed'] is True
    assert manager_change_events([(t_boundary, '甲')], old_fund, today)['changed'] is True
    assert manager_change_events([(t_old, '甲')], old_fund, today)['changed'] is False
    # 刚成立 ≤180 天的基金，首任经理上任不算变更
    assert manager_change_events([(t_recent, '甲')], today - timedelta(days=60), today)['changed'] is False


def test_current_tenure_days_only_current():
    today = date(2026, 12, 22)
    rows = [
        (SimpleNamespace(start_date=date(2026, 1, 1), end_date=None, current=True), '甲'),
        (SimpleNamespace(start_date=date(2020, 1, 1), end_date=date(2021, 1, 1), current=False), '乙'),
    ]
    assert current_tenure_days(rows, today) == [(today - date(2026, 1, 1)).days]


def test_red_flag_thresholds():
    base = {
        'today': date(2026, 12, 22),
        'create_date': date(2020, 1, 1),
        'manager_change': {'changed': False, 'events': []},
        'current_tenure_days': [1000],
    }
    assert [f['id'] for f in evaluate_red_flags({**base, 'scale': 0.49})] == ['RF3']
    assert [f['id'] for f in evaluate_red_flags({**base, 'scale': 0.5})] == ['RF3b']
    assert [f['id'] for f in evaluate_red_flags({**base, 'scale': 2.0})] == []
    assert [
        f['id'] for f in evaluate_red_flags({**base, 'tracking_error_annual': 8.0, 'information_ratio': -0.1})
    ] == []
    assert [
        f['id'] for f in evaluate_red_flags({**base, 'tracking_error_annual': 8.01, 'information_ratio': -0.1})
    ] == ['RF5']
    assert [f['id'] for f in evaluate_red_flags({**base, 'interval_excess_pct': -10.0})] == []
    assert [f['id'] for f in evaluate_red_flags({**base, 'interval_excess_pct': -10.01})] == ['RF8']
    assert [f['id'] for f in evaluate_red_flags({**base, 'max_drawdown': -30.0})] == ['RF-DD']
    assert [f['id'] for f in evaluate_red_flags({**base, 'create_date': date(2026, 1, 1)})] == ['RF0']
    flags = evaluate_red_flags({**base, 'scale': 0.2, 'interval_excess_pct': -15.0, 'max_drawdown': -40.0})
    assert [f['level'] for f in flags] == ['high', 'high', 'mid']


def test_rf2_scale_surge_flag_from_ctx():
    """RF2 规模暴增：份额 4 期 +100% 且期末净资产 ≥ 2 亿元 ⇒ 出一面 mid 旗。"""
    base = {
        'today': date(2026, 12, 22),
        'create_date': date(2020, 1, 1),
        'manager_change': {'changed': False, 'events': []},
        'current_tenure_days': [1000],
    }
    surge = {
        'available': True,
        'triggered': True,
        'share_growth_pct': 100.0,
        'base_shares_yi': 10.0,
        'latest_shares_yi': 20.0,
        'latest_net_assets_yi': 40.0,
        'lookback_quarters': 4,
        'threshold_pct': 100.0,
    }
    flags = evaluate_red_flags({**base, 'scale_surge': surge})
    assert [f['id'] for f in flags] == ['RF2']
    assert flags[0]['level'] == 'mid'
    assert flags[0]['evidence']['share_growth_pct'] == 100.0

    # 未触发 / 不可算 / 缺项 → 不出旗（不把「没数据」写成「没暴增」，也不写「暴增」）
    assert evaluate_red_flags({**base, 'scale_surge': {**surge, 'triggered': False}}) == []
    assert evaluate_red_flags({**base, 'scale_surge': {'available': False, 'triggered': False}}) == []
    assert evaluate_red_flags(base) == []


def test_manager_change_flag_maps_to_checkup_label():
    flags = evaluate_red_flags(
        {
            'today': date(2026, 12, 22),
            'create_date': date(2020, 1, 1),
            'manager_change': {
                'changed': True,
                'events': [{'manager': '甲', 'event': 'appointed', 'date': '2026-12-01'}],
            },
            'current_tenure_days': [20],
        }
    )
    assert len(flags) == 1
    assert flags[0]['id'] == 'RF1'
    assert flags[0]['checkup_label'] == '在管经理任期较短'


def test_tenure_short_flag_only_when_all_current_short():
    today = date(2026, 12, 22)
    base = {'today': today, 'create_date': date(2020, 1, 1), 'manager_change': {'changed': False}}
    one = evaluate_red_flags({**base, 'current_tenure_days': [100]})
    assert [f['id'] for f in one] == ['RF1b']
    mixed = evaluate_red_flags({**base, 'current_tenure_days': [100, 500]})
    assert mixed == []


# ── 基准偏离 ──────────────────────────────────────────────────────────────


def test_cumulative_excess_pct_common_dates():
    d0 = date(2026, 1, 1)
    fund = [(d0, 1.0), (d0 + timedelta(days=1), 1.2), (d0 + timedelta(days=2), 1.5)]
    bench = [(d0, 100.0), (d0 + timedelta(days=2), 120.0)]
    # 共同日 d0 → d2：基金 +50%，基准 +20%，超额 = 1.5/1.2 - 1 = +25%
    assert cumulative_excess_pct(fund, bench) == 25.0
    assert cumulative_excess_pct([(d0, 1.0)], bench) is None
    assert cumulative_excess_pct(fund, bench, min_points=10) is None


def test_position_deviation_boundaries():
    at_edge = _position_layer(85.0, BENCH, '2026Q3')  # 偏股混合参考 80 → +5
    assert at_edge['available'] is True
    assert at_edge['deviation_pct'] == 5.0
    assert at_edge['verdict'] == '贴近基准参考'
    high = _position_layer(86.0, BENCH, '2026Q3')
    assert high['verdict'].startswith('高于基准参考 6.0pp')
    low = _position_layer(70.0, BENCH, '2026Q3')
    assert low['verdict'].startswith('低于基准参考 10.0pp')
    missing = _position_layer(None, BENCH, '2026Q3')
    assert missing['available'] is False
    assert missing['fund_equity_pct'] is None
    assert missing['deviation_pct'] is None


def test_concentration_layer_cr10_and_missing_ratio():
    detail = {
        'holdings': {
            'rows': [{'rank': i, 'ratio': r} for i, r in enumerate([9, 8, 7, 6, 5, 4, 3, 2, 1, 1], 1)],
            'basis': 'top10',
            'basis_label': '季报前十大',
            'report_period': '2026Q3',
            'report_date': '2026-09-30',
        }
    }
    layer = _concentration_layer(detail, '000300.SH')
    assert layer['available'] is True
    assert layer['fund_cr10_pct'] == 46.0
    assert layer['benchmark_cr10_ref_pct'] == 20.0
    assert layer['deviation_pct'] == 26.0
    assert layer['basis'] == 'top10'

    dirty = {'holdings': {**detail['holdings'], 'rows': [{'rank': 1, 'ratio': None}]}}
    missing = _concentration_layer(dirty, '000300.SH')
    assert missing['available'] is False
    assert missing['fund_cr10_pct'] is None
    assert '缺失' in missing['reason']
    no_rows = _concentration_layer({'holdings': {'rows': []}}, '000300.SH')
    assert no_rows['available'] is False


# ── 持有成本账 ────────────────────────────────────────────────────────────


def test_short_term_redeem_penalty_and_ac_balance():
    redeem = [{'start_day': 0, 'end_day': 7, 'rate': 0.015}, {'start_day': 7, 'end_day': None, 'rate': 0}]
    short = short_term_redeem_penalty(redeem)
    assert short['available'] is True
    assert short['applies'] is True
    assert short['rate'] == 0.015
    assert short['threshold_days'] == 7
    assert short_term_redeem_penalty([{'start_day': 7, 'end_day': None, 'rate': 0}])['applies'] is False
    assert ac_balance_days(0.015, 0.004) == 1368.8
    assert ac_balance_days(0.015, 0.0) is None
    assert ac_balance_days(None, 0.004) is None
    assert ac_balance_days(0.0, 0.004) is None


def test_fee_ledger_uses_existing_tiers_and_degrades_missing_annual_fees():
    _seed_fund()
    _seed_fees()
    with closing(market_session_factory()()) as db:
        data = build_fund_diagnosis(db, CODE, today=today_shanghai())
    fee = data['fee_ledger']
    assert fee['available'] is True
    assert [t['start_day'] for t in fee['redeem']] == [0, 7]
    assert fee['short_term_redeem']['applies'] is True
    assert fee['annual_cost']['available'] is False
    assert fee['annual_cost']['management_fee'] is None
    assert fee['annual_cost']['total_annual_rate'] is None
    assert fee['ac_balance']['available'] is False
    assert fee['ac_balance']['balance_days'] is None


def _seed_operating_fees(*, management=0.005, custody=0.001, sales=0.004):
    with closing(market_session_factory()()) as db:
        for fee_type, rate in (
            ('management', management),
            ('custody', custody),
            ('sales_service', sales),
        ):
            db.add(FeeRatio(fund_code=CODE, fee_type=fee_type, rate=rate))
        db.commit()


def test_fee_ledger_computes_annual_cost_and_ac_balance_from_operating_fees():
    _seed_fund()
    _seed_fees()
    _seed_operating_fees()
    with closing(market_session_factory()()) as db:
        data = build_fund_diagnosis(db, CODE, today=today_shanghai())
    fee = data['fee_ledger']
    annual = fee['annual_cost']
    assert annual['available'] is True
    assert annual['management_fee_pct'] == 0.5
    assert annual['custody_fee_pct'] == 0.1
    assert annual['sales_service_fee_pct'] == 0.4
    assert annual['total_annual_rate_pct'] == 1.0
    balance = fee['ac_balance']
    assert balance['available'] is True
    assert balance['balance_days'] == 1368.8


def test_fee_ledger_ac_balance_not_applicable_for_a_share():
    _seed_fund()
    _seed_fees()
    _seed_operating_fees(sales=0.0)
    with closing(market_session_factory()()) as db:
        data = build_fund_diagnosis(db, CODE, today=today_shanghai())
    fee = data['fee_ledger']
    assert fee['annual_cost']['available'] is True
    assert fee['annual_cost']['total_annual_rate_pct'] == 0.6
    assert fee['ac_balance']['available'] is False
    assert '无销售服务费' in fee['ac_balance']['reason']


def test_fee_ledger_available_with_operating_fees_only():
    """货币基金等无申购/赎回阶梯，仅有运作费用时费用账仍可用"""
    _seed_fund()
    _seed_operating_fees()
    with closing(market_session_factory()()) as db:
        fee = build_fee_ledger(db, CODE, FundService.get_fund_fee_rates(db, CODE))
    assert fee['available'] is True
    assert fee['purchase'] == []
    assert fee['redeem'] == []
    assert fee['annual_cost']['available'] is True


# ── 集成：与业绩接口逐位同源 ──────────────────────────────────────────────


def test_build_fund_diagnosis_matches_performance_and_has_block_envelopes(monkeypatch):
    monkeypatch.setenv('FUND_NAV_ON_DEMAND_ENABLED', '0')
    fund_id, _ = _seed_fund()
    _seed_series()
    _seed_manager(fund_id, start=date(2020, 1, 1))
    _seed_holdings()
    _seed_fees()

    with closing(market_session_factory()()) as db:
        data = build_fund_diagnosis(db, CODE, today=today_shanghai())
        perf = build_fund_performance(db, CODE)

    assert data is not None
    assert data['disclaimer'] == DISCLAIMER
    for block_name in ('risk_snapshot', 'red_flags', 'benchmark_deviation', 'fee_ledger', 'scenario'):
        block = data[block_name]
        assert {'available', 'reason', 'source', 'as_of', 'age_note'} <= set(block), block_name

    risk = data['risk_snapshot']
    assert risk['available'] is True
    assert risk['sharpe'] == perf['sharpe']
    assert risk['max_drawdown'] == perf['max_drawdown']
    assert risk['tracking_error_annual'] == perf['benchmark']['tracking_error_annual']
    assert risk['information_ratio'] == perf['benchmark']['information_ratio']

    bench_dev = data['benchmark_deviation']
    assert bench_dev['benchmark']['contract_text'].startswith('沪深300指数收益率')
    assert bench_dev['benchmark']['name'] == '万得偏股混合型基金指数'
    for layer in bench_dev['layers'].values():
        assert {'available', 'reason', 'source', 'as_of', 'age_note'} <= set(layer)
    assert bench_dev['layers']['position']['fund_equity_pct'] == 85.0
    assert bench_dev['layers']['concentration']['fund_cr10_pct'] == 46.0
    assert bench_dev['layers']['tracking']['available'] is True
    assert bench_dev['layers']['tracking']['tracking_error_annual'] == perf['benchmark']['tracking_error_annual']


def test_diagnosis_rf2_and_unavailable_checks_dynamic(monkeypatch):
    """无规模史 ⇒ unavailable_checks 挂 RF2；有规模史（+100%）⇒ 出 RF2 旗且不再挂 unavailable。"""
    monkeypatch.setenv('FUND_NAV_ON_DEMAND_ENABLED', '0')
    fund_id, _ = _seed_fund()
    _seed_series()
    _seed_manager(fund_id, start=date(2020, 1, 1))
    _seed_holdings()
    _seed_fees()

    with closing(market_session_factory()()) as db:
        data = build_fund_diagnosis(db, CODE, today=today_shanghai())
    red = data['red_flags']
    assert [c['id'] for c in red['unavailable_checks']] == ['RF2']
    assert '规模' in red['unavailable_checks'][0]['reason']
    assert red['items'] == []

    _seed_scale_history()
    with closing(market_session_factory()()) as db:
        data = build_fund_diagnosis(db, CODE, today=today_shanghai())
    red = data['red_flags']
    assert red['unavailable_checks'] == []
    assert [f['id'] for f in red['items']] == ['RF2']
    assert red['items'][0]['evidence']['latest_shares_yi'] == 20.0


# ── 端点 ──────────────────────────────────────────────────────────────────


def _grant_diagnosis(db):
    """为测试家庭授予 pro-diagnosis 权益（2026-12-23 起基金体检是 Pro 模块）。"""
    from datetime import datetime

    from app.domains.entitlements.models import Entitlement

    db.merge(
        Entitlement(
            family_id=1,
            feature='pro-diagnosis',
            granted=True,
            granted_at=datetime.utcnow(),
            source='test',
        )
    )
    db.commit()


def test_diagnosis_endpoint_ok_and_404(client, db, monkeypatch):
    monkeypatch.setenv('FUND_NAV_ON_DEMAND_ENABLED', '0')
    _grant_diagnosis(db)
    _seed_fund()
    _seed_series()
    resp = client.get('/api/products/pro-diagnosis/', query_string={'symbol': CODE})
    assert resp.status_code == 200
    body = resp.get_json()['data']
    assert body['fund_code'] == CODE
    assert body['disclaimer'] == DISCLAIMER
    miss = client.get('/api/products/pro-diagnosis/', query_string={'symbol': '999999'})
    assert miss.status_code == 404


def test_diagnosis_endpoint_requires_pro_entitlement(client):
    """未开通家庭 → 403 + error_code=1007（付费墙在后端，不靠 UI 藏）。"""
    _seed_fund()
    resp = client.get('/api/products/pro-diagnosis/', query_string={'symbol': CODE})
    assert resp.status_code == 403
    body = resp.get_json()
    assert body['error_code'] == 1007
    assert body['data']['feature'] == 'pro-diagnosis'


def test_agent_tool_fund_diagnosis_projection(monkeypatch):
    monkeypatch.setenv('FUND_NAV_ON_DEMAND_ENABLED', '0')
    from app.services.ai_recognizer.tools import ToolExecutor

    fund_id, _ = _seed_fund()
    _seed_series()
    _seed_manager(fund_id, start=date(2020, 1, 1))
    _seed_holdings()
    _seed_fees()

    r = ToolExecutor.run('get_fund_diagnosis', {'fund_code': CODE})
    assert r['status'] == 'success'
    data = r['data']
    assert data['found'] is True
    assert data['disclaimer'] == DISCLAIMER
    assert data['red_flags']['items'] == []
    assert data['benchmark_deviation']['position']['fund_equity_pct'] == 85.0
    assert data['fee_ledger']['annual_cost']['available'] is False
    miss = ToolExecutor.run('get_fund_diagnosis', {'fund_code': '999999'})
    assert miss['status'] == 'success'
    assert miss['data']['found'] is False
