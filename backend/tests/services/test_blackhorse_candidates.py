# -*- coding: utf-8 -*-
"""#3718 候选池：本地粗筛 / 只读缓存出口 / job 幂等与降级 / 端点信封。

DB 全用 conftest 的每用例临时文件库；HTTP 全部 patch，不打真实网络。
重点：请求路径零外部请求；空数据不造 0；外部源关停时保留旧快照。
"""

from __future__ import annotations

from datetime import date, datetime

import pytest

from app.core.db_factory import DATA_DOMAIN_REGISTRY, DOMAIN_MARKET
from app.domains.funds.models import BlackhorseCandidate, FundCompany, Manager
from app.services import blackhorse_candidate_service as service
from app.services.blackhorse_candidate_service import (
    MIN_MEDIAN_ANNUALIZED,
    build_candidate,
    median_annualized,
)
from app.services.sync.jobs import blackhorse_candidate_job as job_module
from app.services.sync.jobs.blackhorse_candidate_job import BlackhorseCandidateSyncJob


def _row(code, annualized, days=1200, current=True):
    return {
        'fund_code': code,
        'fund_name': f'基金{code}',
        'annualized_return': annualized,
        'days_in_office': days,
        'is_current': current,
    }


def _seed_manager(db, name='于洋', company='财通资管', scale=12.0, appointment=date(2019, 1, 1)):
    company_row = FundCompany(code=f'test_{name}', name=company)
    db.add(company_row)
    db.flush()
    mgr = Manager(
        name=name,
        mgr_code=f'mgr_{name}',
        company_id=company_row.id,
        sum_scale=scale,
        appointment_date=appointment,
    )
    db.add(mgr)
    db.commit()
    return mgr


class TestDomainRegistration:
    def test_candidate_table_registered_as_market(self):
        assert DATA_DOMAIN_REGISTRY['blackhorse_candidates'] == DOMAIN_MARKET


class TestLocalPool:
    def test_filters_small_scale_and_experienced_only(self, db, monkeypatch):
        monkeypatch.setattr(service, 'today_shanghai', lambda: date(2026, 12, 17))
        _seed_manager(db, '合格', scale=12.0)
        _seed_manager(db, '规模过大', scale=80.0)
        _seed_manager(db, '入行太短', scale=5.0, appointment=date(2025, 1, 1))
        db.add(Manager(name='无规模', mgr_code='no_scale', sum_scale=None, appointment_date=date(2019, 1, 1)))
        db.commit()

        pool = service.select_local_pool(db)
        assert [m['manager_name'] for m in pool] == ['合格']
        assert pool[0]['company_name'] == '财通资管'
        assert pool[0]['sum_scale'] == 12.0

    def test_empty_pool_is_skip_not_full_db(self, db):
        # 没有任何满足条件的经理 ⇒ 返回 []，不自动放大到全库
        assert service.select_local_pool(db) == []


class TestReadCache:
    def test_empty_db_returns_honest_empty_state(self, db):
        result = service.resolve_blackhorse_candidates(db)
        assert result == {
            'as_of': None,
            'stale': True,
            'empty_message': '暂无候选',
            'candidates': [],
        }

    def test_reads_only_latest_as_of_and_sorts_by_annualized(self, db, monkeypatch):
        monkeypatch.setattr(service, 'today_shanghai', lambda: date(2026, 12, 17))
        old = BlackhorseCandidate(
            mgr_id=1,
            manager_name='旧批次',
            median_annualized_return=0.99,
            as_of=date(2026, 9, 17),
            fetched_at=datetime(2026, 9, 17),
        )
        low = BlackhorseCandidate(
            mgr_id=2,
            manager_name='低回报',
            company_name='A基金',
            sum_scale=10.0,
            median_annualized_return=0.09,
            tenure_count=4,
            representative_fund_code='000001',
            as_of=date(2026, 12, 17),
            fetched_at=datetime(2026, 12, 17),
        )
        high = BlackhorseCandidate(
            mgr_id=3,
            manager_name='高回报',
            company_name='B基金',
            sum_scale=20.0,
            median_annualized_return=0.15,
            tenure_count=8,
            representative_fund_code='000002',
            representative_fund_name='代表作',
            representative_annualized_return=0.21,
            representative_days=1200,
            as_of=date(2026, 12, 17),
            fetched_at=datetime(2026, 12, 17),
        )
        db.add_all([old, low, high])
        db.commit()

        result = service.resolve_blackhorse_candidates(db)
        assert result['as_of'] == '2026-12-17'
        assert result['stale'] is False
        assert result['empty_message'] == ''
        assert [c['manager_name'] for c in result['candidates']] == ['高回报', '低回报']
        assert result['candidates'][0]['representative']['fund_code'] == '000002'
        assert result['candidates'][0]['representative']['annualized_return'] == 0.21
        assert result['candidates'][1]['representative']['fund_code'] == '000001'

    def test_stale_when_snapshot_older_than_refresh_window(self, db, monkeypatch):
        monkeypatch.setattr(service, 'today_shanghai', lambda: date(2026, 12, 17))
        db.add(
            BlackhorseCandidate(
                mgr_id=1,
                manager_name='旧快照',
                median_annualized_return=0.12,
                as_of=date(2026, 8, 1),
                fetched_at=datetime(2026, 8, 1),
            )
        )
        db.commit()
        result = service.resolve_blackhorse_candidates(db)
        assert result['stale'] is True
        assert result['candidates'][0]['manager_name'] == '旧快照'  # 旧数据仍展示，只是标旧


