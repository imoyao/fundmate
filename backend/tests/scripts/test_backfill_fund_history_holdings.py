# -*- coding: utf-8 -*-
"""历史季报持仓回填脚本（``scripts/backfill_fund_history_holdings.py``）的护栏测试。

每条用例对应一条「不能被脚本做掉」的保证：

1. 空目标池**不退化全库**（funds 有行也不处理，直接退出）；
2. 只补**缺失**报告期：已有期的行不动（不重复写、不覆盖、不残留）；
3. 显式 ``--overwrite`` 才覆盖已有期（且只删本基金该期的行，别的基金不动）；
4. dry-run 不发起取数、不写一行；
5. **不写 `funds.equity_position`**（旧期回填绝不能覆盖最新期标量）；
6. 默认年份范围 = ``[当前年-2, 当前年]``，可覆盖，非法区间抛错；
7. 逐只回填：取数后按年份聚合、写入两张表、错峰 sleep 到位、单只失败不拖垮整批。
"""

import os
import sys

import pytest

_SCRIPTS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..', 'scripts'))
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

import backfill_fund_history_holdings as m  # noqa: E402

from app.domains.funds.models import Fund, FundHolding, FundIndustryAlloc  # noqa: E402


def _period_tuple(period: str) -> tuple:
    """`'2025Q2'` → `(2025, 2)`（`parse_report_period` 只认东财中文标签，这里直接按规范报告期拆）。"""
    return int(period[:4]), int(period[-1])


def _holding(period, code, ratio=1.0, *, basis=None, rank=1):
    from app.services.adapters.akshare_adapter.core import holding_basis_of, report_period_date

    parsed = _period_tuple(period)
    return {
        'fund_code': '008261',
        'report_period': period,
        'report_date': report_period_date(parsed),
        'holding_basis': basis or holding_basis_of(parsed[1]),
        'holdings': [
            {
                'stock_code': code,
                'stock_name': f'股{code}',
                'ratio': ratio,
                'shares': 10.0,
                'market_value': 100.0,
                'rank': rank,
            }
        ],
    }


def _industry(period, code='C', ratio=30.0):
    from app.services.adapters.akshare_adapter.core import report_period_date

    return {
        'fund_code': '008261',
        'report_period': period,
        'report_date': report_period_date(_period_tuple(period)),
        'items': [
            {'industry_code': code, 'industry_name': '制造业', 'scheme': 'csrc', 'ratio': ratio},
        ],
    }


def _add_holding_row(db, fund_code, period, stock_code, ratio, basis='top10'):
    db.add(
        FundHolding(
            fund_code=fund_code,
            report_period=period,
            report_date=None,
            holding_basis=basis,
            stock_code=stock_code,
            stock_name='旧行',
            ratio=ratio,
            shares=1.0,
            market_value=2.0,
            rank=1,
            source='eastmoney',
        )
    )


def _add_industry_row(db, fund_code, period, industry_code='C', ratio=1.0):
    db.add(
        FundIndustryAlloc(
            fund_code=fund_code,
            report_period=period,
            report_date=None,
            industry_code=industry_code,
            industry_name='旧行',
            scheme='csrc',
            ratio=ratio,
            source='eastmoney',
        )
    )


# ── 年份范围 ────────────────────────────────────────────────────────────────


def test_parse_year_range_defaults_to_current_minus_two():
    assert m.parse_year_range(None, None, current_year=2026) == (2024, 2026)


def test_parse_year_range_overrides():
    assert m.parse_year_range(2020, 2022, current_year=2026) == (2020, 2022)
    assert m.parse_year_range(2025, None, current_year=2026) == (2025, 2026)
    assert m.parse_year_range(None, 2025, current_year=2026) == (2024, 2025)


def test_parse_year_range_rejects_reversed_range():
    with pytest.raises(ValueError):
        m.parse_year_range(2025, 2023, current_year=2026)


