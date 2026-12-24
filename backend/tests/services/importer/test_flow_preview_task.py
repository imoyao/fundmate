# -*- coding: utf-8 -*-
"""异步流水预览任务回归（2026-12-16 事故：同步 70s vs 前端 60s 超时）。

判据分四层（与 mcp/sync_task 同构）：
1. **202 语义**：POST 建行即返回 running、进度为 0，result 为空。
2. **worker 收口**：success 带 result、error 带脱敏文案；线程异常不许静默死亡。
3. **进度**：load_details 的回调经 connector_flow 一路透传到 worker，节流写回任务行；
   前端能据此显示「已拉 N / M 条」。
4. **幂等/隔离**：同账户连点复用一个任务；别人的任务 404（不泄露存在）。
"""

import pytest

from app.core.database import user_session
from app.domains.ledgers.models import Ledger
from app.models.mcp_flow_preview_task import (
    STATUS_ERROR,
    STATUS_RUNNING,
    STATUS_SUCCESS,
    McpFlowPreviewTask,
)
from app.services.connectors.errors import ConnectorError
from app.services.importer import flow_preview_task
from app.services.importer.flow_errors import FlowPreviewError

_ACCOUNT = {'group': 'fund_key', 'id': '80381665'}
_LEDGER_ID = 11
_KW = dict(
    account=_ACCOUNT,
    ledger_id=_LEDGER_ID,
    mode='history',
)


@pytest.fixture
def ledger(db):
    db.add(Ledger(id=_LEDGER_ID, name='预览落点账本', ledger_type='stock', family_id=1))
    db.commit()
    yield
    db.query(Ledger).filter(Ledger.id == _LEDGER_ID).delete()
    db.commit()


@pytest.fixture
def no_thread(monkeypatch):
    monkeypatch.setattr(flow_preview_task, '_spawn', lambda task_id: None)


@pytest.fixture
def inline_thread(monkeypatch):
    monkeypatch.setattr(flow_preview_task, '_spawn', lambda task_id: flow_preview_task._run(task_id))


def _row(task_id):
    with user_session() as session:
        return session.get(McpFlowPreviewTask, task_id)


def test_dispatch_creates_running_task(ledger, no_thread):
    """POST 语义：建行即返回 running、进度 0、result/error 空。"""
    snap = flow_preview_task.dispatch('ttfund', 1, **_KW)

    assert snap['status'] == STATUS_RUNNING
    assert snap['reused'] is False
    assert snap['result'] is None
    assert snap['error'] is None
    assert snap['progress'] == {'done': 0, 'total': 0}
    assert snap['account']['group'] == 'fund_key'
    row = _row(snap['task_id'])
    assert row is not None and row.status == STATUS_RUNNING and row.user_id == 1


def test_dispatch_reuses_running_task(ledger, no_thread):
    """连点两次只跑一个任务——避免重复打上游烧掉配额。"""
    first = flow_preview_task.dispatch('ttfund', 1, **_KW)
    second = flow_preview_task.dispatch('ttfund', 1, **_KW)

    assert first['task_id'] == second['task_id']
    assert first['reused'] is False and second['reused'] is True
    with user_session() as session:
        assert session.query(McpFlowPreviewTask).count() == 1


def test_running_unique_index_exists(ledger, db):
    """去重底盘：同账户 running 部分唯一索引必须存在（缺了并发去重只剩一层纸）。"""
    from sqlalchemy import inspect

    indexes = {i['name']: i for i in inspect(db.get_bind()).get_indexes('mcp_flow_preview_tasks')}
    assert 'uq_mcp_flow_preview_running_account' in indexes
    assert bool(indexes['uq_mcp_flow_preview_running_account']['unique'])


def test_worker_success_fills_result(ledger, inline_thread, monkeypatch):
    """worker 跑成功 → 落 success + result，前端一次轮询拿到完整预览。"""
    expected = {'rows': [{'symbol': '001414'}], 'counts': {'total': 1}}

    def fake_preview(provider, user_id, **kwargs):
        return expected

    monkeypatch.setattr(flow_preview_task, 'preview_connector_flows', fake_preview)
    snap = flow_preview_task.dispatch('ttfund', 1, **_KW)
    assert snap['status'] == STATUS_RUNNING  # 响应体不会被 worker 抢先改写

    done = flow_preview_task.get_task(1, 'ttfund', snap['task_id'])
    assert done['status'] == STATUS_SUCCESS
    assert done['result'] == expected
    assert done['error'] is None  # 桩没回调进度


