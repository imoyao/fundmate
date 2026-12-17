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
            db.query(Fund).filter(Fund.fund_code.in_(['000001', '000002', '999999'])).delete(synchronize_session=False)
            db.commit()

    purge()
    yield
    purge()


def _seed_fund(code, name, scale):
    with closing(market_session_factory()()) as db:
        db.add(Fund(fund_code=code, name=name, scale=scale))
        db.commit()


def _seed_metrics(code, *, max_drawdown=-35.0, sharpe=0.1, basis='acc_nav', fund_type_id=None):
    """快照口径=百分数：max_drawdown=-35.0 表示 -35%（fund_risk_metrics.py `*100`）。

    2026-12-17 前此默认是 -0.35（小数），配合旧阈值 DRAWDOWN_WARN=0.30 才通过；
    那不是测试对，是测试固化了错口径。改阈值到 30（百分数）后必须同步改这里。
    """
    with closing(market_session_factory()()) as db:
        db.add(
            FundRiskMetrics(
                fund_code=code,
                as_of=date(2026, 12, 16),
                fund_type_id=fund_type_id,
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
        assert result['coverage'] == {'requested': 0, 'with_metrics': 0, 'missing': 0, 'abnormal': 0}
        assert result['caveats']

    def test_only_six_digit_codes_and_source_merge(self):
        with closing(market_session_factory()()) as db:
            result = build_checkup(db, holding=['000001', 'MGR_x', 'SH600519'], watchlist=['000001.OF', '000002'])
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
        assert item['metrics']['max_drawdown'] == pytest.approx(-35.0)
        assert '近三年最大回撤较大' in item['labels']
        assert '最新规模偏小' in item['labels']
        assert item['managers'] == []
        # 标签是事实提醒，不含任何交易建议
        assert all('建议' not in label for label in item['labels'])

    def test_drawdown_threshold_uses_percent_not_fraction(self):
        """回归：快照是百分数，-5% 不该触发「回撤较大」（旧阈值 0.30 会误亮）。

        反向压测：把 fund_checkup.py 的 DRAWDOWN_WARN 换回 0.30，本例必败。
        """
        _seed_fund('000001', '小额回撤', 100.0)
        _seed_metrics('000001', max_drawdown=-5.0)
        with closing(market_session_factory()()) as db:
            result = build_checkup(db, holding=['000001'], watchlist=[])
        item = result['items'][0]
        assert item['metrics']['max_drawdown'] == pytest.approx(-5.0)
        assert '近三年最大回撤较大' not in item['labels']
        assert not item['is_abnormal']
        assert result['coverage']['abnormal'] == 0

    def test_peer_threshold_uses_0to100_scale(self, monkeypatch):
        """回归：同类分位是 0~100，分位 15 应触发「同类表现靠后」（旧阈值 0.20 不亮）。

        反向压测：把 PEER_WARN 换回 0.20，本例必败。
        """
        _seed_fund('000001', '同类靠后', 100.0)
        _seed_metrics('000001', max_drawdown=-5.0, fund_type_id=1)
        import app.services.fund_checkup as fc

        monkeypatch.setattr(fc, 'peer_percentiles_for', lambda db, codes: {'000001': {'sharpe': 15.0}})
        with closing(market_session_factory()()) as db:
            result = build_checkup(db, holding=['000001'], watchlist=[])
        item = result['items'][0]
        assert '同类表现靠后' in item['labels']
        assert item['is_abnormal']

    def test_abnormal_items_sorted_first(self):
        """异常优先排序：代码在前但纯缺数据的基金，必须排在代码在后的异常基金之后。"""
        _seed_fund('999999', '异常基金', 1.0)
        _seed_metrics('999999', max_drawdown=-35.0)
        with closing(market_session_factory()()) as db:
            result = build_checkup(db, holding=['000001', '999999'], watchlist=[])
        symbols = [item['symbol'] for item in result['items']]
        assert symbols == ['999999', '000001']
        assert result['items'][0]['is_abnormal'] is True
        assert result['items'][1]['is_abnormal'] is False
        assert result['coverage']['abnormal'] == 1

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
