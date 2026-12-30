# -*- coding: utf-8 -*-
"""#1943 P0 组合同源集中：阈值边界 / 组内≥2 只 / 覆盖率 / 降级。"""

from __future__ import annotations

from app.domains.funds.models import Fund, FundCompany, FundManager, Manager
from app.services.portfolio.portfolio_source_concentration import (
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

    monkeypatch.setattr('app.services.portfolio.portfolio_source_concentration.get_fund_aggregation', boom)
    result = build_portfolio_source_concentration(db, family_id=1)
    assert result['degraded'] is True
    assert result['manager_concentration']['available'] is False
    assert result['company_concentration']['available'] is False
    assert result['manager_concentration']['reason']

    def bad_scope(*args, **kwargs):
        raise ValueError('投资组合不存在')

    monkeypatch.setattr('app.services.portfolio.portfolio_source_concentration.get_fund_aggregation', bad_scope)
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


# ── #1943 P1：基金权重集中度（HHI / 有效基金数）与穿透股票仓位 ──────────


def test_fund_weight_concentration_hhi_and_effective_count():
    from app.services.portfolio.portfolio_source_concentration import fund_weight_concentration

    rows = {
        'A': {'name': '基金A', 'market_value_cents': 5000},
        'B': {'name': '基金B', 'market_value_cents': 3000},
        'C': {'name': '基金C', 'market_value_cents': 2000},
    }
    out = fund_weight_concentration(rows, 10000)
    assert out['available'] is True
    # 0.5² + 0.3² + 0.2² = 0.38；有效基金数 = 1/0.38 ≈ 2.6
    assert out['hhi'] == 0.38
    assert out['effective_fund_count'] == 2.6
    assert out['top1_pct'] == 50.0
    assert out['top3_pct'] == 100.0
    assert out['fund_count'] == 3
    # Top1 50% ≥ 35% → 沿用 rebalance_reference_rules 的「偏高」档，不另造阈值
    assert out['level'] == 'caution'
    assert out['level_label'] == '偏高'
    assert out['thresholds'] == {'watch_pct': 20.0, 'caution_pct': 35.0}


def test_fund_weight_concentration_single_fund_and_empty():
    from app.services.portfolio.portfolio_source_concentration import fund_weight_concentration

    one = fund_weight_concentration({'A': {'market_value_cents': 100}}, 100)
    assert one['hhi'] == 1.0 and one['effective_fund_count'] == 1.0
    empty = fund_weight_concentration({}, 0)
    assert empty['available'] is False and '不补 0' in empty['reason']
    # 有基金行但总额为 0：分母不可算，同样不补 0
    assert fund_weight_concentration({'A': {'market_value_cents': 0}}, 0)['available'] is False


def test_equity_exposure_weights_and_coverage_not_normalized():
    from app.services.portfolio.portfolio_source_concentration import equity_exposure

    rows = {
        'A': {'name': '基金A', 'market_value_cents': 6000, 'equity_position': 80.0},
        'B': {'name': '基金B', 'market_value_cents': 4000, 'equity_position': 20.0},
    }
    out = equity_exposure(rows, 10000)
    # 0.6×80 + 0.4×20 = 56.0
    assert out['equity_pct'] == 56.0
    assert out['coverage_pct'] == 100.0

    partial = {
        'A': {'name': '基金A', 'market_value_cents': 6000, 'equity_position': 80.0},
        'B': {'name': '基金B', 'market_value_cents': 4000, 'equity_position': None},
    }
    out2 = equity_exposure(partial, 10000)
    # 分母固定为全部持仓市值（不归一化到 100%）：0.6×80 = 48，覆盖率 60%
    assert out2['equity_pct'] == 48.0
    assert out2['coverage_pct'] == 60.0
    assert out2['missing_count'] == 1
    assert out2['missing'][0]['fund_code'] == 'B'


def test_equity_exposure_all_money_fund_and_empty():
    from app.services.portfolio.portfolio_source_concentration import equity_exposure

    assert equity_exposure({}, 0)['available'] is False
    rows = {'M': {'name': '货基', 'market_value_cents': 1000, 'equity_position': None}}
    out = equity_exposure(rows, 1000)
    assert out['available'] is False
    assert out['equity_pct'] is None
    assert out['coverage_pct'] == 0.0
    assert 'equity_position' in out['reason']


def test_source_concentration_integration_includes_weight_and_equity(db, make_position):
    _seed_three_funds(db, make_position)
    result = build_portfolio_source_concentration(db, family_id=1)
    weight = result['fund_weight_concentration']
    assert weight['available'] is True
    # 30/20/50 → HHI = 0.09+0.04+0.25 = 0.38
    assert weight['hhi'] == 0.38
    assert weight['top1_pct'] == 50.0
    equity = result['equity_exposure']
    # 测试夹具未写 equity_position → 如实降级，不补 0 冒充「无股票敞口」
    assert equity['available'] is False
    assert equity['equity_pct'] is None
    assert equity['reason']


def test_source_concentration_degraded_keeps_new_blocks_unavailable(db, monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError('db down')

    monkeypatch.setattr('app.services.portfolio.portfolio_source_concentration.get_fund_aggregation', boom)
    result = build_portfolio_source_concentration(db, family_id=1)
    assert result['degraded'] is True
    assert result['fund_weight_concentration']['available'] is False
    assert result['equity_exposure']['available'] is False
    assert result['fund_weight_concentration']['reason']
    assert result['equity_exposure']['reason']


def test_source_concentration_integration_reads_equity_position(db, make_position):
    _seed_three_funds(db, make_position)
    # 给三只基金各自写上股票仓位（行业配置合计口径）
    for code, eq in (('900001', 80.0), ('900002', 60.0), ('900003', 20.0)):
        fund = db.query(Fund).filter(Fund.fund_code == code).one()
        fund.equity_position = eq
        fund.equity_position_period = '2026Q3'
    db.commit()
    result = build_portfolio_source_concentration(db, family_id=1)
    equity = result['equity_exposure']
    # 权重 30/20/50 → 0.3×80 + 0.2×60 + 0.5×20 = 46.0
    assert equity['available'] is True
    assert equity['equity_pct'] == 46.0
    assert equity['coverage_pct'] == 100.0
    assert equity['missing_count'] == 0


# ── #1943 P1 结构清单（四块事实汇总成红黄绿阈值诊断表）────────────────────


def test_structure_checklist_integration_red_and_unknown(db, make_position):
    _seed_three_funds(db, make_position)
    result = build_portfolio_source_concentration(db, family_id=1)
    checklist = result['structure_checklist']
    assert checklist['available'] is True
    assert [i['key'] for i in checklist['items']] == [
        'manager_concentration',
        'company_concentration',
        'fund_weight',
        'equity_exposure',
    ]
    # 经理甲两只合计 50% → 红；管理人 100% → 红；Top1 50% → 偏高（alert）
    by_key = {i['key']: i for i in checklist['items']}
    assert by_key['manager_concentration']['level'] == 'alert'
    assert by_key['manager_concentration']['value_pct'] == 50.0
    assert by_key['company_concentration']['level'] == 'alert'
    assert by_key['fund_weight']['level'] == 'alert'
    # 夹具没写 equity_position → 数据不足，不当作合格
    assert by_key['equity_exposure']['level'] == 'unknown'
    assert checklist['counts'] == {'alert': 3, 'watch': 0, 'ok': 0, 'unknown': 1}
    assert checklist['disclaimer'] == '客观参考，非投资建议'
    # 清单里不出现总分 / 评级字段
    assert 'score' not in checklist and 'grade' not in checklist


def test_structure_checklist_degraded_marks_all_unknown(db, monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError('db down')

    monkeypatch.setattr('app.services.portfolio.portfolio_source_concentration.get_fund_aggregation', boom)
    result = build_portfolio_source_concentration(db, family_id=1)
    checklist = result['structure_checklist']
    assert checklist['available'] is False
    assert all(i['level'] == 'unknown' for i in checklist['items'])
    assert checklist['counts']['ok'] == 0
