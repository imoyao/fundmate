# -*- coding: utf-8 -*-
"""``manager_history`` job 测试（#4197）。

钉住四条：
1. 接线：job 已注册进 orchestrator、在 ``SYMBOL_BACKFILL_JOBS``（禁裸 ``--full-sync``）、
   在 daily_scheduler 的 ``_NOT_SCHEDULED`` 收走；
2. targets 显式时只抓这些（去重、过滤非数字）；未给 targets 时走热基金池，
   热池取不到则**返回空、不放大全库**；
3. 单只抓取失败不拖垮整批（记 ``errors`` 继续），无表 B 的行记 ``skipped_targets``；
4. ``_save_data`` 落库并重建公司任职段。
"""

from __future__ import annotations

import ast
from contextlib import closing
from datetime import date
from pathlib import Path

from app.core import db_factory
from app.domains.funds.models import FundCompany, Manager, ManagerFundHistory, ManagerStint
from app.services.sync.jobs import manager_history_job as job_module
from app.services.sync.jobs.manager_history_job import ManagerHistorySyncJob

BACKEND_DIR = Path(__file__).resolve().parents[3]
ORCHESTRATOR_PY = BACKEND_DIR / 'app' / 'services' / 'sync' / 'orchestrator.py'
SCHEDULER_PY = BACKEND_DIR / 'app' / 'services' / 'scheduler' / 'specs.py'


class _StubHistoryAdapter:
    def __init__(self, mapping=None, errors=()):
        self.mapping = mapping or {}
        self.errors = set(errors)
        self.asked: list = []

    def get_name(self) -> str:
        return 'stub_history'

    def get_version(self) -> str:
        return '0'

    def fetch_history(self, fund_code):
        self.asked.append(fund_code)
        if fund_code in self.errors:
            raise RuntimeError(f'boom {fund_code}')
        return self.mapping.get(fund_code, {'fund_code': fund_code, 'table_b': []})


def _registered_job_names() -> set:
    tree = ast.parse(ORCHESTRATOR_PY.read_text(encoding='utf-8'), filename=str(ORCHESTRATOR_PY))
    names = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign):
            continue
        tgt = node.targets[0]
        if isinstance(tgt, ast.Subscript) and isinstance(tgt.value, ast.Attribute) and tgt.value.attr == 'jobs':
            if isinstance(tgt.slice, ast.Constant) and isinstance(tgt.slice.value, str):
                names.add(tgt.slice.value)
    return names


def _string_constants(node) -> set:
    return {n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str)}


def test_job_registered_and_declared_symbol_backfill():
    assert 'manager_history' in _registered_job_names(), 'job 未注册进 orchestrator'
    tree = ast.parse(ORCHESTRATOR_PY.read_text(encoding='utf-8'), filename=str(ORCHESTRATOR_PY))
    backfill_values: set = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            target = node.target if isinstance(node, ast.AnnAssign) else node.targets[0]
            if isinstance(target, ast.Name) and target.id == 'SYMBOL_BACKFILL_JOBS':
                backfill_values |= _string_constants(node.value)
    assert 'manager_history' in backfill_values, '逐只 HTTP 的 job 必须在 SYMBOL_BACKFILL_JOBS 里拒裸 --full-sync'


def test_job_is_listed_in_not_scheduled():
    tree = ast.parse(SCHEDULER_PY.read_text(encoding='utf-8'), filename=str(SCHEDULER_PY))
    unscheduled: set = set()
    for node in ast.walk(tree):
        target = node.target if isinstance(node, ast.AnnAssign) else None
        if isinstance(target, ast.Name) and target.id == '_NOT_SCHEDULED' and isinstance(node.value, ast.Dict):
            unscheduled |= {
                k.value for k in node.value.keys if isinstance(k, ast.Constant) and isinstance(k.value, str)
            }
    assert 'manager_history' in unscheduled, '未在 _NOT_SCHEDULED 登记 → 调度覆盖守门会红'


