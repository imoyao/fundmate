# -*- coding: utf-8 -*-
"""异步同步任务回归网（2026-11-29 事故：同步 500 + 前端谎报失败）。

判据分三层：

1. **状态机**：POST 建行恒为 running；worker 成功/失败都要落终态，线程异常不许静默
   死亡（否则前端轮询到超时，用户看到「同步中」永远转圈）。
2. **幂等/去重**：同一账户连点两次只跑一个任务——这正是当初撞唯一键 500 的入口。
3. **孤儿自愈**：进程重启留下的 running 行，读一次就按超时收尾，不再让人空等。

外加一条**并发绑定**的真回归：``bind()`` 曾是「先查后插」，两个请求同时读到空就
后到的那个抛 IntegrityError → 500 → 前端只显示兜底文案。现在落点是单条
``ON CONFLICT DO UPDATE``，两线程并发绑同一账户必须都成功且只剩一行。
"""

import json
import threading
import time
from datetime import timedelta
from types import SimpleNamespace

import pytest
from cryptography.fernet import Fernet

from app.core.database import user_session
from app.core.time_utils import now_shanghai
from app.models.mcp_account_link import McpAccountLink
from app.models.mcp_sync_audit import McpSyncAudit
from app.models.mcp_sync_task import STATUS_ERROR, STATUS_RUNNING, STATUS_SUCCESS, McpSyncTask
from app.services.mcp import sync_task
from app.services.mcp.account_link import bind
from app.services.mcp.user_credentials import save_static_token

_LEDGER_ID = 11
_ACCOUNT = {'group': 'fund_key', 'id': '80381665'}


@pytest.fixture(autouse=True)
def credential_key(monkeypatch):
    monkeypatch.setenv('MCP_CREDENTIAL_KEY', Fernet.generate_key().decode('ascii'))
    monkeypatch.setenv('MCP_CREDENTIAL_KEY_VERSION', '1')


@pytest.fixture
def tzzb_key(db):
    save_static_token(1, 'tzzb', 'user-key-1')


@pytest.fixture
def sync_ledger(db):
    """落点账本：调用点统一用 id=11（与 test_mcp_sync_flow 同口径）。"""
    from app.domains.ledgers.models import Ledger

    db.add(Ledger(id=_LEDGER_ID, name='同步落点账本', ledger_type='stock', family_id=1))
    db.commit()


@pytest.fixture
def upstream(monkeypatch):
    """协议桩：按工具名返回配置载荷；``box['error']=True`` 时返回 isError。"""
    box = {'payload': {'totalAsset': '1000', 'totalMarketValue': '900', 'holdings': []}, 'error': False}

    def factory(provider, token, route=None):
        def post(payload, sid):
            method = payload.get('method')
            if method == 'initialize':
                return SimpleNamespace(status_code=200, headers={}, text='{}', json=lambda: {'result': {}})
            if method == 'notifications/initialized':
                return SimpleNamespace(status_code=200, headers={}, text='', json=lambda: {})
            if method == 'tools/call':
                content = [{'type': 'text', 'text': json.dumps(box['payload'])}]
                body = {'result': {'isError': box['error'], 'content': content}}
                return SimpleNamespace(
                    status_code=200,
                    headers={'content-type': 'application/json'},
                    text=json.dumps(body),
                    json=lambda: body,
                )
            raise AssertionError(f'意外的 MCP 方法：{method}')

        return post

    monkeypatch.setattr('app.services.mcp.sync_flow._post_factory', factory)
    return box


@pytest.fixture
def no_thread(monkeypatch):
    """不起线程：dispatch 只建行，任务停在 running（断言 202 语义用）。"""
    monkeypatch.setattr(sync_task, '_spawn', lambda task_id: None)


@pytest.fixture
def inline_thread(monkeypatch):
    """线程原地执行：让「建任务 → 跑完 → 落终态」在同一个调用里完成。"""
    monkeypatch.setattr(sync_task, '_spawn', lambda task_id: sync_task._run(task_id))


