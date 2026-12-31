# -*- coding: utf-8 -*-
"""报告证据按需异步回填（#4214）：快路径、去重、关停与唯一写入口回归网。

判据重点：
1. 已有任职段 / 已有正文行时**零外部请求**（快路径）；
2. 缺数只丢后台任务，不在主请求写库；同一标的复用 `async_backfill` 的 in-flight 去重；
3. 抓取失败进负缓存、静默降级，不让详情页 500；
4. 后台写库只走 `save_manager_history` / `save_csrc_periodic_report_metrics` 唯一入口，
   且定期报告正文通道仅内存抽取、零 PDF 落盘。
"""

from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace

import pytest

from app.core.time_utils import now_shanghai
from app.services.common import async_backfill
from app.services.manager import manager_evidence_on_demand as mod


class _Query:
    def __init__(self, value):
        self._value = value

    def filter(self, *a, **k):
        return self

    def join(self, *a, **k):
        return self

    def order_by(self, *a, **k):
        return self

    def first(self):
        return self._value

    def scalar(self):
        return self._value


class _FakeDB:
    def __init__(
        self,
        *,
        mgr=None,
        stint=1,
        fund_code=None,
        body_count=1,
        audit_at=None,
        latest_history_at=None,
        stale_pending=False,
    ):
        self._mgr = mgr
        self._stint = stint
        self._fund_code = fund_code
        self._body_count = body_count
        self._audit_at = audit_at
        self._latest_history_at = latest_history_at
        self._stale_pending = stale_pending
        self.commits = 0

    def query(self, model):
        cls = getattr(model, 'class_', None) or (model[0] if isinstance(model, tuple) else model)
        name = getattr(cls, '__name__', '')
        expr = str(model).lower()
        fn_name = getattr(model, 'name', '')
        if 'manager_identity_audits' in expr:
            return _Query(self._audit_at)
        if fn_name == 'max' and ('manager_fund_history' in expr or 'manager_stints' in expr):
            return _Query(self._latest_history_at)
        if name == 'ManagerStint':
            return _Query(self._stint)
        if name == 'Manager':
            return _Query(self._mgr)
        if name == 'Fund':
            return _Query((self._fund_code,) if self._fund_code else None)
        if name == 'ManagerIdentityCandidate':
            return _Query((1,) if self._stale_pending else None)
        return _Query(self._body_count)

    def commit(self):
        self.commits += 1

    def rollback(self):
        pass

    def close(self):
        pass


@pytest.fixture(autouse=True)
def _isolated(monkeypatch):
    mem = {}

    class _Cache:
        def get(self, key):
            return mem.get(key)

        def set(self, key, value, ttl=None):
            mem[key] = value

    monkeypatch.setattr(mod, '_cache', lambda: _Cache())
    yield
    mem.clear()


@pytest.fixture
def dispatched(monkeypatch):
    calls = []
    monkeypatch.setattr(
        async_backfill,
        '_dispatch_backfill',
        lambda key, target, code: calls.append((key, target, code)) or True,
    )
    return calls


class TestEnsureManagerHistory:
    def test_fast_path_existing_stint(self, dispatched):
        mgr = SimpleNamespace(id=7, mgr_code='abc', person_id=None)
        assert mod.ensure_manager_history(_FakeDB(mgr=mgr, stint=1), 'abc') is False
        assert dispatched == []

    def test_triggers_when_stint_missing(self, dispatched):
        mgr = SimpleNamespace(id=7, mgr_code='abc', person_id=None)
        db = _FakeDB(mgr=mgr, stint=None, fund_code='000171')
        assert mod.ensure_manager_history(db, 'abc') is True
        assert dispatched == [(('manager_history', '000171'), mod.backfill_manager_history, '000171')]
        assert db.commits == 0  # 主请求零写

    def test_unknown_manager_silent(self, dispatched):
        assert mod.ensure_manager_history(_FakeDB(mgr=None, stint=None), 'nope') is False
        assert dispatched == []

    def test_kill_switch(self, dispatched, monkeypatch):
        monkeypatch.setenv('MANAGER_EVIDENCE_ONDEMAND_ENABLED', '0')
        mgr = SimpleNamespace(id=7, mgr_code='abc', person_id=None)
        assert mod.ensure_manager_history(_FakeDB(mgr=mgr, stint=None, fund_code='000171'), 'abc') is False
        assert dispatched == []


