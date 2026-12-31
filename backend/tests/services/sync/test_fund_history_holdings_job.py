# -*- coding: utf-8 -*-
"""历史持仓 / 行业配置「只补缺期」月度 job 与补缺规划护栏（#4066 后续）。"""

from datetime import date
from unittest.mock import MagicMock

from app.domains.funds.models import Fund, FundHolding, FundIndustryAlloc
from app.services.common.job_base import JobStatus
from app.services.sync import fund_holdings_history as history
from app.services.sync.jobs.fund_history_holdings_job import FundHistoryHoldingsJob

LATEST = '2026Q3'
#: 最新期 2026Q3 的 3 年窗口（2024Q1～2026Q3，共 11 期）
WINDOW = [f'{y}Q{q}' for y in (2024, 2025, 2026) for q in range(1, 5) if (y, q) <= (2026, 3)]


def _add_fund(db, code, create_time=None, equity_position=None, equity_period=None):
    db.add(
        Fund(
            fund_code=code,
            name=f'基金{code}',
            create_time=create_time,
            equity_position=equity_position,
            equity_position_period=equity_period,
        )
    )


def _holding_row(code, period, stock='600519', ratio=5.0, basis='top10'):
    return FundHolding(
        fund_code=code,
        report_period=period,
        report_date=None,
        holding_basis=basis,
        stock_code=stock,
        stock_name='测试股',
        ratio=ratio,
        shares=1.0,
        market_value=10.0,
        rank=1,
        source='eastmoney',
    )


def _industry_row(code, period, industry='C', ratio=30.0):
    return FundIndustryAlloc(
        fund_code=code,
        report_period=period,
        report_date=None,
        industry_code=industry,
        industry_name='制造业',
        scheme='csrc',
        ratio=ratio,
        source='eastmoney',
    )


def _seed_period(db, code, period, *, holdings=True, industry=True):
    if holdings:
        db.add(_holding_row(code, period))
    if industry:
        db.add(_industry_row(code, period))


def _fake_records(code, period, *, stock='600519', ratio=5.0):
    return {
        'holdings': [
            {
                'fund_code': code,
                'report_period': period,
                'report_date': None,
                'holding_basis': 'top10' if period[-1] in '13' else 'full',
                'holdings': [
                    {
                        'stock_code': stock,
                        'stock_name': '测试股',
                        'ratio': ratio,
                        'shares': 1.0,
                        'market_value': 10.0,
                        'rank': 1,
                    }
                ],
            }
        ],
        'industry': [
            {
                'fund_code': code,
                'report_period': period,
                'report_date': None,
                'items': [{'industry_code': 'C', 'industry_name': '制造业', 'scheme': 'csrc', 'ratio': 30.0}],
            }
        ],
    }


# ── 规划：只补缺期、尊重锚点与窗口 ─────────────────────────────────────


def test_plan_skips_complete_young_and_no_holdings_funds(db):
    # 完整基金：11 期持仓 + 行业 → 无缺期
    _add_fund(db, '000001', create_time=date(2015, 1, 1))
    for period in WINDOW:
        _seed_period(db, '000001', period)
    # 缺期基金：只有 2026Q3 → 缺 2024Q1～2026Q2（10 期）
    _add_fund(db, '000002', create_time=date(2015, 1, 1))
    _seed_period(db, '000002', '2026Q3')
    # 新基金：2025-03-31 成立，只需 2025Q1～2026Q3（7 期），已齐 → 不补
    _add_fund(db, '000003', create_time=date(2025, 3, 31))
    for period in [p for p in WINDOW if p >= '2025Q1']:
        _seed_period(db, '000003', period)
    # 无任何持仓行（纯债等）→ 不追
    _add_fund(db, '000004', create_time=date(2015, 1, 1))
    db.commit()

    plan = history.plan_history_backfill(db, ['000001', '000002', '000003', '000004'], latest_period=LATEST)

    assert plan['latest_period'] == LATEST
    assert plan['pool_size'] == 4
    assert plan['codes'] == ['000002']
    assert plan['years_by_code'] == {'000002': [2024, 2025, 2026]}
    assert len(plan['missing_periods_by_code']['000002']) == 10
    assert plan['deferred'] == 0


def test_plan_includes_industry_gap_only_when_industry_history_exists(db):
    # 基金 A：持仓全但行业只有最新一期 → 行业缺期也要补
    _add_fund(db, '000010', create_time=date(2015, 1, 1))
    for period in WINDOW:
        _seed_period(db, '000010', period, holdings=True, industry=(period == '2026Q3'))
    # 基金 B：持仓全、行业一行都没有（QDII 等本就无行业披露）→ 不补
    _add_fund(db, '000011', create_time=date(2015, 1, 1))
    for period in WINDOW:
        _seed_period(db, '000011', period, holdings=True, industry=False)
    db.commit()

    plan = history.plan_history_backfill(db, ['000010', '000011'], latest_period=LATEST)

    assert plan['codes'] == ['000010']
    assert plan['years_by_code'] == {'000010': [2024, 2025, 2026]}
    assert '2024Q1' in plan['missing_periods_by_code']['000010']