class TestSyncJob:
    @pytest.fixture
    def job(self, db):
        return BlackhorseCandidateSyncJob(db)

    def test_kill_switch_sends_no_request_and_keeps_old_rows(self, job, db, monkeypatch):
        db.add(
            BlackhorseCandidate(
                mgr_id=1,
                manager_name='旧快照',
                median_annualized_return=0.12,
                as_of=date(2026, 9, 1),
                fetched_at=datetime(2026, 9, 1),
            )
        )
        db.commit()
        monkeypatch.setattr(job_module, 'enabled', lambda: False)
        monkeypatch.setattr(
            job_module,
            'fetch_manager_tenures',
            lambda *a: pytest.fail('关停后不得发请求'),
        )
        result = job.run()
        assert result['stats']['reason'] == '源已关停，本轮不发任何请求'
        assert db.query(BlackhorseCandidate).count() == 1

    def test_job_upserts_candidates_and_is_idempotent(self, job, db, monkeypatch):
        _seed_manager(db)
        monkeypatch.setattr(job_module, 'enabled', lambda: True)
        monkeypatch.setattr(job_module.time, 'sleep', lambda _: None)
        rows = [
            _row('005679', 0.09, 932, current=False),
            _row('005682', 0.186, 2966),
            _row('011020', 0.077, 2140),
            _row('010715', -0.07, 1926),
        ]
        monkeypatch.setattr(job_module, 'fetch_manager_tenures', lambda *a: rows)

        first = job.run()
        assert first['stats']['success'] == 1
        row = db.query(BlackhorseCandidate).one()
        assert row.manager_name == '于洋'
        assert 0.08 < row.median_annualized_return < 0.12
        assert row.representative_fund_code == '005682'
        assert row.representative_annualized_return == 0.186

        second = job.run()
        assert second['stats']['success'] == 1
        assert db.query(BlackhorseCandidate).count() == 1  # 同日重跑覆盖，不堆行

    def test_no_candidate_keeps_old_snapshot(self, job, db, monkeypatch):
        _seed_manager(db, name='无可比任期', scale=9.0)
        db.add(
            BlackhorseCandidate(
                mgr_id=9,
                manager_name='上季候选',
                median_annualized_return=0.1,
                as_of=date(2026, 9, 1),
                fetched_at=datetime(2026, 9, 1),
            )
        )
        db.commit()
        monkeypatch.setattr(job_module, 'enabled', lambda: True)
        monkeypatch.setattr(job_module.time, 'sleep', lambda _: None)
        monkeypatch.setattr(job_module, 'fetch_manager_tenures', lambda *a: [])
        result = job.run()
        assert result['stats']['success'] == 0
        assert result['stats']['unavailable_count'] == 1
        assert db.query(BlackhorseCandidate).count() == 1


class TestCandidateThreshold:
    def test_median_needs_three_comparable_tenures(self):
        assert median_annualized([_row('1', 0.2), _row('2', 0.2)]) is None
        assert median_annualized([_row('1', 0.2), _row('2', 0.1), _row('3', 0.3)]) == 0.2
        assert median_annualized([_row('1', 0.2), _row('2', 0.1), _row('3', 0.2, 100)]) is None

    def test_real_performance_gate_drops_mediocre_manager(self):
        manager = {'mgr_id': 1, 'manager_name': '张坤', 'company_name': '易方达基金', 'sum_scale': 30.0}
        mediocre = build_candidate(
            manager, [_row('118001', 0.042, 4586), _row('005827', 0.04, 2975), _row('110011', 0.041, 3269)]
        )
        assert mediocre is None  # 4.1% 中位数不够格，不凑数

    def test_strong_manager_passes_and_binds_current_representative(self):
        manager = {'mgr_id': 2, 'manager_name': '于洋', 'company_name': '财通资管', 'sum_scale': 12.0}
        rows = [
            _row('005679', 0.09, 932, current=False),
            _row('005682', 0.186, 2966),
            _row('011020', 0.077, 2140),
            _row('010715', -0.07, 1926),
        ]
        candidate = build_candidate(manager, rows)
        assert candidate is not None
        assert 0.08 < candidate['median_annualized_return'] < 0.12
        assert candidate['median_annualized_return'] >= MIN_MEDIAN_ANNUALIZED
        assert candidate['representative_fund_code'] == '005682'
        assert candidate['tenure_count'] == 4

    def test_no_current_representative_means_no_candidate(self):
        manager = {'mgr_id': 3, 'manager_name': '已卸任', 'company_name': '某基金', 'sum_scale': 8.0}
        rows = [_row('000001', 0.2), _row('000002', 0.15), _row('000003', 0.1, current=False)]
        assert build_candidate(manager, rows) is not None
        rows[0]['is_current'] = False
        rows[1]['is_current'] = False
        assert build_candidate(manager, rows) is None