class TestEnsurePeriodicReport:
    def test_fast_path_existing_body(self, dispatched):
        assert mod.ensure_periodic_report(_FakeDB(body_count=2), '001513') is False
        assert dispatched == []

    def test_triggers_when_body_missing(self, dispatched):
        db = _FakeDB(body_count=0)
        assert mod.ensure_periodic_report(db, '001513') is True
        assert dispatched == [(('periodic_report', '001513'), mod.backfill_periodic_report, '001513')]
        assert db.commits == 0

    def test_negative_cache_blocks_repeat(self, dispatched):
        mod._remember_miss('periodic_report', '001513')
        assert mod.ensure_periodic_report(_FakeDB(body_count=0), '001513') is False
        assert dispatched == []


class TestBackfillWorkers:
    def test_manager_history_failure_goes_negative_and_silent(self, monkeypatch):
        from app.services.adapters import manager_history

        def _boom(self, code):
            raise RuntimeError('upstream down')

        monkeypatch.setattr(manager_history.ManagerHistoryAdapter, 'fetch_history', _boom)
        assert mod.backfill_manager_history('000171') is False
        assert mod._is_negative('manager_history', '000171') is True

    def test_manager_history_uses_unique_writer(self, monkeypatch):
        from app.services.adapters import manager_history
        from app.services.manager import manager_identity
        from app.services.sync.jobs import manager_history_writer

        page = {'fund_code': '000171', 'company_name': '易方达基金', 'table_b': [{'manager_name': '张坤'}]}
        monkeypatch.setattr(manager_history.ManagerHistoryAdapter, 'fetch_history', lambda self, code: page)
        calls = []
        monkeypatch.setattr(
            manager_history_writer, 'save_manager_history', lambda db, pages: calls.append(('history', pages)) or {}
        )
        monkeypatch.setattr(
            manager_identity, 'bootstrap', lambda db, *, actor: calls.append(('bootstrap', actor)) or {}
        )
        fake_db = _FakeDB()
        monkeypatch.setattr(mod.database, 'get_session', lambda: fake_db)

        assert mod.backfill_manager_history('000171') is True
        assert [c[0] for c in calls] == ['history', 'bootstrap']
        assert fake_db.commits == 1

    def test_periodic_report_memory_only_unique_writer(self, monkeypatch):
        from app.services.adapters import csrc_eid_periodic_report as csrc
        from app.services.fund import fund_periodic_report_store as store

        rows = [{'report_date': '2026-06-30', 'art_code': 'CSRC1'}]
        monkeypatch.setattr(csrc, 'fetch_fund_reports', lambda session, code, *, max_reports: (rows, []))
        calls = []
        monkeypatch.setattr(
            store,
            'save_csrc_periodic_report_metrics',
            lambda db, code, rows, *, commit: calls.append((code, len(rows), commit)) or (1, 0),
        )
        fake_db = _FakeDB()
        monkeypatch.setattr(mod.database, 'get_session', lambda: fake_db)

        assert mod.backfill_periodic_report('001513') is True
        assert calls == [('001513', 1, True)]


