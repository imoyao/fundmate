# -*- coding: utf-8 -*-
"""#1943 P0 组合同源集中：阈值边界 / 组内≥2 只 / 覆盖率 / 降级。"""

from __future__ import annotations

from app.domains.funds.models import Fund, FundCompany, FundManager, Manager
from app.services.portfolio_source_concentration import (
    COMPANY_RED_PCT,
    COMPANY_YELLOW_PCT,
    MANAGER_RED_PCT,
    MANAGER_YELLOW_PCT,
    aggregate_concentration_groups,
    build_portfolio_source_concentration,
    concentration_level,
)


def test_concentration_level_strict_boundaries():
    assert concentration_level(40.01, MANAGER_RED_PCT, MANAGER_YELLOW_PCT) == 'red'
    assert concentration_level(40.0, MANAGER_RED_PCT, MANAGER_YELLOW_PCT) == 'yellow'
    assert concentration_level(25.01, MANAGER_RED_PCT, MANAGER_YELLOW_PCT) == 'yellow'
    assert concentration_level(25.0, MANAGER_RED_PCT, MANAGER_YELLOW_PCT) == 'ok'
    assert concentration_level(60.01, COMPANY_RED_PCT, COMPANY_YELLOW_PCT) == 'red'
    assert concentration_level(40.01, COMPANY_RED_PCT, COMPANY_YELLOW_PCT) == 'yellow'
    assert concentration_level(None, COMPANY_RED_PCT, COMPANY_YELLOW_PCT) == 'unknown'


def test_aggregate_groups_requires_at_least_two_funds():
    fund_a = {'fund_code': 'A', 'name': '基金A', 'market_value_cents': 300, 'weight_pct': 30.0}
    fund_b = {'fund_code': 'B', 'name': '基金B', 'market_value_cents': 200, 'weight_pct': 20.0}
    fund_c = {'fund_code': 'C', 'name': '基金C', 'market_value_cents': 500, 'weight_pct': 50.0}
    groups = aggregate_concentration_groups(
        [('m1', '经理甲', fund_a), ('m1', '经理甲', fund_b), ('m2', '经理乙', fund_c)],
        red_pct=MANAGER_RED_PCT,
        yellow_pct=MANAGER_YELLOW_PCT,
        label_key='同一基金经理',
    )
    assert [g['group_id'] for g in groups] == ['m1']
    assert groups[0]['exposure_pct'] == 50.0
    assert groups[0]['fund_count'] == 2
    assert groups[0]['level'] == 'red'
    assert groups[0]['label'] == '同一基金经理'
    assert [f['fund_code'] for f in groups[0]['funds']] == ['A', 'B']


def test_aggregate_skips_empty_group_keys():
    fund = {'fund_code': 'A', 'name': '基金A', 'market_value_cents': 1, 'weight_pct': 100.0}
    assert (
        aggregate_concentration_groups(
            [('', '', fund), ('m1', '甲', fund)],
            red_pct=40,
            yellow_pct=25,
            label_key='同一基金经理',
        )
        == []
    )


def _seed_three_funds(db, make_position):
    company = FundCompany(code='9002', name='测试管理人')
    db.add(company)
    db.flush()
    m1 = Manager(mgr_code='9002M1', name='经理甲')
    m2 = Manager(mgr_code='9002M2', name='经理乙')
    db.add_all([m1, m2])
    db.flush()
    funds = []
    spec = [('900001', '基金A', 300), ('900002', '基金B', 200), ('900003', '基金C', 500)]
    for code, name, qty in spec:
        fund = Fund(fund_code=code, name=name, company_id=company.id)
        db.add(fund)
        db.flush()
        funds.append(fund)
        make_position(symbol=code, asset_type='fund', name=name, quantity=qty, current_price=1.0)
    db.add_all(
        [
            FundManager(fund_id=funds[0].id, mgr_id=m1.id),
            FundManager(fund_id=funds[1].id, mgr_id=m1.id),
            FundManager(fund_id=funds[2].id, mgr_id=m2.id),
        ]
    )
    db.commit()


def test_portfolio_source_concentration_integration(db, make_position):
    _seed_three_funds(db, make_position)
    result = build_portfolio_source_concentration(db, family_id=1)
    assert result['degraded'] is False
    assert result['fund_count'] == 3
    assert result['total_market_value_cents'] == 100000  # 300+200+500 元 = 100000 分
    manager = result['manager_concentration']
    assert manager['available'] is True
    assert manager['thresholds'] == {'red_pct': 40.0, 'yellow_pct': 25.0, 'min_funds': 2}
    # 经理乙只对应 1 只基金 → 不诊断；经理甲两只合计 50% → 红
    assert [g['name'] for g in manager['groups']] == ['经理甲']
    assert manager['groups'][0]['exposure_pct'] == 50.0
    assert manager['groups'][0]['level'] == 'red'
    assert [g['name'] for g in manager['warnings']] == ['经理甲']
    assert manager['coverage_pct'] == 100.0

    company = result['company_concentration']
    assert company['available'] is True
    assert company['groups'][0]['name'] == '测试管理人'
    assert company['groups'][0]['exposure_pct'] == 100.0
    assert company['groups'][0]['level'] == 'red'
    assert company['groups'][0]['fund_count'] == 3
    assert result['disclaimer'] == '客观参考，非投资建议'
    assert result['caveats']


def test_portfolio_source_concentration_degraded_and_value_error(db, monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError('db down')

    monkeypatch.setattr('app.services.portfolio_source_concentration.get_fund_aggregation', boom)
    result = build_portfolio_source_concentration(db, family_id=1)
    assert result['degraded'] is True
    assert result['manager_concentration']['available'] is False
    assert result['company_concentration']['available'] is False
    assert result['manager_concentration']['reason']

    def bad_scope(*args, **kwargs):
        raise ValueError('投资组合不存在')

    monkeypatch.setattr('app.services.portfolio_source_concentration.get_fund_aggregation', bad_scope)
    try:
        build_portfolio_source_concentration(db, family_id=1, portfolio_id=999)
    except ValueError as exc:
        assert '投资组合不存在' in str(exc)
    else:  # pragma: no cover
        raise AssertionError('ValueError 应透传给视图转 400')


def test_source_concentration_endpoint_empty_ok(client):
    resp = client.get('/api/funds/source-concentration/')
    assert resp.status_code == 200
    data = resp.get_json()['data']
    assert data['degraded'] is False
    assert data['fund_count'] == 0
    assert data['manager_concentration']['available'] is False