def test_relative_sqlite_urls_anchor_to_backend_and_absolute_untouched(monkeypatch):
    """仓库根下还有旧 invest.db：相对 URL 必须锚到 backend/invest.db，绝对 URL/Turso 不动。"""
    monkeypatch.setenv('DEV_DATABASE_URL', 'sqlite:///./invest.db')
    monkeypatch.setenv('DATABASE_URL', 'sqlite:///./invest.db')
    monkeypatch.setenv('STAGING_DATABASE_URL', 'turso://example/db')
    m._anchor_sqlite_urls()

    anchored = os.environ['DEV_DATABASE_URL']
    assert anchored.startswith('sqlite:///')
    assert os.path.normpath(anchored[len('sqlite:///') :]) == str(m._BACKEND / 'invest.db')
    assert os.environ['DATABASE_URL'] == anchored
    assert os.environ['STAGING_DATABASE_URL'] == 'turso://example/db'

    # 幂等：已是绝对 URL 时再跑不变
    m._anchor_sqlite_urls()
    assert os.environ['DEV_DATABASE_URL'] == anchored


# ── 目标池 ──────────────────────────────────────────────────────────────────


def test_codes_argument_is_deduped_and_limited(db):
    codes = m.resolve_target_codes(db, ' 008261 , 110022,008261, ', limit=1)
    assert codes == ['008261']
    assert m.resolve_target_codes(db, '008261,110022', limit=10) == ['008261', '110022']


def test_default_pool_comes_from_resolve_targets(db, monkeypatch):
    monkeypatch.setattr(
        'app.services.sync.orchestrator.DataSyncOrchestrator.resolve_targets',
        lambda self, *a, **k: {'fund': ['008261', '110022'], 'stock': [], 'etf': []},
    )

    assert m.resolve_target_codes(db, '', limit=200) == ['008261', '110022']
    assert m.resolve_target_codes(db, '', limit=1) == ['008261']


def test_empty_pool_does_not_expand_to_whole_funds_table(db, monkeypatch):
    """funds 表里有基金 ≠ 目标池：空池直接退出，不退化全库、不发起任何取数。"""
    db.add(Fund(fund_code='008261', name='测试基金'))
    db.commit()
    monkeypatch.setattr(
        'app.services.sync.orchestrator.DataSyncOrchestrator.resolve_targets',
        lambda self, *a, **k: {'fund': [], 'stock': [], 'etf': []},
    )

    def _boom(*a, **k):
        raise AssertionError('空目标池不得发起取数')

    monkeypatch.setattr(m, '_fetch_holdings_history', _boom)
    monkeypatch.setattr(m, '_fetch_industry_history', _boom)

    assert m.resolve_target_codes(db, '', limit=200) == []
    assert m.main(['--apply']) == 0
    db.expire_all()
    assert db.query(FundHolding).count() == 0
    assert db.query(FundIndustryAlloc).count() == 0


# ── 只补缺失期 / overwrite ───────────────────────────────────────────────────


def test_select_missing_periods_skips_existing_unless_overwrite():
    periods = ['2025Q1', '2025Q2', '2025Q1']
    assert m.select_missing_periods(periods, {'2025Q1'}) == ['2025Q2']
    assert m.select_missing_periods(periods, {'2025Q1'}, overwrite=True) == ['2025Q1', '2025Q2']
    assert m.select_missing_periods(periods, set()) == ['2025Q1', '2025Q2']


def test_existing_periods_are_skipped_and_missing_ones_written(db):
    _add_holding_row(db, '008261', '2025Q1', '600519', ratio=9.99)
    _add_industry_row(db, '008261', '2025Q2', ratio=1.0)
    db.commit()

    holdings = [_holding('2025Q1', '600519', ratio=1.0), _holding('2025Q2', '000001', ratio=2.0)]
    industry = [_industry('2025Q2', ratio=50.0), _industry('2025Q4', ratio=30.0)]

    stats = m.persist_history(db, '008261', holdings, industry)
    db.commit()

    assert stats == {
        'holdings_periods': ['2025Q2'],
        'holdings_rows': 1,
        'industry_periods': ['2025Q4'],
        'industry_rows': 1,
    }

    db.expire_all()
    # 已有期原样保留（旧值 9.99、ratio 1.0 都没被覆盖）
    q1 = db.query(FundHolding).filter_by(fund_code='008261', report_period='2025Q1').one()
    assert float(q1.ratio) == 9.99
    # 缺失期已写入，basis 由季度决定（Q2 → full）
    q2 = db.query(FundHolding).filter_by(fund_code='008261', report_period='2025Q2').one()
    assert q2.stock_code == '000001'
    assert q2.holding_basis == 'full'
    assert q2.source == 'eastmoney'
    # 行业：2025Q2 保持旧行，2025Q4 新增
    assert float(db.query(FundIndustryAlloc).filter_by(fund_code='008261', report_period='2025Q2').one().ratio) == 1.0
    assert db.query(FundIndustryAlloc).filter_by(fund_code='008261', report_period='2025Q4').count() == 1


