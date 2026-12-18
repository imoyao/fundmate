# -*- coding: utf-8 -*-
"""ETF 数据连接器第一批批量入库 job：PCF / 分红 / 指数估值增强（2026-12-18）。

不联网、不碰系统 Key：打桩 ``invoke_etf`` 返回按真实响应字段构造的样本，
验证三张落点的覆盖式 upsert、幂等与「同日同指数不拆行」。
"""

from datetime import date

from app.domains.dividends.models import FundDividend
from app.domains.funds.models import EtfPcfDaily
from app.domains.indices.models import IndexValuation
from app.services.sync.jobs.etf_index_valuation_job import EtfIndexValuationJob
from app.services.sync.jobs.etf_pcf_daily_job import EtfPcfDailyJob
from app.services.sync.jobs.fund_dividend_job import FundDividendJob


def _pcf_payload():
    return {
        'recordCount': 2,
        'records': [
            {
                'innerCode': 808782,
                'tradingDay': '2026-12-18',
                'secuCode': '603993',
                'secuAbbr': '洛阳钼业',
                'secuInnerCode': 16766,
                'stockAmount': 1700.0,
                'cashSubstituteSignDescrip': '允许',
                'cashSubstituteSign': 1,
                'cashSubstituteProportion': None,
                'applyCashPremiumRate': 0.34,
                'redeemCashDiscountRate': 0.0,
                'fixedSubstituteSum': None,
                'applySubstituteSum': None,
                'redeemSubstituteSum': None,
                'updateTime': '2026-12-18 08:23:24',
                'firstIndustryName': '有色金属',
                'closePrice': 12.53,
            },
            {
                'tradingDay': '2026-12-18',
                'secuCode': '600000',
                'secuAbbr': '浦发银行',
                'stockAmount': 900.0,
                'firstIndustryName': '银行',
                'closePrice': 10.2,
            },
        ],
    }


def test_etf_pcf_daily_job_upsert_and_idempotent(db, monkeypatch):
    monkeypatch.setattr(
        'app.services.sync.jobs.etf_pcf_daily_job.invoke_etf',
        lambda capability, params: _pcf_payload(),
    )
    job = EtfPcfDailyJob(None, db)
    assert job.run(targets=['581090'])['status'] == 'success'
    job.run(targets=['581090'])  # 覆盖式：同键不重复插入

    rows = db.query(EtfPcfDaily).all()
    assert len(rows) == 2
    row = next(r for r in rows if r.secu_code == '603993')
    assert row.trading_day == date(2026, 12, 18)
    assert row.first_industry_name == '有色金属'
    assert float(row.close_price) == 12.53
    assert row.source == 'htbr'


def test_fund_dividend_job_upsert_and_idempotent(db, monkeypatch):
    payload = {
        'data': [
            {
                'trdCode': '510880',
                'eqyRecordDt': '2026-01-20',
                'dvdBenDt': '2025-12-31',
                'cashDvdPerShTax': 0.143,
                'payDt': '2026-01-26',
                'divPayDt': '2026-01-26',
            }
        ]
    }
    monkeypatch.setattr(
        'app.services.sync.jobs.fund_dividend_job.invoke_etf',
        lambda capability, params: payload,
    )
    job = FundDividendJob(None, db)
    assert job.run(targets=['510880'])['status'] == 'success'
    job.run(targets=['510880'])

    rows = db.query(FundDividend).all()
    assert len(rows) == 1
    assert rows[0].ex_record_date == date(2026, 1, 20)
    assert float(rows[0].cash_per_share) == 0.143
    assert rows[0].source == 'efund'


def test_index_valuation_job_enriches_existing_row(db, monkeypatch):
    """同日同指数只存一行：华泰补列不拆行、不抹中证口径列。"""
    db.add(
        IndexValuation(
            index_code='000300',
            index_name='沪深300',
            trade_date=date(2026, 12, 18),
            pe_1=13.82,
            dividend_yield_1=2.5,
            source='csindex',
        )
    )
    db.commit()

    payload = {
        'records': [
            {
                'indexCode': '000300',
                'indexName': '沪深300',
                'endDate': '2026-12-18',
                'peTtm': 13.43,
                'pbLf': 1.36,
                'psTtm': 1.48,
                'pcfTtm': 4.01,
                'peTtmPercentile': 52.94,
                'pbLfPercentile': 12.02,
                'dividendRatio': 2.75,
                'dividendRatioLyr': 2.88,
                'riskPremium': 6.05,
                'peg': 3.21,
            }
        ]
    }
    monkeypatch.setattr(
        'app.services.sync.jobs.etf_index_valuation_job.invoke_etf',
        lambda capability, params: payload,
    )
    assert EtfIndexValuationJob(None, db).run(targets=['000300'])['status'] == 'success'

    rows = db.query(IndexValuation).all()
    assert len(rows) == 1  # 没按 source 拆成第二行
    row = rows[0]
    assert float(row.pe_ttm) == 13.43
    assert float(row.pe_ttm_percentile) == 52.94
    assert row.source == 'csindex+htbr'
    assert float(row.pe_1) == 13.82  # 中证原列未被抹掉