def test_plan_limit_reports_deferred(db):
    for code in ('000020', '000021', '000022'):
        _add_fund(db, code, create_time=date(2015, 1, 1))
        _seed_period(db, code, '2026Q3')
    db.commit()

    plan = history.plan_history_backfill(db, ['000020', '000021', '000022'], limit=2, latest_period=LATEST)

    assert plan['codes'] == ['000020', '000021']
    assert plan['deferred'] == 1
    assert plan['pool_size'] == 3


def test_plan_empty_pool_or_no_latest_period_is_empty(db):
    assert history.plan_history_backfill(db, [])['codes'] == []
    assert history.plan_history_backfill(db, ['000001'])['codes'] == []


# ── job：只对缺失年份取数、只写明细、幂等 ───────────────────────────────


def _job(db, **kwargs):
    return FundHistoryHoldingsJob(MagicMock(), db, sleep_seconds=0, **kwargs)


def test_job_fetches_only_missing_years_and_is_idempotent(db, monkeypatch):
    _add_fund(db, '000002', create_time=date(2015, 1, 1))
    _seed_period(db, '000002', '2026Q3')
    db.commit()

    asked = []

    def fake_holdings(code, year):
        asked.append(('h', code, year))
        periods = [f'{year}Q{q}' for q in range(1, 5) if f'{year}Q{q}' <= LATEST]
        return [rec for period in periods for rec in _fake_records(code, period)['holdings']]

    def fake_industry(code, year):
        asked.append(('i', code, year))
        periods = [f'{year}Q{q}' for q in range(1, 5) if f'{year}Q{q}' <= LATEST]
        return [rec for period in periods for rec in _fake_records(code, period)['industry']]

    job = _job(db)
    monkeypatch.setattr(job, '_fetch_holdings', fake_holdings)
    monkeypatch.setattr(job, '_fetch_industry', fake_industry)

    result = job.run(full_sync=False, targets=['000002'])
    assert result['status'] == 'success'
    assert asked == [
        ('h', '000002', 2024),
        ('i', '000002', 2024),
        ('h', '000002', 2025),
        ('i', '000002', 2025),
        ('h', '000002', 2026),
        ('i', '000002', 2026),
    ]

    db.expire_all()
    periods = sorted(p for (p,) in db.query(FundHolding.report_period).filter_by(fund_code='000002').distinct().all())
    assert periods == WINDOW
    assert job.stats['planned_funds'] == 1
    assert job.stats['holdings_rows'] == 10  # 11 期中 2026Q3 已存在 → 只补 10 期
    assert job.stats['industry_rows'] == 10

    # 第二轮：无缺期 → 不再发任何请求（零外部请求、成功跳过）
    asked.clear()
    job2 = _job(db)
    monkeypatch.setattr(job2, '_fetch_holdings', lambda code, year: (_ for _ in ()).throw(AssertionError('不应取数')))
    monkeypatch.setattr(job2, '_fetch_industry', lambda code, year: (_ for _ in ()).throw(AssertionError('不应取数')))
    result2 = job2.run(full_sync=False, targets=['000002'])
    assert result2['status'] == 'success'
    assert asked == []
    assert job2.stats['planned_funds'] == 0


def test_job_preserves_existing_period_and_equity_position_scalar(db, monkeypatch):
    _add_fund(db, '000030', create_time=date(2015, 1, 1), equity_position=12.34, equity_period='2026Q2')
    _seed_period(db, '000030', '2026Q2')
    db.commit()
    existing = db.query(FundHolding).filter_by(fund_code='000030', report_period='2026Q2').one()
    existing.ratio = 9.9
    db.commit()

    def fake_holdings(code, year):
        records = []
        for period in ('2025Q4', '2026Q2'):
            rec = _fake_records(code, period, ratio=1.0)['holdings'][0]
            records.append(rec)
        return records

    def fake_industry(code, year):
        return [_fake_records(code, p)['industry'][0] for p in ('2025Q4', '2026Q2')]

    job = _job(db)
    monkeypatch.setattr(job, '_fetch_holdings', fake_holdings)
    monkeypatch.setattr(job, '_fetch_industry', fake_industry)
    # 只让规划看到 2026Q2 之前缺 2025Q4 / 2024 等；取数 fake 只需返回缺失年之一
    result = job.run(full_sync=False, targets=['000030'])
    assert result['status'] == 'success'

    db.expire_all()
    old = db.query(FundHolding).filter_by(fund_code='000030', report_period='2026Q2').one()
    assert float(old.ratio) == 9.9, '已有期次不得被覆盖'
    new = db.query(FundHolding).filter_by(fund_code='000030', report_period='2025Q4').all()
    assert new, '缺失期次应写入'
    fund = db.query(Fund).filter_by(fund_code='000030').one()
    assert float(fund.equity_position) == 12.34
    assert fund.equity_position_period == '2026Q2'