def test_overwrite_rewrites_existing_period_only_for_that_fund(db):
    _add_holding_row(db, '008261', '2025Q1', '600519', ratio=9.99)
    _add_industry_row(db, '008261', '2025Q1', ratio=1.0)
    # 另一只基金同期的行：绝不能被本基金的覆盖动作删掉
    _add_holding_row(db, '110022', '2025Q1', '600519', ratio=7.77)
    _add_industry_row(db, '110022', '2025Q1', ratio=7.77)
    db.commit()

    stats = m.persist_history(
        db,
        '008261',
        [_holding('2025Q1', '000001', ratio=5.55)],
        [_industry('2025Q1', ratio=40.0)],
        overwrite=True,
    )
    db.commit()

    assert stats['holdings_periods'] == ['2025Q1']
    assert stats['holdings_rows'] == 1
    assert stats['industry_periods'] == ['2025Q1']
    assert stats['industry_rows'] == 1

    db.expire_all()
    rows = db.query(FundHolding).filter_by(fund_code='008261', report_period='2025Q1').all()
    assert [(r.stock_code, float(r.ratio)) for r in rows] == [('000001', 5.55)]
    assert float(db.query(FundIndustryAlloc).filter_by(fund_code='008261', report_period='2025Q1').one().ratio) == 40.0

    other = db.query(FundHolding).filter_by(fund_code='110022', report_period='2025Q1').one()
    assert float(other.ratio) == 7.77
    assert float(db.query(FundIndustryAlloc).filter_by(fund_code='110022', report_period='2025Q1').one().ratio) == 7.77


# ── dry-run ─────────────────────────────────────────────────────────────────


def test_dry_run_fetches_nothing_and_writes_nothing(db, monkeypatch):
    def _boom(*a, **k):
        raise AssertionError('dry-run 不得发起取数')

    monkeypatch.setattr(m, '_fetch_holdings_history', _boom)
    monkeypatch.setattr(m, '_fetch_industry_history', _boom)

    assert m.main(['--codes', '008261']) == 0

    db.expire_all()
    assert db.query(FundHolding).count() == 0
    assert db.query(FundIndustryAlloc).count() == 0


# ── 不写 funds.equity_position ───────────────────────────────────────────────


def test_backfill_does_not_touch_funds_equity_position(db, monkeypatch):
    db.add(
        Fund(
            fund_code='008261',
            name='测试基金',
            equity_position=12.34,
            equity_position_period='2025Q4',
        )
    )
    db.commit()

    def fake_holdings(code, year):
        return [_holding('2025Q2', '600519', ratio=8.0)] if code == '008261' and year == 2025 else []

    def fake_industry(code, year):
        return [_industry('2025Q2', ratio=50.0)] if code == '008261' and year == 2025 else []

    summary = m.backfill_codes(
        db,
        ['008261'],
        (2024, 2025),
        sleep=0,
        fetch_holdings=fake_holdings,
        fetch_industry=fake_industry,
    )

    assert summary['hit_codes'] == 1
    assert summary['holdings_rows'] == 1
    assert summary['industry_rows'] == 1
    db.expire_all()
    fund = db.query(Fund).filter_by(fund_code='008261').one()
    assert float(fund.equity_position) == 12.34
    assert fund.equity_position_period == '2025Q4'
    # 明细确实写进去了（只有明细，标量不动）
    assert db.query(FundHolding).filter_by(fund_code='008261', report_period='2025Q2').count() == 1
    assert db.query(FundIndustryAlloc).filter_by(fund_code='008261', report_period='2025Q2').count() == 1


