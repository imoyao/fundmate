# -*- coding: utf-8 -*-
"""重叠度 / 相关性三级作用域契约（#IA 决策 A，2026-12-16）。

锁定三件事（与 test_penetration_scope 同款判据）：
1. **组合档只算组合内基金**：成员账本继承 + 持仓显式归属都进，组合外账户不进；
2. **账户档只算该账户基金**；
3. **出参基金集合随作用域收窄**，家庭档仍含全部（默认行为不回归）。

两只基金各造在不同账户；第三只基金在组合外账户。断言家庭档 fund_count=3、
账户档=1、组合档=2——即「标题说组合就是组合的数」，不会退回全家（#2595 反模式）。
"""

from datetime import date

import pytest

from app.domains.funds.models import FundHolding
from app.domains.ledgers.models import Ledger
from app.domains.portfolios.models import Portfolio
from app.services.common.scope import ERR_MUTEX, ERR_NO_PORTFOLIO
from app.services.holding.holding_correlation import portfolio_holding_correlation
from app.services.holding.holding_overlap import portfolio_holding_overlap

REPORT_DATE = date(2026, 6, 30)


def _holding(db, fund_code, ratio=10.0):
    db.add(
        FundHolding(
            fund_code=fund_code,
            report_period='2026Q2',
            report_date=REPORT_DATE,
            holding_basis='full',
            stock_code='600519',
            stock_name='贵州茅台',
            ratio=ratio,
            source='eastmoney',
        )
    )


@pytest.fixture
def three_funds(db, make_position):
    """甲账户 000001、乙账户 000002（均挂组合），丙账户 000003（组合外）。"""
    pf = Portfolio(family_id=1, name='测试组合', is_deleted=False)
    db.add(pf)
    db.commit()
    a = make_position(
        symbol='000001', name='甲基金', quantity=1000, current_price=2.0, asset_type='fund', account_name='甲账户'
    )
    b = make_position(
        symbol='000002', name='乙基金', quantity=500, current_price=3.0, asset_type='fund', account_name='乙账户'
    )
    c = make_position(
        symbol='000003', name='丙基金', quantity=300, current_price=1.0, asset_type='fund', account_name='丙账户'
    )
    db.query(Ledger).filter(Ledger.id.in_([a.ledger_id, b.ledger_id])).update({'portfolio_id': pf.id})
    for code in ('000001', '000002', '000003'):
        _holding(db, code)
    db.commit()
    return {'pf': pf, 'a': a, 'b': b, 'c': c}


def test_重叠度_家庭档含全部基金(db, three_funds):
    data = portfolio_holding_overlap(db, 1)
    assert data['fund_count'] == 3


def test_重叠度_账户档只含该账户基金(db, three_funds):
    data = portfolio_holding_overlap(db, 1, ledger_id=three_funds['a'].ledger_id)
    assert data['fund_count'] == 1
    assert all(f['fund_code'] == '000001' for f in data['funds'])


def test_重叠度_组合档含继承成员不含组合外(db, three_funds):
    data = portfolio_holding_overlap(db, 1, portfolio_id=three_funds['pf'].id)
    assert data['fund_count'] == 2
    codes = {f['fund_code'] for f in data['funds']}
    assert codes == {'000001', '000002'}


def test_相关性_组合档与家庭档成员数不同(db, three_funds):
    fam = portfolio_holding_correlation(db, 1)
    scoped = portfolio_holding_correlation(db, 1, portfolio_id=three_funds['pf'].id)
    assert fam['fund_count'] == 3
    assert scoped['fund_count'] == 2


def test_作用域互斥与非本家庭组合在视图层报错(db, three_funds):
    """服务层遇非法 scope 会降级回空（不 500）；归属校验由视图层 `_scope_args` 提前做。"""
    from app.domains.funds.overlap_views import _scope_args
    from app.main import create_app

    app = create_app()
    with app.test_request_context(
        f'/api/funds/overlap/?ledger_id={three_funds["a"].ledger_id}&portfolio_id={three_funds["pf"].id}'
    ):
        with pytest.raises(ValueError, match=ERR_MUTEX):
            _scope_args(db, 1)
    with app.test_request_context('/api/funds/overlap/?portfolio_id=99999'):
        with pytest.raises(ValueError, match=ERR_NO_PORTFOLIO):
            _scope_args(db, 1)
