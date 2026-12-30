# -*- coding: utf-8 -*-
"""#1941 组合加权持有成本：年化费率 / 年度费用金额 / 覆盖率不归一化 / 缺数降级。"""

from __future__ import annotations

from app.domains.funds.models import FeeRatio, Fund
from app.services.portfolio.portfolio_cost import (
    build_portfolio_cost,
    load_operating_rates,
    total_annual_rate,
    weighted_annual_cost,
)


def _fee_row(code, fee_type, rate):
    return FeeRatio(fund_code=code, fee_type=fee_type, rate=rate)


def _seed_fund(db, code, name):
    db.add(Fund(fund_code=code, name=name))
    db.flush()


def test_total_annual_rate_requires_all_three_parts():
    assert total_annual_rate({'management': 0.005, 'custody': 0.001, 'sales_service': 0.004}) == 0.01
    assert total_annual_rate({'management': 0.005, 'custody': 0.001}) is None
    assert total_annual_rate({'management': 0.005}) is None
    assert total_annual_rate({}) is None
    assert total_annual_rate(None) is None


def test_weighted_annual_cost_weights_and_amounts():
    rows = {
        'A': {'fund_name': '基金A', 'market_value_cents': 60000, 'annual_rate': 0.01},
        'B': {'fund_name': '基金B', 'market_value_cents': 40000, 'annual_rate': 0.005},
    }
    out = weighted_annual_cost(rows, 100000)
    assert out['available'] is True
    # 0.6*1% + 0.4*0.5% = 0.8%；bp = 80.0
    assert out['weighted_annual_rate_pct'] == 0.8
    assert out['weighted_annual_rate_bp'] == 80.0
    # 600 元 × 1% = 6 元（600 分）；400 元 × 0.5% = 2 元（200 分）→ 800 分
    assert out['annual_cost_cents'] == 800
    assert out['coverage_pct'] == 100.0
    assert out['missing_count'] == 0


def test_weighted_cost_coverage_not_normalized_keeps_gap():
    rows = {
        'A': {'fund_name': '基金A', 'market_value_cents': 60000, 'annual_rate': 0.01},
        'B': {'fund_name': '基金B', 'market_value_cents': 40000, 'annual_rate': None, 'missing_fields': ['custody']},
    }
    out = weighted_annual_cost(rows, 100000)
    assert out['available'] is True
    # 分母固定为全部持仓市值：只算 A 的 0.6 × 1% = 0.6%，不是归一到 100% 后的 1%
    assert out['weighted_annual_rate_pct'] == 0.6
    assert out['coverage_pct'] == 60.0
    assert out['missing_count'] == 1
    assert out['missing'][0]['fund_code'] == 'B'
    assert out['missing'][0]['missing_fields'] == ['custody']


def test_weighted_cost_all_missing_and_empty_are_unavailable():
    rows = {'A': {'market_value_cents': 1000, 'annual_rate': None, 'missing_fields': ['management']}}
    out = weighted_annual_cost(rows, 1000)
    assert out['available'] is False
    assert out['coverage_pct'] == 0.0
    assert '未入库' in out['reason']
    assert weighted_annual_cost({}, 0)['available'] is False
    assert weighted_annual_cost({'A': {'market_value_cents': 0, 'annual_rate': 0.01}}, 0)['available'] is False


def test_load_operating_rates_batch(db):
    _seed_fund(db, '000001', '基金甲')
    _seed_fund(db, '000002', '基金乙')
    db.add_all(
        [
            _fee_row('000001', 'management', 0.005),
            _fee_row('000001', 'custody', 0.001),
            _fee_row('000001', 'sales_service', 0.004),
            _fee_row('000002', 'management', 0.003),
        ]
    )
    db.commit()
    rates = load_operating_rates(db, ['000001', '000002'])
    assert rates['000001'] == {'management': 0.005, 'custody': 0.001, 'sales_service': 0.004}
    assert rates['000002'] == {'management': 0.003}
    assert load_operating_rates(db, ['000009']) == {}


def test_build_portfolio_cost_integration(db, make_position):
    _seed_fund(db, '900001', '基金A')
    _seed_fund(db, '900002', '基金B')
    db.add_all(
        [
            _fee_row('900001', 'management', 0.005),
            _fee_row('900001', 'custody', 0.001),
            _fee_row('900001', 'sales_service', 0.004),
            _fee_row('900002', 'management', 0.003),
        ]
    )
    db.commit()
    make_position(symbol='900001', asset_type='fund', name='基金A', quantity=600, current_price=1.0)
    make_position(symbol='900002', asset_type='fund', name='基金B', quantity=400, current_price=1.0)
    result = build_portfolio_cost(db, family_id=1)
    assert result['degraded'] is False
    assert result['fund_count'] == 2
    assert result['available'] is True
    # 基金A 费率齐全（1.0%）占 60%；基金B 缺托管/销售服务费 → 不进加权
    assert result['weighted_annual_rate_pct'] == 0.6
    assert result['coverage_pct'] == 60.0
    assert result['missing_count'] == 1
    assert result['missing'][0]['fund_code'] == '900002'
    assert result['missing'][0]['missing_fields'] == ['custody', 'sales_service']
    assert result['caveats']
    assert result['disclaimer'] == '客观参考，非投资建议'


def test_build_portfolio_cost_degraded_and_value_error(db, monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError('db down')

    monkeypatch.setattr('app.services.portfolio.portfolio_cost.get_fund_aggregation', boom)
    result = build_portfolio_cost(db, family_id=1)
    assert result['degraded'] is True
    assert result['available'] is False
    assert result['reason']

    def bad_scope(*args, **kwargs):
        raise ValueError('投资组合不存在')

    monkeypatch.setattr('app.services.portfolio.portfolio_cost.get_fund_aggregation', bad_scope)
    try:
        build_portfolio_cost(db, family_id=1, portfolio_id=999)
    except ValueError as exc:
        assert '投资组合不存在' in str(exc)
    else:  # pragma: no cover
        raise AssertionError('ValueError 应透传给视图转 400')


def test_portfolio_cost_endpoint_empty_ok(client):
    resp = client.get('/api/funds/portfolio-cost/')
    assert resp.status_code == 200
    data = resp.get_json()['data']
    assert data['degraded'] is False
    assert data['available'] is False
