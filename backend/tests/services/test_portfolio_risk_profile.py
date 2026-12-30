# -*- coding: utf-8 -*-
"""#1943 P1 风险偏好解析（作用域 → 目标区间）+ 穿透股仓档位集成。"""

from __future__ import annotations

from app.domains.funds.models import Fund, FundCompany
from app.domains.ledgers.models import Ledger
from app.domains.portfolios.models import Portfolio
from app.services.portfolio.portfolio_risk_profile import resolve_risk_profile
from app.services.portfolio.portfolio_source_concentration import build_portfolio_source_concentration


def _portfolio(db, **over):
    base = {'name': '风险偏好组合', 'risk_profile': 'balanced'}
    base.update(over)
    p = Portfolio(**base)
    db.add(p)
    db.commit()
    return p


def test_portfolio_scope_returns_its_own_profile(db):
    p = _portfolio(db, risk_profile='aggressive')
    assert resolve_risk_profile(db, 1, portfolio_id=p.id) == 'aggressive'


def test_unset_profile_is_none_not_default(db):
    p = _portfolio(db, risk_profile=None)
    assert resolve_risk_profile(db, 1, portfolio_id=p.id) is None


def test_ledger_scope_inherits_its_portfolio_profile(db):
    p = _portfolio(db, risk_profile='conservative')
    ledger = Ledger(name='账户A', portfolio_id=p.id)
    db.add(ledger)
    db.commit()
    assert resolve_risk_profile(db, 1, ledger_id=ledger.id) == 'conservative'


def test_ledger_without_portfolio_is_none(db):
    ledger = Ledger(name='无组合账户')
    db.add(ledger)
    db.commit()
    assert resolve_risk_profile(db, 1, ledger_id=ledger.id) is None


def test_family_scope_is_none(db):
    """家庭档跨多个组合、各组合偏好可不同 ⇒ 不解析（不拿一个去判全体）。"""
    _portfolio(db, risk_profile='aggressive')
    assert resolve_risk_profile(db, 1) is None


def test_other_family_portfolio_is_none(db):
    p = _portfolio(db, risk_profile='balanced')
    p.family_id = 2
    db.commit()
    assert resolve_risk_profile(db, 1, portfolio_id=p.id) is None


def _seed(db, make_position, portfolio):
    company = FundCompany(code='9102', name='测试管理人')
    db.add(company)
    db.flush()
    funds = []
    for code, name, qty in (('910001', '基金A', 300), ('910002', '基金B', 700)):
        fund = Fund(fund_code=code, name=name, company_id=company.id, equity_position=60.0)
        db.add(fund)
        db.flush()
        funds.append(fund)
        make_position(
            symbol=code,
            asset_type='fund',
            name=name,
            quantity=qty,
            current_price=1.0,
            portfolio_id=portfolio.id,
        )
    db.commit()


def test_checklist_gets_target_band_when_profile_set(db, make_position):
    p = _portfolio(db, risk_profile='balanced')
    _seed(db, make_position, p)
    out = build_portfolio_source_concentration(db, family_id=1, portfolio_id=p.id)
    equity = out['equity_exposure']
    assert equity['available'] is True
    assert equity['equity_pct'] == 60.0
    assert equity['risk_band']['level'] == 'ok'
    item = next(i for i in out['structure_checklist']['items'] if i['key'] == 'equity_exposure')
    assert item['level'] == 'ok'
    assert item['threshold_text'] == '目标 40%~65%'
    assert '平衡' in item['note']


def test_checklist_alerts_when_far_outside_band(db, make_position):
    p = _portfolio(db, risk_profile='balanced')
    _seed(db, make_position, p)
    # 把这批基金的股票仓位压低 → 组合加权 60*0.3 = 18%? 直接把两只都改 20%
    for fund in db.query(Fund).filter(Fund.fund_code.in_(('910001', '910002'))).all():
        fund.equity_position = 20.0
    db.commit()
    out = build_portfolio_source_concentration(db, family_id=1, portfolio_id=p.id)
    assert out['equity_exposure']['equity_pct'] == 20.0
    item = next(i for i in out['structure_checklist']['items'] if i['key'] == 'equity_exposure')
    assert item['level'] == 'alert'
    assert '偏离' in item['note']


def test_checklist_stays_unknown_without_profile(db, make_position):
    p = _portfolio(db, risk_profile=None)
    _seed(db, make_position, p)
    out = build_portfolio_source_concentration(db, family_id=1, portfolio_id=p.id)
    band = out['equity_exposure']['risk_band']
    assert band['level'] == 'unknown'
    assert band['available'] is False
    item = next(i for i in out['structure_checklist']['items'] if i['key'] == 'equity_exposure')
    assert item['level'] == 'unknown'
    assert item['threshold_text'] == '无目标区间'
    assert out['risk_profile'] is None


def test_checklist_degraded_marks_unknown_even_with_profile(db, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError('db down')

    monkeypatch.setattr('app.services.portfolio.portfolio_source_concentration.get_fund_aggregation', boom)
    out = build_portfolio_source_concentration(db, family_id=1)
    assert out['degraded'] is True
    assert all(i['level'] == 'unknown' for i in out['structure_checklist']['items'])
