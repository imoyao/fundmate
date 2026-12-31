# -*- coding: utf-8 -*-
"""#3718 候选池：本地粗筛 / 只读缓存出口 / job 幂等与降级 / 端点信封。

DB 全用 conftest 的每用例临时文件库；HTTP 全部 patch，不打真实网络。
重点：请求路径零外部请求；空数据不造 0；外部源关停时保留旧快照。
"""

from __future__ import annotations

from datetime import date, datetime

import pytest

from app.core.db_factory import DATA_DOMAIN_REGISTRY, DOMAIN_MARKET
from app.domains.funds.models import BlackhorseCandidate, BlackhorseCandidateRun, FundCompany, Manager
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
        _seed_manager(db, '规模过大', scale=150.0)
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

    def test_pool_covers_all_eligible_managers_without_sampling(self, db, monkeypatch):
        """全市场池：不再按规模分层抽样 400 人，合格经理全部入池。"""
        monkeypatch.setattr(service, 'today_shanghai', lambda: date(2026, 12, 17))
        for index, scale in enumerate([1.0, 12.0, 80.0]):
            _seed_manager(db, f'层{index}', scale=scale)
        pool = service.select_local_pool(db)
        assert sorted(m['sum_scale'] for m in pool) == [1.0, 12.0, 80.0]
        assert sorted(m['manager_name'] for m in pool) == ['层0', '层1', '层2']
        assert all('scale_tier' not in m for m in pool)

    def test_pool_has_no_upper_cap(self, db, monkeypatch):
        """超过旧抽样上限 400 人时同样全部返回（不截断）。"""
        monkeypatch.setattr(service, 'today_shanghai', lambda: date(2026, 12, 17))
        company_row = FundCompany(code='cap_co', name='测试基金')
        db.add(company_row)
        db.flush()
        db.add_all(
            [
                Manager(
                    name=f'经理{index}',
                    mgr_code=f'cap_{index}',
                    company_id=company_row.id,
                    sum_scale=10.0,
                    appointment_date=date(2019, 1, 1),
                )
                for index in range(450)
            ]
        )
        db.commit()
        assert len(service.select_local_pool(db)) == 450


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
        assert result['candidates'][0]['passed_tenure_ratio'] is None  # 旧快照无字段，不造 0
        assert result['candidates'][0]['representative']['health_flags'] == []
        assert result['candidates'][0]['representative']['max_drawdown_1y'] is None

    def test_candidate_carries_mgr_code_for_detail_link(self, db, monkeypatch):
        """经理名要能点进经理详情页：出参必须带 mgr_code（空白 / 无经理行时为 None）。"""
        monkeypatch.setattr(service, 'today_shanghai', lambda: date(2026, 12, 17))
        mgr = _seed_manager(db, '于洋', scale=12.0)
        db.add_all(
            [
                BlackhorseCandidate(
                    mgr_id=mgr.id,
                    manager_name=mgr.name,
                    median_annualized_return=0.12,
                    as_of=date(2026, 12, 17),
                    fetched_at=datetime(2026, 12, 17),
                ),
                BlackhorseCandidate(
                    mgr_id=99999,
                    manager_name='无主行',
                    median_annualized_return=0.11,
                    as_of=date(2026, 12, 17),
                    fetched_at=datetime(2026, 12, 17),
                ),
            ]
        )
        db.commit()

        result = service.resolve_blackhorse_candidates(db)
        by_name = {c['manager_name']: c for c in result['candidates']}
        assert by_name['于洋']['mgr_code'] == mgr.mgr_code
        assert by_name['无主行']['mgr_code'] is None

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
        monkeypatch.setattr(
            job_module,
            'fetch_fund_health',
            lambda code: {
                'max_drawdown_1y': 0.31,
                'current_drawdown': 0.2,
                'latest_scale': 18.5,
                'latest_report_date': '2026-09-30',
                'scale_change_ratio': -0.25,
                'health_flags': ['近一年回撤较大', '最新披露规模环比下降'],
            },
        )

        first = job.run()
        assert first['stats']['success'] == 1
        row = db.query(BlackhorseCandidate).one()
        assert row.manager_name == '于洋'
        assert 0.08 < row.median_annualized_return < 0.12
        assert row.representative_fund_code == '005682'
        assert row.representative_annualized_return == 0.186
        assert row.passed_tenure_ratio == 0.5
        assert row.representative_max_drawdown_1y == 0.31
        assert '近一年回撤较大' in row.representative_health_flags

        # 同日旧行（本轮已落选）必须在整批替换时清掉，读侧 MAX(as_of) 才不会拿到混合快照
        db.add(
            BlackhorseCandidate(
                mgr_id=99,
                manager_name='上轮落选',
                median_annualized_return=0.2,
                as_of=first['stats'].get('as_of') or datetime.now().date(),
                fetched_at=datetime.now(),
            )
        )
        db.commit()
        second = job.run()
        assert second['stats']['success'] == 1
        rows = db.query(BlackhorseCandidate).all()
        assert len(rows) == 1  # 旧批残留被清掉，只剩本轮结果
        assert rows[0].manager_name == '于洋'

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
        assert result['stats']['skipped_targets'] == ['无可比任期']
        assert result['stats']['skipped_targets_count'] == 1
        assert result['stats']['errors'] == []
        assert 'unavailable' not in result['stats']
        assert db.query(BlackhorseCandidate).count() == 1

    def test_fetch_error_goes_to_errors_not_skipped_targets(self, job, db, monkeypatch):
        """#4051：抓取抛错进 errors（附 target/stage/reason），不混进合法空 skipped_targets。"""
        _seed_manager(db, name='抓失败的经理', scale=9.0)
        monkeypatch.setattr(job_module, 'enabled', lambda: True)
        monkeypatch.setattr(job_module.time, 'sleep', lambda _: None)
        monkeypatch.setattr(
            job_module,
            'fetch_manager_tenures',
            lambda *a: (_ for _ in ()).throw(RuntimeError('fundfof 上游 503')),
        )
        result = job.run()
        assert result['stats']['errors'] == [
            {'target': '抓失败的经理', 'stage': 'blackhorse_tenure_fetch', 'reason': 'fundfof 上游 503'}
        ]
        assert result['stats']['skipped_targets'] == []
        assert result['stats']['skipped_targets_count'] == 0
        assert result['stats']['failed'] == 1


