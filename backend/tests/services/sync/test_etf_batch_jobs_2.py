# -*- coding: utf-8 -*-
"""ETF 数据连接器第二批批量入库 job：盈利预测 / 风险指标 / 指数资金流。

不联网、不碰系统 Key：打桩 ``invoke_etf`` 返回按真实响应字段构造的样本，验证
三张落点的字段映射、覆盖式 upsert 与幂等。样本字段来自 2026-12-18 系统 Key 实测。
"""

from datetime import date

from app.domains.indices.models import CapitalFlowDaily, FundRiskMetricsExt, IndexEarningForecast
from app.services.sync.jobs.capital_flow_daily_job import CapitalFlowDailyJob
from app.services.sync.jobs.fund_risk_ext_job import FundRiskExtJob
from app.services.sync.jobs.index_earning_forecast_job import IndexEarningForecastJob


def _forecast_payload():
    return {
        'innerCode': 16930,
        'recordCount': 2,
        'records': [
            {
                'indexname': '沪深300',
                'indexcode': '000300',
                'feps': 1.0874,
                'fepsyoy': None,
                'foperatingincome': 4262826278.1123,
                'foperatingincomeyoy': None,
                'fnpparentcomowners': 473993241.8926,
                'fnpparentcomownersyoy': None,
                'ifforecast': '实际',
                'forecastyear': 2025,
                'enddate': '2026-12-18',
                'indexobject': 3145,
                'fundobject': '16930',
                'fundcode': '510300',
            },
            {
                'indexname': '沪深300',
                'indexcode': '000300',
                'feps': 1.2207,
                'fepsyoy': 12.2602,
                'foperatingincome': 4613810620.9448,
                'foperatingincomeyoy': 8.2336,
                'fnpparentcomowners': 591735354.1107,
                'fnpparentcomownersyoy': 24.8404,
                'ifforecast': '预测',
                'forecastyear': 2026,
                'enddate': '2026-12-18',
                'indexobject': 3145,
                'fundobject': '16930',
                'fundcode': '510300',
            },
        ],
    }


def test_index_earning_forecast_job_upsert_and_idempotent(db, monkeypatch):
    monkeypatch.setattr(
        'app.services.sync.jobs.index_earning_forecast_job.invoke_etf',
        lambda capability, params: _forecast_payload(),
    )
    job = IndexEarningForecastJob(None, db)
    assert job.run(targets=['510300'])['status'] == 'success'
    job.run(targets=['510300'])

    rows = db.query(IndexEarningForecast).all()
    assert len(rows) == 2
    forecast = next(r for r in rows if r.forecast_year == 2026)
    assert forecast.index_code == '000300'
    assert forecast.enddate == date(2026, 12, 18)
    assert float(forecast.eps) == 1.2207
    assert float(forecast.eps_yoy) == 12.2602
    assert forecast.is_forecast == '预测'
    assert forecast.source == 'htbr'


def _risk_payload():
    return {
        'result': {
            'INF_FUND_PERF': {
                'code': '0000',
                'result': [
                    {
                        'FUND_WINDCODE': '510300.SH',
                        'FUND_CODE': '510300',
                        'TRADE_DATE': '20261217',
                        'ALPHA_1Y': 0.000072,
                        'BETA_1Y': 0.991837,
                        'SHARP_RATIO_1Y': -0.035923,
                        'STDEV_1Y': 0.011324,
                        'MAXDRAWDOWN_1Y': -21.93482448,
                        'ANNL_RETURN': -11.005077,
                        'TK_ERR_D': 0.002762,
                    }
                ],
            }
        }
    }


def test_fund_risk_ext_job_upsert_and_idempotent(db, monkeypatch):
    monkeypatch.setattr(
        'app.services.sync.jobs.fund_risk_ext_job.invoke_etf',
        lambda capability, params: _risk_payload(),
    )
    job = FundRiskExtJob(None, db)
    assert job.run(targets=['510300'])['status'] == 'success'
    job.run(targets=['510300'])

    rows = db.query(FundRiskMetricsExt).all()
    assert len(rows) == 1
    row = rows[0]
    assert row.trade_date == date(2026, 12, 17)
    assert row.fund_windcode == '510300.SH'
    assert float(row.beta_1y) == 0.991837
    assert float(row.alpha_1y) == 0.000072
    assert row.source == 'fsfund'


def _flow_payload():
    return {
        'result': {
            'INF_INDX_CAP_DIRECT': {
                'code': '0000',
                'result': [
                    {
                        'TYPE': 'STK',
                        'INDX_WINDCODE': '000300.SH',
                        'TRADE_DT': '20261217',
                        'NET_FLOW_IN': -562.124498864,
                    },
                    {
                        'TYPE': 'STK',
                        'INDX_WINDCODE': '000300.SH',
                        'TRADE_DT': '20261216',
                        'NET_FLOW_IN': 5191.0222706224,
                    },
                ],
            }
        }
    }


def test_capital_flow_daily_job_upsert_and_idempotent(db, monkeypatch):
    monkeypatch.setattr(
        'app.services.sync.jobs.capital_flow_daily_job.invoke_etf',
        lambda capability, params: _flow_payload(),
    )
    job = CapitalFlowDailyJob(None, db)
    assert job.run(targets=['000300.SH'])['status'] == 'success'
    job.run(targets=['000300.SH'])

    rows = db.query(CapitalFlowDaily).all()
    assert len(rows) == 2
    row = next(r for r in rows if r.trade_date == date(2026, 12, 17))
    assert row.scope == 'index'
    assert row.target_code == '000300.SH'
    assert float(row.net_inflow) == -562.124498864
    assert row.flow_type == 'STK'
    assert row.source == 'fsfund'


def test_index_earning_forecast_job_resolves_inner_code_via_fund_resolve(db, monkeypatch):
    """innerCode 解析优先走华泰 fund-resolve 并落 external_id_mapping 缓存。"""
    from app.domains.funds.models import ExternalIdMapping

    calls = []

    def fake(capability, params):
        calls.append((capability, params))
        if capability == 'htbr_fund_resolve':
            return {
                'matchCount': 1,
                'candidates': [
                    {
                        'innerCode': '16930',
                        'secuCode': '510300',
                        'gilCode': '510300.OF',
                        'matchedNames': ['沪深300ETF'],
                    }
                ],
            }
        return _forecast_payload()

    monkeypatch.setattr('app.services.sync.jobs.index_earning_forecast_job.invoke_etf', fake)
    job = IndexEarningForecastJob(None, db)
    assert job.run(targets=['510300'])['status'] == 'success'
    assert calls[0] == ('htbr_fund_resolve', {'secuCode': '510300'})
    row = db.query(ExternalIdMapping).one()
    assert (row.platform, row.entity_type, row.name) == ('htbr', 'fund', '510300')
    assert row.external_id == '16930'
    assert row.source == 'resolve'
    assert db.query(IndexEarningForecast).count() == 2
