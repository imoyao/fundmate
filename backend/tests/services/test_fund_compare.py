# -*- coding: utf-8 -*-
"""基金 1:1 对比的数据契约（配置重复抽屉一期，#3702）。

锁四件事：
1. 风险快照口径不符（旧 caliber / 非 acc_nav）→ ``risk=None``，不是全 0 空壳；
2. 同类直比绝对值，跨类只出同类分位口径；
3. XIRR 算不出时 ``xirr=None`` 且带原因码，**绝不是 0**；
4. 账户档只收敛该账户的现金流，不把别家流水并进来。
"""

from datetime import date, datetime

import pytest

from app.domains.funds.models import FundRiskMetrics
from app.services.fund_compare import compare_funds
from app.services.scope import ERR_MUTEX, ERR_NO_PORTFOLIO
from app.services.sync.jobs.fund_risk_metrics_job import CALIBER_VERSION


def _snapshot(db, code, type_id, *, version=None, basis='acc_nav', sharpe=1.5):
    db.add(
        FundRiskMetrics(
            fund_code=code,
            as_of=date(2026, 6, 30),
            fund_type_id=type_id,
            sharpe=sharpe,
            annual_return=8.0,
            sample_points=100,
            basis=basis,
            window_label='近3年',
            caliber_version=CALIBER_VERSION if version is None else version,
        )
    )
    db.commit()


def test_同类直比绝对值(db):
    _snapshot(db, '000001', 7, sharpe=1.2)
    _snapshot(db, '000002', 7, sharpe=0.8)
    data = compare_funds(db, 1, '000001', '000002')
    assert data['same_type'] is True
    assert data['comparison_basis'] == 'absolute'
    assert data['funds'][0]['risk']['metrics']['sharpe'] == 1.2
    assert data['funds'][1]['risk']['metrics']['sharpe'] == 0.8


def test_跨类只出分位口径(db):
    _snapshot(db, '000001', 7)
    _snapshot(db, '000002', 9)
    data = compare_funds(db, 1, '000001', '000002')
    assert data['same_type'] is False
    assert data['comparison_basis'] == 'percentile'
    assert isinstance(data['funds'][0]['peer_percentiles'], dict)


def test_旧口径快照不下发(db):
    _snapshot(db, '000001', 7)
    _snapshot(db, '000002', 7, version=CALIBER_VERSION - 1)
    _snapshot(db, '000003', 7, basis='distorted')
    data = compare_funds(db, 1, '000001', '000002')
    assert data['funds'][0]['risk'] is not None
    assert data['funds'][1]['risk'] is None
    other = compare_funds(db, 1, '000001', '000003')
    assert other['funds'][1]['risk'] is None
    assert '份额不改变基金产品指标' in ''.join(data['caveats'])


def test_无流水无市值_XIRR为None而非0(db):
    data = compare_funds(db, 1, '000001', '000002')
    for fund in data['funds']:
        assert fund['xirr']['xirr'] is None
        assert fund['xirr']['xirr_reason'] is not None
        assert fund['xirr']['cashflow_count'] == 0


def test_有买有市值_XIRR有值且无原因码(db, make_position, make_transaction, monkeypatch):
    monkeypatch.setattr(
        'app.services.performance.calculators.NavService.get_latest_navs',
        lambda _db, codes, allow_remote=False: {code: 2.0 for code in codes},
    )
    pos = make_position(symbol='000001', quantity=1000, current_price=2.0, asset_type='fund', account_name='甲账户')
    make_transaction(
        pos.id,
        pos.ledger_id,
        symbol='000001',
        txn_type='buy',
        amount=1000,
        confirm_date=date(2026, 1, 10),
        trade_date=datetime(2026, 1, 10),
    )
    db.commit()

    xirr = compare_funds(db, 1, '000001', '000002')['funds'][0]['xirr']
    assert xirr['xirr'] is not None
    assert xirr['xirr_reason'] is None
    assert xirr['cashflow_count'] > 0
    assert xirr['current_value'] > 0


def test_账户档只收敛该账户现金流(db, make_position, make_transaction, monkeypatch):
    monkeypatch.setattr(
        'app.services.performance.calculators.NavService.get_latest_navs',
        lambda _db, codes, allow_remote=False: {code: 2.0 for code in codes},
    )
    a = make_position(symbol='000001', quantity=1000, current_price=2.0, asset_type='fund', account_name='甲账户')
    b = make_position(symbol='000001', quantity=1000, current_price=2.0, asset_type='fund', account_name='乙账户')
    for pos in (a, b):
        make_transaction(
            pos.id,
            pos.ledger_id,
            symbol='000001',
            txn_type='buy',
            amount=1000,
            confirm_date=date(2026, 1, 10),
            trade_date=datetime(2026, 1, 10),
        )
    db.commit()

    family = compare_funds(db, 1, '000001', '000002')['funds'][0]['xirr']
    scoped = compare_funds(db, 1, '000001', '000002', ledger_id=a.ledger_id)['funds'][0]['xirr']
    assert family['cashflow_count'] == 3  # 两笔买入 + 一笔虚拟卖出
    assert scoped['cashflow_count'] == 2  # 只剩甲账户的买入 + 虚拟卖出


def test_视图层作用域与必填参数校验(db):
    from app.domains.funds.fund_compare_views import _scope_args
    from app.main import create_app

    app = create_app()
    with app.test_request_context('/api/funds/compare/?fund_code_a=000001&fund_code_b=000002'):
        assert _scope_args(db, 1) == (None, None)
    with app.test_request_context(
        '/api/funds/compare/?fund_code_a=000001&fund_code_b=000002&ledger_id=1&portfolio_id=1'
    ):
        with pytest.raises(ValueError, match=ERR_MUTEX):
            _scope_args(db, 1)
    with app.test_request_context('/api/funds/compare/?portfolio_id=99999'):
        with pytest.raises(ValueError, match=ERR_NO_PORTFOLIO):
            _scope_args(db, 1)

    client = app.test_client()
    assert client.get('/api/funds/compare/').status_code == 400
