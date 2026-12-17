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
from app.services.fund_checkup import build_checkup
from app.services.sync.jobs.fund_risk_metrics_job import CALIBER_VERSION

URL = '/api/products/fund-checkup/'


@pytest.fixture(autouse=True)
def _clean():
    def purge():
        with closing(market_session_factory()()) as db:
            db.query(FundRiskMetrics).delete()
            db.query(Fund).filter(Fund.fund_code.in_(['000001', '000002', '999999'])).delete(
                synchronize_session=False
            )
            db.commit()

    purge()
    yield
    purge()


def _seed_fund(code, name, scale):
    with closing(market_session_factory()()) as db:
        db.add(Fund(fund_code=code, name=name, scale=scale))
        db.commit()


def _seed_metrics(code, *, max_drawdown=-0.35, sharpe=0.1, basis='acc_nav'):
    with closing(market_session_factory()()) as db:
        db.add(
            FundRiskMetrics(
                fund_code=code,
                as_of=date(2026, 12, 16),
                fund_type_id=None,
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
        assert result['coverage'] == {'requested': 0, 'with_metrics': 0, 'missing': 0}
        assert result['caveats']

    def test_only_six_digit_codes_and_source_merge(self):
        with closing(market_session_factory()()) as db:
            result = build_checkup(
                db, holding=['000001', 'MGR_x', 'SH600519'], watchlist=['000001.OF', '000002']
            )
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
        assert item['metrics']['max_drawdown'] == pytest.approx(-0.35)
        assert '近三年最大回撤较大' in item['labels']
        assert '最新规模偏小' in item['labels']
        assert item['managers'] == []
        # 标签是事实提醒，不含任何交易建议
        assert all('建议' not in label for label in item['labels'])

    def test_wrong_caliber_is_missing_not_zero(self):
        _seed_metrics('000001', basis='distorted')
        with closing(market_session_factory()()) as db:
            result = build_checkup(db, holding=['000001'], watchlist=[])
        assert result['items'][0]['data_status'] == 'missing'
        assert result['items'][0]['metrics']['sharpe'] is None


class TestEndpoint:
    def test_anonymous_returns_empty_honest_state(self, client):
        resp = client.get(f'{URL}?symbols=MGR_x')
        assert resp.status_code == 200
        body = resp.get_json()['data']
        assert body['items'] == []
        assert body['coverage']['requested'] == 0