class TestBatchedRun:
    """2026-12-31：全市场一轮约半小时，分批写库 + 断点续跑 + 完成闸门。"""

    @pytest.fixture
    def job(self, db):
        return BlackhorseCandidateSyncJob(db)

    HEALTH = {
        'max_drawdown_1y': 0.2,
        'current_drawdown': 0.1,
        'latest_scale': 15.0,
        'latest_report_date': '2026-09-30',
        'scale_change_ratio': -0.1,
        'health_flags': [],
    }

    ROWS = [
        _row('005679', 0.09, 932, current=False),
        _row('005682', 0.186, 2966),
        _row('011020', 0.077, 2140),
        _row('010715', -0.07, 1926),
    ]

    def test_interrupted_run_commits_batches_but_hides_partial_snapshot(self, job, db, monkeypatch):
        first = _seed_manager(db, '甲经理', scale=10.0)
        _seed_manager(db, '乙经理', scale=11.0)
        monkeypatch.setattr(job_module, 'enabled', lambda: True)
        monkeypatch.setattr(job_module.time, 'sleep', lambda _: None)
        monkeypatch.setattr(job_module, 'BATCH_MANAGERS', 1)
        fetched: list[str] = []

        def fake_fetch(name, company):
            fetched.append(name)
            return self.ROWS

        monkeypatch.setattr(job_module, 'fetch_manager_tenures', fake_fetch)
        health_calls = {'n': 0}

        def crashing_health(code):
            health_calls['n'] += 1
            if health_calls['n'] == 2:
                raise RuntimeError('中途重启/异常')
            return self.HEALTH

        monkeypatch.setattr(job_module, 'fetch_fund_health', crashing_health)

        with pytest.raises(RuntimeError):
            job.run()

        # 第一批已提交：候选行 + 游标都落库了
        assert db.query(BlackhorseCandidate).count() == 1
        run_row = db.query(BlackhorseCandidateRun).one()
        assert run_row.status == 'running'
        assert run_row.last_mgr_id == first.id
        assert run_row.candidates == 1

        # 但读侧不能把半批当完整快照展示
        assert service.resolve_blackhorse_candidates(db)['candidates'] == []

        # 续跑：跳过已处理的甲，只抓乙；完成后方才发布
        monkeypatch.setattr(job_module, 'fetch_fund_health', lambda code: self.HEALTH)
        fetched.clear()
        result = job.run()
        assert fetched == ['乙经理']
        assert result['stats']['success'] == 2
        assert db.query(BlackhorseCandidate).count() == 2
        assert db.query(BlackhorseCandidateRun).one().status == 'complete'
        resolved = service.resolve_blackhorse_candidates(db)
        assert [c['manager_name'] for c in resolved['candidates']] == ['甲经理', '乙经理']

    def test_partial_run_keeps_previous_complete_snapshot_visible(self, job, db, monkeypatch):
        _seed_manager(db, '甲经理', scale=10.0)
        old = BlackhorseCandidate(
            mgr_id=99,
            manager_name='上季已发布',
            median_annualized_return=0.12,
            as_of=date(2026, 9, 30),
            fetched_at=datetime(2026, 9, 30),
        )
        db.add(old)
        db.add(
            BlackhorseCandidateRun(
                as_of=date(2026, 9, 30),
                status='complete',
                last_mgr_id=None,
                processed=1,
                candidates=1,
                started_at=datetime(2026, 9, 30),
                finished_at=datetime(2026, 9, 30),
            )
        )
        db.commit()
        monkeypatch.setattr(job_module, 'enabled', lambda: True)
        monkeypatch.setattr(job_module.time, 'sleep', lambda _: None)
        monkeypatch.setattr(
            job_module, 'fetch_manager_tenures', lambda *a: (_ for _ in ()).throw(RuntimeError('上游挂了'))
        )

        result = job.run()
        assert result['stats']['success'] == 0
        # 新一轮没候选：running 行被清掉，读侧仍看到上一季已发布快照
        assert db.query(BlackhorseCandidateRun).one().as_of == date(2026, 9, 30)
        resolved = service.resolve_blackhorse_candidates(db)
        assert resolved['as_of'] == '2026-09-30'
        assert [c['manager_name'] for c in resolved['candidates']] == ['上季已发布']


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
        assert candidate['passed_tenure_ratio'] == 0.5  # 四段可比任期中 0.09/0.186 两段达标

    def test_no_current_representative_means_no_candidate(self):
        manager = {'mgr_id': 3, 'manager_name': '已卸任', 'company_name': '某基金', 'sum_scale': 8.0}
        rows = [_row('000001', 0.2), _row('000002', 0.15), _row('000003', 0.1, current=False)]
        assert build_candidate(manager, rows) is not None
        rows[0]['is_current'] = False
        rows[1]['is_current'] = False
        assert build_candidate(manager, rows) is None


