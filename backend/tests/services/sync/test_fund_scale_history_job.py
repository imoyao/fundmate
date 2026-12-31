# -*- coding: utf-8 -*-
"""`fund_scale_history` job 测试（源 CNB #1941：季频规模史覆盖面扩大）。

## 为什么这份测试的重点是「接线」而不是「算法」

与 `test_manager_tenure_job.py` 同族：这条链路此前的故障**不是算错了，而是从没被
调用过**——`fund_scale_history` 只能靠人工跑脚本回填，于是 RF2 恒显示「规模数据
不足 5 期」。所以第一组断言是「注册了 / 被调度覆盖表收走了 / 排进了执行计划」，
行为类用例才钉四条语义：

1. **`__full__` 与空 targets 都表示「无受限目标池」→ 跳过，绝不放大到全库**
   （一单位 = 一次 HTTP，全库 3 万只 = 3 万次请求 = 限流事故）；
2. **超上限截断且截断可见**（`MAX_TARGETS=500`，`stats['truncated']`）；
3. **写入幂等**（同报告期反复抓不产生重复行）；
4. **`SYMBOL_BACKFILL_JOBS` 里有它**（裸 `--full-sync` 必须被拒）。
"""

from __future__ import annotations

import ast
from contextlib import closing
from pathlib import Path

from app.core import db_factory
from app.domains.funds.models import FundScaleHistory
from app.services.sync.jobs.fund_scale_history_job import FundScaleHistoryJob

BACKEND_DIR = Path(__file__).resolve().parents[3]
ORCHESTRATOR_PY = BACKEND_DIR / 'app' / 'services' / 'sync' / 'orchestrator.py'
SCHEDULER_PY = BACKEND_DIR / 'app' / 'services' / 'scheduler' / 'specs.py'

CODE = '990001'


class _StubScaleAdapter:
    """替身数据源：按 fund_code 返回预置规模史，并记录**被问过哪些基金**。

    记录 ``asked`` 是为了钉住安全边界 —— 「targets 为空时一次上游请求都不发」
    只能靠「适配器有没有被调用」来证，不能靠「结果为空」（结果为空也可能是发了没抓到）。
    """

    def __init__(self, mapping):
        self.mapping = mapping
        self.asked: list = []

    def get_name(self) -> str:
        return 'stub_scale'

    def get_version(self) -> str:
        return '0'

    def fetch_scale_history(self, fund_code):
        self.asked.append(fund_code)
        return list(self.mapping.get(fund_code, []))


def _row(report_date, shares=10.0, assets=20.0):
    return {
        'report_date': report_date,
        'subscribe_shares': 1.0,
        'redeem_shares': 0.5,
        'total_shares': shares,
        'net_assets': assets,
        'nav_change_rate': None,
    }


def _rows(*dates):
    return [_row(d) for d in dates]


def _registered_job_names() -> set:
    """AST 静态抽出 orchestrator 里 `self.jobs['x'] = ...` 的注册名。

    与 `scripts/guard_job_schedule_coverage.py` 同一手法：import orchestrator 会连带
    拉起 akshare / py_mini_racer，故静态解析而不是 import。
    """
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


def _assigned_name(node):
    """取赋值目标名，兼容 `x = ...`（Assign）与 `x: T = ...`（AnnAssign）。"""
    if isinstance(node, ast.AnnAssign):
        return node.target.id if isinstance(node.target, ast.Name) else None
    if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
        return node.targets[0].id
    return None


def _scheduled_and_unscheduled_names() -> tuple:
    """从 daily_scheduler 抽出 `_JOB_TEMPLATES` 与 `_NOT_SCHEDULED` 里的 job 名。"""
    tree = ast.parse(SCHEDULER_PY.read_text(encoding='utf-8'), filename=str(SCHEDULER_PY))
    scheduled: set = set()
    unscheduled: set = set()
    for node in ast.walk(tree):
        name = _assigned_name(node)
        if name is None:
            continue
        value = node.value
        if name == '_JOB_TEMPLATES' and isinstance(value, ast.Tuple):
            for elt in value.elts:
                if isinstance(elt, ast.Tuple) and elt.elts:
                    first = elt.elts[0]
                    if isinstance(first, ast.Constant) and isinstance(first.value, str):
                        scheduled.add(first.value)
        elif name == '_NOT_SCHEDULED' and isinstance(value, ast.Dict):
            for k in value.keys:
                if isinstance(k, ast.Constant) and isinstance(k.value, str):
                    unscheduled.add(k.value)
    return scheduled, unscheduled


# ---------------------------------------------------------------------------
# 1. 接线
# ---------------------------------------------------------------------------


def test_job_is_registered_in_orchestrator():
    """`fund_scale_history` 必须真的注册进 orchestrator —— 否则链路仍然是断的。"""
    assert 'fund_scale_history' in _registered_job_names(), 'job 未注册：接线又断了'


def test_job_is_scheduled_not_unscheduled():
    """已进季度调度，不能同时登记为「不调度」（与覆盖守门同一判据）。"""
    scheduled, unscheduled = _scheduled_and_unscheduled_names()
    assert 'fund_scale_history' in scheduled
    assert 'fund_scale_history' not in unscheduled