def _task_row(task_id: int) -> McpSyncTask | None:
    with user_session() as session:
        return session.get(McpSyncTask, task_id)


def test_dispatch_creates_running_task(tzzb_key, sync_ledger, no_thread):
    """POST 语义：建行即返回，状态恒为 running、result 为空。"""
    snapshot = sync_task.dispatch('tzzb', 1, [_ACCOUNT], _LEDGER_ID)

    assert snapshot['status'] == STATUS_RUNNING
    assert snapshot['result'] is None
    assert snapshot['error'] is None
    assert snapshot['account'] == _ACCOUNT
    assert snapshot['ledger_id'] == _LEDGER_ID
    row = _task_row(snapshot['task_id'])
    assert row is not None
    assert row.status == STATUS_RUNNING
    assert row.user_id == 1


def test_dispatch_reuses_running_task_for_same_account(tzzb_key, sync_ledger, no_thread):
    """连点两次（超时重试的真实形态）只跑一个任务——当初 500 就是从这儿进来的。"""
    first = sync_task.dispatch('tzzb', 1, [_ACCOUNT], _LEDGER_ID)
    second = sync_task.dispatch('tzzb', 1, [_ACCOUNT], _LEDGER_ID)

    assert first['task_id'] == second['task_id']
    assert first['reused'] is False  # 第一次是真建
    assert second['reused'] is True  # 第二次是复用，不是「又建了一个一样的」
    with user_session() as session:
        assert session.query(McpSyncTask).count() == 1


def test_running_unique_index_exists(db):
    """唯一部分索引是幂等的**底盘**：它没了，并发去重就只剩「先查后插」那层纸。

    这条用例故意看 schema 而不是行为——行为用例（下面那条并发回放）在没有索引时
    也可能侥幸通过（两个请求恰好错开），而索引缺失是确定的、必须能被立刻发现。
    """
    from sqlalchemy import inspect

    with user_session() as session:
        indexes = {item['name']: item for item in inspect(session.get_bind()).get_indexes('mcp_sync_tasks')}

    assert 'uq_mcp_sync_task_running_account' in indexes
    # SQLite 的 inspector 把 unique 返回成 1，PG 返回 True —— 统一按真值判断
    assert bool(indexes['uq_mcp_sync_task_running_account']['unique']) is True


def test_dispatch_reuses_task_inserted_by_concurrent_request(tzzb_key, sync_ledger, no_thread, monkeypatch):
    """并发窗口回放：两个请求都读到「没有在跑的任务」，然后各插一行。

    真实时序：A 与 B 的 SELECT 都发生在任一方 INSERT 提交之前——dispatch 里的
    查询与插入是两个独立事务，中间隔着一次网络往返，双击时这个窗口并不小。

    回放方式：在真正插入之前，用**另一个会话**把同账户的 running 行写进去并提交，
    模拟「B 抢先提交」。旧实现（纯先查后插、且表上没有唯一索引）在这里会留下两行
    任务、两个 worker，用户看到的是一次同步实际跑了两次（上游被调两次、审计双写）。

    现在：插入撞唯一索引 → 就地回滚 → 重查 → 复用 B 的任务。判据是「仍然只有一行，
    且拿回的是 B 的 task_id」，不只是「没抛异常」。
    """
    racing = {}
    original_create = sync_task._create

    def create_after_racing_insert(*args, **kwargs):
        with user_session() as db:
            row = McpSyncTask(
                user_id=1,
                provider='tzzb',
                account_group=_ACCOUNT['group'],
                upstream_account_id=_ACCOUNT['id'],
                ledger_id=_LEDGER_ID,
                status=STATUS_RUNNING,
            )
            db.add(row)
            db.commit()
            racing['id'] = row.id
        return original_create(*args, **kwargs)

    monkeypatch.setattr(sync_task, '_create', create_after_racing_insert)

    snapshot = sync_task.dispatch('tzzb', 1, [_ACCOUNT], _LEDGER_ID)

    assert snapshot['reused'] is True
    assert snapshot['task_id'] == racing['id']
    assert snapshot['status'] == STATUS_RUNNING
    with user_session() as session:
        assert session.query(McpSyncTask).count() == 1