class TestScoreBadge:
    """黑马候选池是季度刷新 → 接入已持久化的华泰经理评分（只读快照，零外部请求）。"""

    def _seed_candidate(self, db, mgr):
        db.add(
            BlackhorseCandidate(
                mgr_id=mgr.id,
                manager_name=mgr.name,
                median_annualized_return=0.11,
                as_of=date(2026, 12, 17),
                fetched_at=datetime(2026, 12, 17),
            )
        )

    def test_attaches_cached_htbr_overall_percentile(self, db, monkeypatch):
        from app.domains.funds.models import ManagerScore

        monkeypatch.setattr(service, 'today_shanghai', lambda: date(2026, 12, 17))
        mgr = _seed_manager(db, '于洋', scale=12.0)
        self._seed_candidate(db, mgr)
        db.add(
            ManagerScore(
                mgr_code=mgr.mgr_code,
                provider='htbr',
                as_of='2026-12-18',
                fetched_at=datetime(2026, 12, 18),
                payload_json={
                    'dimensions': [
                        {'key': 'overall', 'label': '综合评分', 'percent': 88.5, 'rank': 10, 'peer_count': 100}
                    ]
                },
            )
        )
        db.commit()

        result = service.resolve_blackhorse_candidates(db)
        assert result['candidates'][0]['score'] == {
            'provider': 'htbr',
            'overall_percent': 88.5,
            'as_of': '2026-12-18',
        }

    def test_missing_score_is_none_not_zero(self, db, monkeypatch):
        monkeypatch.setattr(service, 'today_shanghai', lambda: date(2026, 12, 17))
        mgr = _seed_manager(db, '无评分', scale=12.0)
        self._seed_candidate(db, mgr)
        db.commit()

        result = service.resolve_blackhorse_candidates(db)
        assert result['candidates'][0]['score'] is None