def test_resolve_codes_explicit_filtered_and_deduped(monkeypatch):
    called = []
    monkeypatch.setattr(job_module, '_hot_fund_codes', lambda: called.append(1) or ['999999'])
    job = ManagerHistorySyncJob(_StubHistoryAdapter(), None)
    got = job._resolve_codes([' 005827 ', '000085', '000085', 'abc', '110011'])
    assert got == ['005827', '000085', '110011']
    assert called == [], '显式 targets 不得再去读热基金池'


def test_resolve_codes_falls_back_to_hot_pool_and_empty_is_not_all(monkeypatch):
    monkeypatch.setattr(job_module, '_hot_fund_codes', lambda: ['000085', '005827'])
    job = ManagerHistorySyncJob(_StubHistoryAdapter(), None)
    assert job._resolve_codes([]) == ['000085', '005827']
    # 热池不可用（空）时返回空 → 不抓任何一只，绝不放大到全库
    monkeypatch.setattr(job_module, '_hot_fund_codes', lambda: [])
    assert job._resolve_codes([]) == []
    adapter = _StubHistoryAdapter()
    job2 = ManagerHistorySyncJob(adapter, None)
    assert job2._fetch_data(False, []) == []
    assert adapter.asked == []


def test_fetch_data_isolates_errors_and_skips_empty():
    mapping = {'000001': {'fund_code': '000001', 'table_b': [{'manager_name': '张三'}]}}
    adapter = _StubHistoryAdapter(mapping, errors={'000002'})
    job = ManagerHistorySyncJob(adapter, None)
    out = job._fetch_data(False, ['000001', '000002', '000003'])
    assert [p['fund_code'] for p in out] == ['000001']
    assert adapter.asked == ['000001', '000002', '000003']
    assert job.stats['errors'] == [{'target': '000002', 'stage': 'manager_history_fetch', 'reason': 'boom 000002'}]
    assert job.stats['skipped_targets'] == ['000003']


def test_validate_data_requires_table_b():
    job = ManagerHistorySyncJob(_StubHistoryAdapter(), None)
    raw = [
        {'fund_code': '000001', 'table_b': [{'manager_name': '张三'}]},
        {'fund_code': '000002', 'table_b': []},
        {'fund_code': '', 'table_b': [{'manager_name': '张三'}]},
        {'fund_code': '000003'},
    ]
    assert [p['fund_code'] for p in job._validate_data(raw)] == ['000001']


def test_save_data_writes_history_and_stints(app):
    with closing(db_factory.market_session_factory()()) as db:
        company = FundCompany(code='10000001', name='易方达基金')
        db.add(company)
        db.flush()
        db.add(Manager(mgr_code='MGR_001', name='张坤', company_id=company.id))
        db.commit()
        company_id = company.id

    page = {
        'fund_code': '005827',
        'company_name': '易方达基金',
        'table_b': [
            {
                'manager_name': '张坤',
                'fund_code': '005827',
                'fund_name': '易方达蓝筹精选混合',
                'fund_type': '混合型-偏股',
                'start_date': date(2018, 9, 5),
                'end_date': None,
                'is_current': True,
                'days_text': '2890天',
                'return_text': '112.5%',
                'peer_avg_text': '35.1%',
                'peer_rank_text': '21|1520',
            }
        ],
    }
    with closing(db_factory.market_session_factory()()) as db:
        job = ManagerHistorySyncJob(_StubHistoryAdapter(), db)
        job._save_data([page])
        assert job.stats['history']['inserted'] == 1

    with closing(db_factory.market_session_factory()()) as db:
        assert db.query(ManagerFundHistory).count() == 1
        stint = db.query(ManagerStint).one()
        assert stint.company_id == company_id
        assert stint.start_date == date(2018, 9, 5)
        assert stint.is_current is True