def test_worker_progress_callback_written(ledger, inline_thread, monkeypatch):
    """进度链路：connector_flow 把 progress_cb 透传给 load_details，worker 节流写回。"""
    calls = []

    def fake_preview(provider, user_id, *, progress_cb=None, **kwargs):
        assert progress_cb is not None, 'progress_cb 必须透传到 preview_connector_flows'
        # 模拟 12 条详情逐条完成（PROGRESS_WRITE_STEP=5，应写 5/10/12 三次）
        for done in range(1, 13):
            progress_cb(done, 12)
        calls.append('ran')
        return {'rows': []}

    monkeypatch.setattr(flow_preview_task, 'preview_connector_flows', fake_preview)
    monkeypatch.setattr(flow_preview_task, 'PROGRESS_WRITE_STEP', 5)
    snap = flow_preview_task.dispatch('ttfund', 1, **_KW)

    assert calls == ['ran']
    row = _row(snap['task_id'])
    # 最后一次回调 done==total 必写，落库值即终值
    assert row.progress_done == 12 and row.progress_total == 12


def test_worker_connector_error_surfaces(ledger, inline_thread, monkeypatch):
    """上游类失败 → error 用 user_message（脱敏），不静默死亡。"""

    def fake_preview(*a, **k):
        raise ConnectorError('上游不可用', provider='ttfund')

    monkeypatch.setattr(flow_preview_task, 'preview_connector_flows', fake_preview)
    snap = flow_preview_task.dispatch('ttfund', 1, **_KW)
    done = flow_preview_task.get_task(1, 'ttfund', snap['task_id'])

    assert done['status'] == STATUS_ERROR
    assert done['error'] == '上游不可用'
    assert done['result'] is None


def test_worker_unexpected_error_still_finalizes(ledger, inline_thread, monkeypatch):
    """未知异常也必须落 error，否则前端轮询到超时。"""

    def fake_preview(*a, **k):
        raise RuntimeError('boom')

    monkeypatch.setattr(flow_preview_task, 'preview_connector_flows', fake_preview)
    snap = flow_preview_task.dispatch('ttfund', 1, **_KW)
    done = flow_preview_task.get_task(1, 'ttfund', snap['task_id'])

    assert done['status'] == STATUS_ERROR
    assert done['error'] == flow_preview_task.RUN_ERROR_FALLBACK


def test_validate_rejects_foreign_ledger_before_task(ledger, no_thread):
    """账本越权在建任务前就 422，不浪费一个任务槽。"""
    with pytest.raises(FlowPreviewError):
        flow_preview_task.dispatch('ttfund', 1, account=_ACCOUNT, ledger_id=999, mode='history')
    with user_session() as session:
        assert session.query(McpFlowPreviewTask).count() == 0


def test_get_task_ownership(ledger, no_thread):
    """别人的任务一律 None（连存在都不泄露）。"""
    snap = flow_preview_task.dispatch('ttfund', 1, **_KW)

    assert flow_preview_task.get_task(1, 'ttfund', snap['task_id']) is not None
    assert flow_preview_task.get_task(2, 'ttfund', snap['task_id']) is None
    assert flow_preview_task.get_task(1, 'other', snap['task_id']) is None


def test_duplicate_spawn_executes_once(ledger, no_thread, monkeypatch):
    """CAS 认领：同一任务被 spawn 两次也只跑一次（防重复打上游）。"""
    executed = []

    def fake_preview(*a, **k):
        executed.append(1)
        return {'rows': []}

    monkeypatch.setattr(flow_preview_task, 'preview_connector_flows', fake_preview)
    snap = flow_preview_task.dispatch('ttfund', 1, **_KW)
    task_id = snap['task_id']

    flow_preview_task._run(task_id)  # 第一次：CAS 认领并执行
    flow_preview_task._run(task_id)  # 第二次：_claim 失败应跳过
    assert executed == [1]