def test_apply_cli_writes_history_without_touching_scalar(db, monkeypatch):
    """走完整 CLI（--apply）路径：--codes + --from-year/--to-year，验证端到端接线。"""
    db.add(Fund(fund_code='008261', name='测试基金', equity_position=20.0, equity_position_period='2025Q4'))
    db.commit()

    def fake_holdings(code, year):
        if code == '008261' and year == 2025:
            return [_holding('2025Q1', '600519', ratio=8.0), _holding('2025Q2', '000001', ratio=2.0)]
        return []

    def fake_industry(code, year):
        if code == '008261' and year == 2025:
            return [_industry('2025Q1', ratio=45.0)]
        return []

    monkeypatch.setattr(m, '_fetch_holdings_history', fake_holdings)
    monkeypatch.setattr(m, '_fetch_industry_history', fake_industry)
    slept = []
    monkeypatch.setattr(m.time, 'sleep', lambda s: slept.append(s))

    rc = m.main(['--codes', '008261', '--from-year', '2025', '--to-year', '2025', '--apply', '--sleep', '0.5'])
    assert rc == 0
    assert slept == [0.5]  # 2 次取数（持仓 + 行业），最后一次后不再等

    db.expire_all()
    periods = sorted(p for (p,) in db.query(FundHolding.report_period).filter_by(fund_code='008261').distinct().all())
    assert periods == ['2025Q1', '2025Q2']
    assert db.query(FundIndustryAlloc).filter_by(fund_code='008261', report_period='2025Q1').count() == 1
    fund = db.query(Fund).filter_by(fund_code='008261').one()
    assert float(fund.equity_position) == 20.0
    assert fund.equity_position_period == '2025Q4'


# ── 逐只回填循环 ─────────────────────────────────────────────────────────────


def test_backfill_codes_aggregates_years_and_reports_hits(db, monkeypatch):
    def fake_holdings(code, year):
        if code == '008261' and year == 2024:
            return [_holding('2024Q4', '600519', ratio=9.0)]
        if code == '008261' and year == 2025:
            return [_holding('2025Q1', '600519', ratio=8.0)]
        return []

    def fake_industry(code, year):
        if code == '008261' and year == 2025:
            return [_industry('2025Q1', ratio=45.0)]
        return []

    slept = []
    summary = m.backfill_codes(
        db,
        ['008261', '110022'],
        (2024, 2025),
        sleep=1.2,
        fetch_holdings=fake_holdings,
        fetch_industry=fake_industry,
        sleep_fn=slept.append,
    )

    # 2 只 × 2 年 × 2 端点 = 8 次取数；最后一次后不再 sleep
    assert slept == [1.2] * 7
    assert summary['codes'] == 2
    assert summary['hit_codes'] == 1
    assert summary['holdings_rows'] == 2
    assert summary['industry_rows'] == 1
    assert summary['failed'] == []
    assert set(summary['details']) == {'008261'}

    db.expire_all()
    periods = sorted(p for (p,) in db.query(FundHolding.report_period).filter_by(fund_code='008261').distinct().all())
    assert periods == ['2024Q4', '2025Q1']
    assert db.query(FundHolding).filter_by(fund_code='110022').count() == 0


def test_backfill_codes_reports_no_upstream_data(db):
    summary = m.backfill_codes(
        db,
        ['008261'],
        (2024, 2024),
        sleep=0,
        fetch_holdings=lambda code, year: [],
        fetch_industry=lambda code, year: [],
    )

    assert summary['hit_codes'] == 0
    assert summary['holdings_rows'] == 0
    assert summary['industry_rows'] == 0
    assert summary['failed'] == []


def test_duplicate_rows_in_payload_are_deduped(db):
    """上游同键重复行只留首条（避免撞唯一约束把整只基金写崩）。"""
    rec = _holding('2025Q2', '600519', ratio=8.0)
    rec['holdings'].append(dict(rec['holdings'][0], ratio=8.0))
    stats = m.persist_history(db, '008261', [rec], [])
    db.commit()

    assert stats['holdings_rows'] == 1
    assert db.query(FundHolding).filter_by(fund_code='008261', report_period='2025Q2').count() == 1


def test_reversed_year_range_returns_nonzero(db):
    assert m.main(['--codes', '008261', '--from-year', '2025', '--to-year', '2023']) == 1
