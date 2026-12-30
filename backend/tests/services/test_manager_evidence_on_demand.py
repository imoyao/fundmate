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

from types import SimpleNamespace

import pytest

from app.services import async_backfill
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
    def __init__(self, *, mgr=None, stint=1, fund_code=None, body_count=1):
        self._mgr = mgr
        self._stint = stint
        self._fund_code = fund_code
        self._body_count = body_count
        self.commits = 0

    def query(self, model):
        cls = getattr(model, 'class_', None) or (model[0] if isinstance(model, tuple) else model)
        name = getattr(cls, '__name__', '')
        if name == 'Manager':
            return _Query(self._mgr)
        if name == 'ManagerStint':
            return _Query(self._stint)
        if name == 'Fund':
            return _Query((self._fund_code,) if self._fund_code else None)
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
        from app.services import fund_periodic_report_store as store
        from app.services.adapters import csrc_eid_periodic_report as csrc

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