def test_dispatch_reaps_stale_running_task_before_insert(tzzb_key, sync_ledger, no_thread):
    """孤儿任务不能永久占位：过期的 running 行会被唯一索引挡住新同步 ⇒ 建任务前先收掉。

    判据特意选「旧行被写成了 error」，而不只是「新任务建出来了」——只看新行的话，
    把 `_reap_stale` 删掉后旧实现也能过（年龄判断在 `_running_for` 里本就返回 None），
    那样这条用例就测不到它自称要测的东西。
    """
    first = sync_task.dispatch('tzzb', 1, [_ACCOUNT], _LEDGER_ID)
    stale = now_shanghai().replace(tzinfo=None) - timedelta(seconds=sync_task.RUNNING_TTL_SECONDS + 30)
    with user_session() as session:
        session.query(McpSyncTask).filter(McpSyncTask.id == first['task_id']).update({'created_at': stale})
        session.commit()

    second = sync_task.dispatch('tzzb', 1, [_ACCOUNT], _LEDGER_ID)

    assert second['task_id'] != first['task_id']
    assert second['reused'] is False
    reaped = _task_row(first['task_id'])
    assert reaped.status == STATUS_ERROR
    assert reaped.error_message == sync_task.TIMEOUT_MESSAGE


def test_worker_success_writes_result_and_audit(tzzb_key, sync_ledger, upstream, inline_thread):
    """正常路径：终态 success、结果可直接给前端结果页、审计行照写。"""
    snapshot = sync_task.dispatch('tzzb', 1, [_ACCOUNT], _LEDGER_ID)
    assert snapshot['status'] == STATUS_RUNNING  # 响应体不会被 worker 抢先改写

    done = sync_task.get_task(1, 'tzzb', snapshot['task_id'])
    assert done['status'] == STATUS_SUCCESS
    assert done['result']['confidence'] == 'low'  # 空持仓 ⇒ 诚实判 low
    assert done['error'] is None
    assert done['finished_at'] is not None
    with user_session() as session:
        audit = session.query(McpSyncAudit).order_by(McpSyncAudit.id.desc()).first()
    assert audit is not None
    assert audit.ledger_id == _LEDGER_ID


def test_worker_error_writes_message_not_stack(tzzb_key, sync_ledger, upstream, inline_thread):
    """上游报错：终态 error、message 是那句中文化的话（不透传报文），审计记 error。"""
    upstream['error'] = True

    snapshot = sync_task.dispatch('tzzb', 1, [_ACCOUNT], _LEDGER_ID)
    done = sync_task.get_task(1, 'tzzb', snapshot['task_id'])

    assert done['status'] == STATUS_ERROR
    assert done['error']
    assert done['result'] is None
    with user_session() as session:
        audit = session.query(McpSyncAudit).order_by(McpSyncAudit.id.desc()).first()
    assert audit.confidence == 'error'


def test_worker_unexpected_exception_still_finalises(tzzb_key, sync_ledger, monkeypatch, inline_thread):
    """未预期异常也必须落终态：线程静默死亡 = 用户对着「同步中」无限转圈。"""
    monkeypatch.setattr(sync_task, 'run_reconcile', lambda *a, **kw: (_ for _ in ()).throw(RuntimeError('boom')))

    snapshot = sync_task.dispatch('tzzb', 1, [_ACCOUNT], _LEDGER_ID)
    done = sync_task.get_task(1, 'tzzb', snapshot['task_id'])

    assert done['status'] == STATUS_ERROR
    assert done['error'] == sync_task.RUN_ERROR_FALLBACK