class TestIdentityMaintenance:
    def test_directory_throttled_within_ttl(self, dispatched):
        recent = (now_shanghai() - timedelta(hours=2)).replace(tzinfo=None)
        assert mod.ensure_manager_directory(_FakeDB(audit_at=recent)) is False
        assert dispatched == []

    def test_directory_triggers_when_expired(self, dispatched):
        old = (now_shanghai() - timedelta(hours=25)).replace(tzinfo=None)
        assert mod.ensure_manager_directory(_FakeDB(audit_at=old)) is True
        assert dispatched == [(('manager_directory', 'ALL'), mod.backfill_manager_directory, 'ALL')]

    def test_directory_triggers_on_first_run(self, dispatched):
        assert mod.ensure_manager_directory(_FakeDB(audit_at=None)) is True
        assert len(dispatched) == 1

    def test_directory_negative_cache_blocks(self, dispatched):
        mod._remember_miss('manager_directory', 'ALL')
        assert mod.ensure_manager_directory(_FakeDB(audit_at=None)) is False
        assert dispatched == []

    def test_directory_worker_unique_writers_and_audit(self, monkeypatch):
        from app.services.adapters import manager_directory
        from app.services.manager import manager_em_id as em_ids
        from app.services.manager import manager_identity as identity

        recs = [{'em_manager_id': '30000001', 'name': '张坤', 'company_name': '易方达基金'}]
        monkeypatch.setattr(manager_directory, 'fetch_manager_directory', lambda: recs)
        calls = []
        monkeypatch.setattr(
            em_ids,
            'backfill_em_manager_ids',
            lambda db, *, records, dry_run: (
                calls.append(('em_id', len(records), dry_run))
                or {'record_total': 1, 'updated': 1, 'unmatched_local_count': 0, 'ambiguous_api_count': 0}
            ),
        )
        monkeypatch.setattr(
            identity,
            'bootstrap',
            lambda db, *, actor, dry_run: (
                calls.append(('bootstrap', actor, dry_run)) or {'em_groups_bound': 0, 'ambiguous_groups': 1}
            ),
        )
        monkeypatch.setattr(
            identity,
            '_add_audit',
            lambda db, action, **kw: calls.append(('audit', action, kw['actor'])),
        )
        fake_db = _FakeDB()
        monkeypatch.setattr(mod.database, 'get_session', lambda: fake_db)

        # 与 async_backfill._run_backfill 的真实契约一致：worker 必收一个 code 位置参数
        assert mod.backfill_manager_directory('ALL') is True
        assert calls == [
            ('em_id', 1, False),
            ('bootstrap', 'on_demand', False),
            ('audit', 'directory_refresh', 'on_demand'),
        ]
        assert fake_db.commits == 1

    def test_directory_worker_failure_goes_negative(self, monkeypatch):
        from app.services.adapters import manager_directory

        monkeypatch.setattr(
            manager_directory, 'fetch_manager_directory', lambda: (_ for _ in ()).throw(RuntimeError('WAF'))
        )
        assert mod.backfill_manager_directory() is False
        assert mod._is_negative('manager_directory', 'ALL') is True

    def test_evidence_fast_path_when_not_stale(self, dispatched):
        assert mod.ensure_identity_evidence(_FakeDB(stale_pending=False)) is False
        assert dispatched == []

    def test_evidence_triggers_when_pending_older_than_history(self, dispatched):
        db = _FakeDB(stale_pending=True, latest_history_at=now_shanghai().replace(tzinfo=None))
        assert mod.ensure_identity_evidence(db) is True
        assert dispatched == [(('identity_evidence', 'ALL'), mod.backfill_identity_evidence, 'ALL')]
        assert db.commits == 0

    def test_evidence_worker_uses_bootstrap_writer(self, monkeypatch):
        from app.services.manager import manager_identity as identity

        calls = []
        monkeypatch.setattr(
            identity,
            'bootstrap',
            lambda db, *, actor, dry_run: calls.append((actor, dry_run)) or {},
        )
        fake_db = _FakeDB()
        monkeypatch.setattr(mod.database, 'get_session', lambda: fake_db)

        assert mod.backfill_identity_evidence('ALL') is True
        assert calls == [('on_demand', False)]
        assert fake_db.commits == 1

    def test_maintenance_dispatches_both_and_kill_switch(self, dispatched, monkeypatch):
        old = (now_shanghai() - timedelta(hours=25)).replace(tzinfo=None)
        db = _FakeDB(audit_at=old, stale_pending=True, latest_history_at=old)
        assert mod.ensure_identity_maintenance(db) is True
        assert [key for key, _, _ in dispatched] == [('manager_directory', 'ALL'), ('identity_evidence', 'ALL')]
        dispatched.clear()
        monkeypatch.setenv('MANAGER_EVIDENCE_ONDEMAND_ENABLED', '0')
        assert mod.ensure_identity_maintenance(db) is False
        assert dispatched == []