def test_job_is_in_execution_plan():
    """一次性进程（`pdm run scheduler`）只认 `build_execution_plan` —— 必须也在里面。"""
    source = ORCHESTRATOR_PY.read_text(encoding='utf-8')
    assert "('fund_scale_history', fund_targets)" in source


def test_job_requires_scope_on_full_sync():
    """逐只 HTTP（全库 3 万只 = 3 万次请求）⇒ 必须先登记进 `SYMBOL_BACKFILL_JOBS`。"""
    from app.services.sync.orchestrator import SYMBOL_BACKFILL_JOBS

    assert 'fund_scale_history' in SYMBOL_BACKFILL_JOBS


# ---------------------------------------------------------------------------
# 2. 限量纪律：空池 / `__full__` 一次上游请求都不发
# ---------------------------------------------------------------------------


def test_empty_targets_makes_no_request(db):
    """空 targets = 「无受限目标池」→ 跳过，**绝不放大到全库**。"""
    adapter = _StubScaleAdapter({CODE: _rows('2025-12-31')})
    job = FundScaleHistoryJob(adapter, db)
    assert job._fetch_data(False, []) == []
    assert adapter.asked == [], '目标池为空时不该向任何一只基金发请求'


def test_full_placeholder_is_not_a_target_pool(db):
    """`__full__` 不是有效的目标池（同 fund_position 的口径）。"""
    adapter = _StubScaleAdapter({CODE: _rows('2025-12-31')})
    job = FundScaleHistoryJob(adapter, db)
    assert job._fetch_data(True, ['__full__']) == []
    assert adapter.asked == []


def test_non_six_digit_symbols_are_dropped(db):
    """场内符号（`SZ159857`）/ 股票前缀不进规模史池 —— 表只对场外裸 6 位码有意义。"""
    adapter = _StubScaleAdapter({CODE: _rows('2025-12-31')})
    job = FundScaleHistoryJob(adapter, db)
    job._fetch_data(False, ['SZ159857', 'SH600519', CODE, CODE])
    assert adapter.asked == [CODE], '只有裸 6 位码、且去重'


def test_truncation_is_visible(db, monkeypatch):
    """超上限必须**截断且截断可见**（`stats['truncated']`）——悄悄少抓等于悄悄漏。"""
    monkeypatch.setattr('app.services.sync.jobs.fund_scale_history_job.MAX_TARGETS', 2)
    adapter = _StubScaleAdapter({})
    job = FundScaleHistoryJob(adapter, db)
    pool = ['000001', '000002', '000003', '000004']
    assert job.resolve_pool(pool) == ['000001', '000002']
    assert job.stats['truncated'] == 2


def test_fetch_failure_on_one_target_does_not_kill_batch(db):
    """单只抓取抛错不拖垮整批：记进 errors，其余照常返回。"""

    class _Boom(_StubScaleAdapter):
        def fetch_scale_history(self, fund_code):
            self.asked.append(fund_code)
            if fund_code == '000002':
                raise RuntimeError('boom')
            return list(self.mapping.get(fund_code, []))

    adapter = _Boom({'000001': _rows('2025-12-31'), '000002': _rows('2025-12-31')})
    job = FundScaleHistoryJob(adapter, db)
    out = job._fetch_data(False, ['000001', '000002'])
    assert [item['fund_code'] for item in out] == ['000001']
    assert any(e['target'] == '000002' for e in job.stats['errors'])


def test_empty_upstream_is_recorded_as_skipped_target(db):
    """上游明确无规模史（新基金 / 未披露）是**合法空**，记 skipped_targets 供审计。"""
    adapter = _StubScaleAdapter({})
    job = FundScaleHistoryJob(adapter, db)
    assert job._fetch_data(False, [CODE]) == []
    assert job.stats['skipped_targets'] == [CODE]


# ---------------------------------------------------------------------------
# 3. 写入：幂等 + 走唯一写入口
# ---------------------------------------------------------------------------


def test_save_is_idempotent_and_goes_through_store(app, db):
    """跑两遍只落一份行（幂等键 = (fund_code, report_date)）。"""
    adapter = _StubScaleAdapter({CODE: _rows('2025-09-30', '2025-12-31')})
    job = FundScaleHistoryJob(adapter, db)
    with closing(db_factory.market_session_factory()()) as mdb:
        job.db = mdb
        data = job._deduplicate(job._validate_data(job._fetch_data(False, [CODE])))
        job._save_data(data)
        job._save_data(data)
        rows = mdb.query(FundScaleHistory).filter(FundScaleHistory.fund_code == CODE).all()
    assert len(rows) == 2
    assert job.stats['scale_history'] == {'inserted': 0, 'updated': 2}


def test_deduplicate_keeps_db_rows(db):
    """去重只按 fund_code，**不按库内已有值过滤** —— 本 job 写的恰恰是「库里已有行」。"""
    adapter = _StubScaleAdapter({CODE: _rows('2025-12-31')})
    job = FundScaleHistoryJob(adapter, db)
    data = [{'fund_code': CODE, 'rows': _rows('2025-12-31')}] * 3
    assert len(job._deduplicate(data)) == 1
