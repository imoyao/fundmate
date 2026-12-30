# -*- coding: utf-8 -*-
"""单只基金规模季报兜底（`fund_scale_fallback.resolve_scale`）回归网。

判据：
1. `funds.scale` 当期估算优先，且**无报告期**（不能把估算值冒充季报）；
2. 估算缺失时退到 `fund_scale_history` 最新一条**非空** `net_assets`，必须带 `scale_as_of`；
3. 两处都缺时触发一次后台按需补数（30 分钟去重），返回 `(None, None)`；
4. `build_fund_profile` 的 `scale` / `scale_as_of` 与同一口径一致。
"""

from contextlib import closing
from datetime import date

from app.core.db_factory import market_session_factory
from app.domains.funds.models import Fund, FundScaleHistory
from app.services.fund import fund_profile as profile_module
from app.services.fund import fund_scale_on_demand
from app.services.fund.fund_profile import build_fund_profile
from app.services.fund.fund_scale_fallback import resolve_scale

CODE = '004369'


def _seed(scale=None, quarters=()):
    with closing(market_session_factory()()) as db:
        fund = db.query(Fund).filter(Fund.fund_code == CODE).first()
        if fund is None:
            db.add(Fund(fund_code=CODE, name='规模口径测试'))
        else:
            fund.scale = scale
        db.query(FundScaleHistory).filter(FundScaleHistory.fund_code == CODE).delete()
        for report_date, net_assets in quarters:
            db.add(
                FundScaleHistory(
                    fund_code=CODE,
                    report_date=report_date,
                    net_assets=net_assets,
                )
            )
        db.commit()


def test_current_estimate_wins_without_report_date(monkeypatch):
    triggered = []
    monkeypatch.setattr(
        fund_scale_on_demand,
        'maybe_trigger_scale_backfill',
        lambda code, periods: triggered.append((code, periods)) or True,
    )
    _seed(scale=31.75, quarters=[(date(2026, 9, 30), 38.0)])

    with closing(market_session_factory()()) as db:
        assert resolve_scale(db, CODE, 31.75) == (31.75, None)
    assert triggered == []


def test_quarter_fallback_skips_null_assets_and_carries_report_date(monkeypatch):
    triggered = []
    monkeypatch.setattr(
        fund_scale_on_demand,
        'maybe_trigger_scale_backfill',
        lambda code, periods: triggered.append((code, periods)) or True,
    )
    _seed(
        scale=None,
        quarters=[
            (date(2026, 9, 30), None),
            (date(2026, 6, 30), 38.0),
            (date(2026, 3, 31), 35.5),
        ],
    )

    with closing(market_session_factory()()) as db:
        assert resolve_scale(db, CODE, None) == (38.0, '2026-06-30')
    assert triggered == []


def test_missing_both_triggers_on_demand_backfill(monkeypatch):
    triggered = []
    monkeypatch.setattr(
        fund_scale_on_demand,
        'maybe_trigger_scale_backfill',
        lambda code, periods: triggered.append((code, periods)) or True,
    )
    _seed(scale=None, quarters=[])

    with closing(market_session_factory()()) as db:
        assert resolve_scale(db, CODE, None) == (None, None)
    assert triggered == [(CODE, 0)]


def test_build_fund_profile_uses_same_scale_fallback(monkeypatch):
    monkeypatch.setattr(profile_module, 'ensure_fund_company', lambda db, code: None)
    monkeypatch.setattr(fund_scale_on_demand, 'maybe_trigger_scale_backfill', lambda code, periods: False)
    _seed(scale=None, quarters=[(date(2026, 9, 30), 38.0)])

    with closing(market_session_factory()()) as db:
        profile = build_fund_profile(db, CODE, allow_backfill=False)

    assert profile is not None
    assert profile['scale'] == 38.0
    assert profile['scale_as_of'] == '2026-09-30'