def test_duplicate_worker_spawn_executes_once(tzzb_key, sync_ledger, upstream, no_thread, monkeypatch):
    """同一个 task 被 spawn 两次：第二次必须被 CAS 认领挡住，上游只调一次、审计只一行。

    判据落在「run_reconcile 被调了几次」和「审计行数」上，不是「状态对不对」——重复执行
    也会写出同样的 success，只看状态根本看不出跑了两遍。而两遍的代价是真实的：
    上游被多调一次（配额/限流），审计多一行（看起来像同步了两次）。
    """
    calls = []
    real_run_reconcile = sync_task.run_reconcile

    def counting_run_reconcile(*args, **kwargs):
        calls.append(1)
        return real_run_reconcile(*args, **kwargs)

    monkeypatch.setattr(sync_task, 'run_reconcile', counting_run_reconcile)
    snapshot = sync_task.dispatch('tzzb', 1, [_ACCOUNT], _LEDGER_ID)

    sync_task._run(snapshot['task_id'])
    sync_task._run(snapshot['task_id'])  # 模拟重复 spawn / 手动重跑

    assert len(calls) == 1
    assert _task_row(snapshot['task_id']).status == STATUS_SUCCESS
    with user_session() as session:
        assert session.query(McpSyncAudit).count() == 1


def test_late_worker_result_does_not_overwrite_timeout(tzzb_key, sync_ledger, no_thread):
    """自愈判了超时之后，迟到的 worker 不许把状态改回 success。

    真实形态：线程还活着但上游卡了很久，读侧按 TTL 收成 error 通知用户重发；
    若 worker 后来跑完直接覆盖，用户会看到「超时失败」下一秒变成「成功」，
    而后台其实已经按失败提示过了。
    """
    snapshot = sync_task.dispatch('tzzb', 1, [_ACCOUNT], _LEDGER_ID)
    stale = now_shanghai().replace(tzinfo=None) - timedelta(seconds=sync_task.RUNNING_TTL_SECONDS + 30)
    with user_session() as session:
        session.query(McpSyncTask).filter(McpSyncTask.id == snapshot['task_id']).update({'created_at': stale})
        session.commit()
    assert sync_task.get_task(1, 'tzzb', snapshot['task_id'])['status'] == STATUS_ERROR

    moved = sync_task._finish(
        snapshot['task_id'],
        status=STATUS_SUCCESS,
        result={'confidence': 'high', 'wrote': False},
    )

    assert moved is False  # 状态没被迁移
    row = _task_row(snapshot['task_id'])
    assert row.status == STATUS_ERROR
    assert row.error_message == sync_task.TIMEOUT_MESSAGE
    assert row.result_json is None  # 结果也没有偷偷写进去


def test_get_task_hides_other_users_task(tzzb_key, sync_ledger, no_thread):
    """别人的任务一律读不到（视图层转 404，连「存在」都不透露）。"""
    snapshot = sync_task.dispatch('tzzb', 1, [_ACCOUNT], _LEDGER_ID)

    assert sync_task.get_task(2, 'tzzb', snapshot['task_id']) is None
    assert sync_task.get_task(1, 'qieman', snapshot['task_id']) is None


def test_stale_running_task_self_heals(tzzb_key, sync_ledger, no_thread):
    """进程重启留下的 running 孤儿：读一次就按超时收尾，不让前端空等。"""
    snapshot = sync_task.dispatch('tzzb', 1, [_ACCOUNT], _LEDGER_ID)
    stale = now_shanghai().replace(tzinfo=None) - timedelta(seconds=sync_task.RUNNING_TTL_SECONDS + 30)
    with user_session() as session:
        session.query(McpSyncTask).filter(McpSyncTask.id == snapshot['task_id']).update({'created_at': stale})
        session.commit()

    done = sync_task.get_task(1, 'tzzb', snapshot['task_id'])
    assert done['status'] == STATUS_ERROR
    assert done['error'] == sync_task.TIMEOUT_MESSAGE
    assert _task_row(snapshot['task_id']).status == STATUS_ERROR  # 自愈要写回，不只是嘴上说