def test_job_empty_or_full_targets_and_no_gap_make_no_requests(db, monkeypatch):
    job = _job(db)
    monkeypatch.setattr(job, '_fetch_holdings', lambda code, year: (_ for _ in ()).throw(AssertionError('不应取数')))
    monkeypatch.setattr(job, '_fetch_industry', lambda code, year: (_ for _ in ()).throw(AssertionError('不应取数')))

    assert job.run(targets=[])['status'] == 'success'
    assert job.status == JobStatus.SUCCESS

    job_full = _job(db)
    monkeypatch.setattr(
        job_full, '_fetch_holdings', lambda code, year: (_ for _ in ()).throw(AssertionError('不应取数'))
    )
    assert job_full.run(targets=['__full__'])['status'] == 'success'

    # 完整基金：无缺期 → 零请求
    _add_fund(db, '000040', create_time=date(2015, 1, 1))
    for period in WINDOW:
        _seed_period(db, '000040', period)
    db.commit()
    job_complete = _job(db)
    monkeypatch.setattr(
        job_complete, '_fetch_holdings', lambda code, year: (_ for _ in ()).throw(AssertionError('不应取数'))
    )
    monkeypatch.setattr(
        job_complete, '_fetch_industry', lambda code, year: (_ for _ in ()).throw(AssertionError('不应取数'))
    )
    result = job_complete.run(targets=['000040'])
    assert result['status'] == 'success'
    assert job_complete.stats['planned_funds'] == 0


def test_job_upstream_empty_is_success_without_writes(db, monkeypatch):
    _add_fund(db, '000050', create_time=date(2015, 1, 1))
    _seed_period(db, '000050', '2026Q3')
    db.commit()
    before = db.query(FundHolding).filter_by(fund_code='000050').count()

    job = _job(db)
    monkeypatch.setattr(job, '_fetch_holdings', lambda code, year: [])
    monkeypatch.setattr(job, '_fetch_industry', lambda code, year: [])
    result = job.run(targets=['000050'])

    assert result['status'] == 'success'
    db.expire_all()
    assert db.query(FundHolding).filter_by(fund_code='000050').count() == before


def test_job_throttles_between_requests(db, monkeypatch):
    _add_fund(db, '000060', create_time=date(2025, 1, 1))
    _seed_period(db, '000060', '2026Q3')
    db.commit()

    slept = []
    job = FundHistoryHoldingsJob(MagicMock(), db, sleep_seconds=0.3)
    monkeypatch.setattr(job, '_fetch_holdings', lambda code, year: [])
    monkeypatch.setattr(job, '_fetch_industry', lambda code, year: [])
    monkeypatch.setattr('app.services.sync.jobs.fund_history_holdings_job.time.sleep', slept.append)

    job.run(targets=['000060'])
    assert slept  # 缺失年份多轮请求之间有错峰 sleep，且不为空
    assert all(seconds == 0.3 for seconds in slept)


# ── 接线：调度模板 / 常驻名单 / CLI 目标池 / 全量范围闸门 ──────────────


def test_scheduler_and_cli_wiring():
    from app.services import scheduler as ds
    from app.services.sync.orchestrator import SYMBOL_BACKFILL_JOBS
    from app.tools.sync_metadata import DB_POOL_JOBS, FUND_TARGET_JOBS

    template = next(t for t in ds._JOB_TEMPLATES if t[0] == 'fund_history_holdings')
    assert template[3] == '0 3 1 * *'
    assert template[4] == ('fund', 'etf')
    assert template[1] == 'SCHEDULER_FUND_HISTORY_HOLDINGS_ENABLED'
    assert template[2] == 'SCHEDULER_FUND_HISTORY_HOLDINGS_CRON'
    assert 'fund_history_holdings' in ds.REST_DAY_JOB_NAMES
    assert 'fund_history_holdings' in SYMBOL_BACKFILL_JOBS
    assert DB_POOL_JOBS['fund_history_holdings'] == ('fund', 'etf')
    assert 'fund_history_holdings' in FUND_TARGET_JOBS
