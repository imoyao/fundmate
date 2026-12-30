# -*- coding: utf-8 -*-
"""#1941 组合级风险三件套：年化波动率 / 夏普 / VaR 95% / 最大回撤。

判据（锁定四件事）：
1. **日收益因子**用 `daily_pnl / |前一日 net_worth|`（与 `chain_twr` 同口径），
   不是 `rate` 字段（2 位小数百分比连乘会有舍入放大）；
2. **样本门槛 60 个日收益**（`analytics/var.py::MIN_RETURNS`）：不足只给原因、不出值；
3. **缺数据日跳过不填 0**（不是当作 0 收益）；
4. **样本不足与「正好是 0」不得混成同一个数**。
"""

from __future__ import annotations

import datetime as dt
import math

import pytest

from app.domains.funds.models import DailyWorth
from app.services.analytics.portfolio_risk import compute_portfolio_risk
from app.services.portfolio.portfolio_risk_service import build_portfolio_risk

DAY_ONE = dt.date(2026, 1, 5)


def _days(n, *, start=1.0, step=0.0):
    """造 n 天净资产 + 日盈亏：净值每天按 `step` 递增，资产总额 start 元起步。"""
    out = []
    prev = start
    for i in range(n):
        cur = start + step * i
        out.append(
            {
                'date': (DAY_ONE + dt.timedelta(days=i)).isoformat(),
                'daily_pnl': round(cur - prev, 2) if i else 0.0,
                'net_worth': cur,
                'rate': round((cur - prev) / prev * 100, 2) if i and prev else 0.0,
            }
        )
        prev = cur
    return out


def test_insufficient_samples_reports_reason_not_zero():
    out = compute_portfolio_risk(_days(10))
    assert out['annual_volatility'] is None
    assert out['sharpe'] is None
    assert out['var_95'] is None
    assert out['max_drawdown_pct'] is None
    assert out['sample_returns'] == 9
    assert out['insufficient_reason'] and '不足' in out['insufficient_reason']


def test_flat_series_has_zero_volatility_and_no_sharpe():
    """净资产恒定时波动率是 0.0（合法值），但夏普不出值（分母为 0）。"""
    out = compute_portfolio_risk(_days(70, start=1000.0, step=0.0))
    assert out['annual_volatility'] == 0.0
    assert out['sharpe'] is None
    assert out['var_95'] == 0.0
    assert out['max_drawdown_pct'] == 0.0


def test_alternating_returns_gives_positive_volatility_and_var():
    days = []
    net_worth = 1000.0
    for i in range(70):
        delta = 10.0 if i % 2 == 0 else -10.0
        prev = net_worth
        net_worth = prev + delta
        days.append(
            {
                'date': (DAY_ONE + dt.timedelta(days=i)).isoformat(),
                'daily_pnl': round(net_worth - prev, 2),
                'net_worth': net_worth,
                'rate': round((net_worth - prev) / prev * 100, 2),
            }
        )
    out = compute_portfolio_risk(days)
    assert out['sample_returns'] == 69
    assert out['annual_volatility'] > 0
    # VaR 为负（最差 5% 的单日收益），且金额 = 期末净资产 × VaR%
    assert out['var_95'] < 0
    assert out['var_95_yuan'] == pytest.approx(round(net_worth * out['var_95'] / 100.0, 2))
    # 最大回撤为正数百分比
    assert out['max_drawdown_pct'] >= 0


def test_volatility_matches_sample_std_formula():
    days = _days(70, start=1000.0, step=1.0)
    out = compute_portfolio_risk(days)
    returns = [1.0 / (1000.0 + i) for i in range(69)]
    mean = sum(returns) / len(returns)
    var = sum((r - mean) ** 2 for r in returns) / (len(returns) - 1)
    expected = round(math.sqrt(var) * math.sqrt(252) * 100, 2)
    assert out['annual_volatility'] == expected


def test_missing_days_are_skipped_not_zero():
    days = _days(70, start=1000.0, step=1.0)
    days[30]['daily_pnl'] = None
    days[40]['net_worth'] = None
    out = compute_portfolio_risk(days)
    # 两天缺值被跳过，样本从 69 降到 67（不是把它们当 0 收益）
    assert out['sample_returns'] == 67


def test_annual_return_and_sharpe_use_365_days():
    days = _days(70, start=1000.0, step=1.0)
    out = compute_portfolio_risk(days)
    assert out['annual_return'] is not None
    expected_sharpe = round((out['annual_return'] - 1.5) / out['annual_volatility'], 2)
    assert out['sharpe'] == expected_sharpe
    assert out['risk_free_rate_pct'] == 1.5


# ── 取数层（三级作用域）──────────────────────────────────────────────────


def _seed_cash_zero(db):
    from app.core.asset_types import MAJOR_CATEGORY_CASH
    from app.domains.assets.models import Asset

    if (
        db.query(Asset)
        .filter(Asset.family_id == 1, Asset.major_category == MAJOR_CATEGORY_CASH, Asset.ledger_id.is_(None))
        .first()
    ):
        return
    db.add(
        Asset(
            family_id=1,
            major_category=MAJOR_CATEGORY_CASH,
            name='测试现金',
            amount=0,
            currency='CNY',
            status='active',
            start_date=dt.date(2020, 1, 1),
        )
    )
    db.commit()


def _seed_series(db, make_position, make_transaction, *, days=70):
    _seed_cash_zero(db)
    pos = make_position(
        symbol='000031',
        name='组合风险测试基金',
        quantity=1000,
        avg_price=1.0,
        asset_type='fund',
        account_name='组合风险账户',
    )
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='buy',
        quantity=1000,
        price=1.0,
        confirm_date=DAY_ONE,
        symbol='000031',
    )
    db.commit()
    nav = 1.0
    for i in range(days):
        day = DAY_ONE + dt.timedelta(days=i)
        nav = round(nav * (1.002 if i % 2 == 0 else 0.999), 6)
        db.add(DailyWorth(fund_code='000031', date=day, unit_nav=nav))
    db.commit()
    return pos


def test_build_portfolio_risk_insufficient_for_short_window(db, make_position, make_transaction):
    """只有几天数据 ⇒ available=False + reason，指标全 null（不补 0）。"""
    _seed_series(db, make_position, make_transaction, days=5)
    result = build_portfolio_risk(db, family_id=1, today=DAY_ONE + dt.timedelta(days=10))
    assert result['available'] is False
    assert result['annual_volatility'] is None
    assert result['reason']
    assert result['scope'] == 'family'


def test_build_portfolio_risk_full_window_has_metrics(db, make_position, make_transaction):
    _seed_series(db, make_position, make_transaction, days=120)
    result = build_portfolio_risk(db, family_id=1, today=DAY_ONE + dt.timedelta(days=119))
    assert result['available'] is True
    assert result['annual_volatility'] is not None
    assert result['sample_returns'] >= 60
    assert result['max_drawdown_pct'] is not None
    assert result['var_95'] is not None
    assert result['disclaimer'] == '客观参考，非投资建议'
    assert result['caveats']


def test_portfolio_risk_endpoint_empty_ok(client):
    resp = client.get('/api/funds/portfolio-risk/')
    assert resp.status_code == 200
    data = resp.get_json()['data']
    assert data['degraded'] is False
    assert data['available'] is False