def test_dispatch_rejects_foreign_ledger_before_creating_task(tzzb_key, db, no_thread):
    """账本越权必须在建任务之前就拒（否则用户要等一轮轮询才知道选错）。"""
    from app.domains.families.models import Family
    from app.domains.ledgers.models import Ledger

    db.add(Family(id=99, name='别家'))
    db.add(Ledger(id=991, name='别家账本', ledger_type='stock', family_id=99))
    db.commit()

    with pytest.raises(ValueError, match='不属于当前家庭'):
        sync_task.dispatch('tzzb', 1, [_ACCOUNT], 991)
    with user_session() as session:
        assert session.query(McpSyncTask).count() == 0


def test_bind_is_idempotent_and_keeps_created_at(tzzb_key, sync_ledger):
    """改绑 = 覆盖落点，但绑定建立时间不能被重置（INSERT OR REPLACE 就会重置）。"""
    bind(1, 'tzzb', _ACCOUNT['group'], _ACCOUNT['id'], _LEDGER_ID)
    with user_session() as session:
        before = session.query(McpAccountLink).one()
        created_at, link_id = before.created_at, before.id

    bind(1, 'tzzb', _ACCOUNT['group'], _ACCOUNT['id'], _LEDGER_ID)
    with user_session() as session:
        rows = session.query(McpAccountLink).all()
        assert len(rows) == 1
        assert rows[0].id == link_id
        assert rows[0].ledger_id == _LEDGER_ID
        assert rows[0].created_at == created_at


def test_concurrent_bind_survives_row_committed_mid_flight(tzzb_key, sync_ledger):
    """事故时序回放：另一会话已写这行但**尚未提交**，bind 读不到它却又去插。

    这就是 2026-11-29 那次 500 的真实形态——旧实现（先 SELECT 再 INSERT）在这里
    必然抛 ``IntegrityError: UNIQUE constraint failed``，而这个异常没人接，最终变成
    500；500 没有 ``message``，前端只能显示兜底文案「同步失败，请稍后重试」。

    为什么不用「四个线程同时 bind」来测：那样每个线程的 SELECT 与 INSERT 只隔几微秒，
    SQLite 的写锁会把它们天然串起来，旧实现也能过（实测：就是过）。必须把
    「读不到 → 插入」这两步拉开，让冲突发生在提交之后。

    现在的写法是单条 ``ON CONFLICT DO UPDATE``：要么更新、要么插入，中间没有窗口。
    """
    from app.domains.ledgers.models import Ledger

    with user_session() as ledger_db:  # 改绑用的第二个落点
        ledger_db.add(Ledger(id=12, name='改绑后的账本', ledger_type='stock', family_id=1))
        ledger_db.commit()

    errors: list = []
    entered = threading.Event()

    def late_bind():
        entered.set()
        try:
            bind(1, 'tzzb', _ACCOUNT['group'], _ACCOUNT['id'], 12)
        except Exception as exc:  # noqa: BLE001 - 收集起来在主线程断言
            errors.append(exc)

    holder = user_session()
    db = holder.__enter__()
    try:
        db.add(
            McpAccountLink(
                user_id=1,
                provider='tzzb',
                account_group=_ACCOUNT['group'],
                upstream_account_id=_ACCOUNT['id'],
                ledger_id=_LEDGER_ID,
                authority='upstream',
            )
        )
        db.flush()  # 写锁已持有，但**未提交**：别的会话读不到这一行

        thread = threading.Thread(target=late_bind)
        thread.start()
        entered.wait(timeout=5)
        time.sleep(1.0)  # 让 bind 完成「读不到 → 尝试插入」并被锁拦住
        db.commit()
    finally:
        holder.__exit__(None, None, None)
    thread.join(timeout=30)

    assert errors == []
    with user_session() as session:
        rows = session.query(McpAccountLink).all()
        assert len(rows) == 1
        assert rows[0].ledger_id == 12  # 后到的绑定生效（改绑语义）
