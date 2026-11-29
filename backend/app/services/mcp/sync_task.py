# -*- coding: utf-8 -*-
"""异步同步任务：POST 建任务即返回，worker 线程跑 ``run_sync``，前端轮询状态。

WHY（2026-11-29 真机事故）
-------------------------
同步接口原先是**同步等上游**的：取数实测 10~35 秒，而前端全局 axios ``timeout``
只有 10 秒（``frontend/src/utils/http/index.ts``）。于是后端成功、前端报失败，
文案还是兜底的那句「同步失败，请稍后重试」（超时错误没有 ``response.data.message``）。
用户看到失败就重试，两个请求并发走 ``bind()`` 的「先查后插」再撞唯一键 500，
界面依旧只有那句兜底文案——**把「等上游」留在请求线程里，这条链路的失败就永远说不清**。

所以：POST 只做校验 + 落一行 running（毫秒级短事务）就返回 202，取数在 daemon
线程里跑，结果写回任务行；前端 1.2s 轮询状态。

顺带修掉的两件事
----------------
1. **写锁不再跨网络调用**：以前 ``bind()`` 在请求事务里 flush、等 teardown 才 commit，
   SQLite 写锁从请求开始一直被占着；同请求内 ``mcp_call_logs``（market 会话，dev 下同一个
   ``invest.db``）写不进去 ⇒ ``database is locked``，而审计是「永不抛」的，只剩一条
   warning。worker 不在请求上下文里，``bind()`` 自己 commit，锁只覆盖那一次 upsert。
2. **同账户去重**：双击 / 超时重试复用正在跑的任务，不再起第二条。这一条由
   **数据库**保证，不是靠应用层的「先查再插」——见 ``_start_or_reuse`` 的三层。
   worker 侧另有 CAS 认领（``started_at``），同一任务被 spawn 两次也只执行一次。

状态只前进不回退（running → success/error）：``_finish`` 是条件更新，只从 running
迁出，所以「自愈判了超时」之后迟到的 worker 结果不会把状态盖回 success。
进程重启会留下 running 孤儿行，读侧按 ``RUNNING_TTL_SECONDS`` 自愈成 error，
建任务前也会先扫掉——不能让一条死任务永久占住唯一索引，把新的同步挡在门外。
"""

import json
import threading
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from loguru import logger
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from app.core.database import user_session
from app.core.time_utils import now_shanghai
from app.models.mcp_sync_task import STATUS_ERROR, STATUS_RUNNING, STATUS_SUCCESS, McpSyncTask
from app.services.mcp.errors import McpError
from app.services.mcp.sync_flow import run_sync, validate_sync_request

#: running 超过这个时长仍未收尾 ⇒ 视为孤儿（进程重启 / 线程异常死亡）。
#: 上游正常 10~40 秒，5 分钟足够宽松；读侧遇到即自愈成 error，不再让前端空转。
RUNNING_TTL_SECONDS = 300

#: 未预期异常给用户看的话（细节只进日志，不透传）
RUN_ERROR_FALLBACK = '同步过程中出现内部错误，请稍后重试'
#: 孤儿任务的收尾文案
TIMEOUT_MESSAGE = '同步超时未返回（服务可能重启过），请重新发起'

#: 从任务行带出来的字段（在会话内取完值，避免 detach 后访问属性）
_FIELDS = (
    'id',
    'user_id',
    'provider',
    'account_group',
    'upstream_account_id',
    'ledger_id',
    'force',
    'status',
    'result_json',
    'error_message',
    'created_at',
    'started_at',
    'finished_at',
)


# ── 时间口径 ──
def _naive(value: Optional[datetime]) -> Optional[datetime]:
    """统一成 naive 墙钟：SQLite 不保留时区偏移，读回来是 naive，直接相减会 TypeError。"""
    return value.replace(tzinfo=None) if value is not None and value.tzinfo else value


def _age_seconds(created_at: Optional[datetime]) -> float:
    created = _naive(created_at)
    if created is None:
        return 0.0
    return (_naive(now_shanghai()) - created).total_seconds()


# ── 行读写（每次一个短事务，绝不跨上游调用） ──
def _row_dict(task: McpSyncTask) -> Dict[str, Any]:
    return {field: getattr(task, field) for field in _FIELDS}


def _load(task_id: int) -> Optional[Dict[str, Any]]:
    with user_session() as db:
        task = db.get(McpSyncTask, task_id)
        return None if task is None else _row_dict(task)


def _create(
    user_id: int,
    provider: str,
    group: str,
    upstream_account_id: str,
    ledger_id: int,
    force: bool,
) -> int:
    """插一行 running。撞唯一索引说明同一账户已有在跑的任务（并发窗口），由调用方重查。"""
    with user_session() as db:
        task = McpSyncTask(
            user_id=user_id,
            provider=provider,
            account_group=group,
            upstream_account_id=upstream_account_id,
            ledger_id=ledger_id,
            force=bool(force),
            status=STATUS_RUNNING,
        )
        db.add(task)
        try:
            db.commit()
        except IntegrityError:
            # 请求上下文里 user_session 是**共享**会话（teardown 才统一回滚），
            # 不就地回滚的话，调用方紧接着的重查会撞 PendingRollbackError，
            # 把「并发复用」这条正常路径变成 500。
            db.rollback()
            raise
        return int(task.id)


def _finish(
    task_id: int,
    *,
    status: str,
    result: Optional[Dict[str, Any]] = None,
    error: Optional[str] = None,
) -> bool:
    """跑完落终态；**只允许 running → 终态**，返回是否真的迁移了。

    条件更新而非「读出来再改」：自愈把任务收成 error 之后，迟到的 worker 即使跑完
    也不能把状态盖回去——否则用户会看到「超时失败」之后又跳成「成功」，界面与提示
    对不上。结果丢弃不影响事实：审计行是 ``run_sync`` 自己写的，早已落库。
    **显式 commit**：worker 不在请求上下文里，等 teardown 提交等于永不提交。
    """
    values = {
        McpSyncTask.status: status,
        McpSyncTask.result_json: None if result is None else json.dumps(result, ensure_ascii=False),
        McpSyncTask.error_message: (error or '')[:500] or None,
        McpSyncTask.finished_at: _naive(now_shanghai()),
    }
    with user_session() as db:
        moved = (
            db.query(McpSyncTask)
            .filter(McpSyncTask.id == task_id, McpSyncTask.status == STATUS_RUNNING)
            .update(values, synchronize_session=False)
        )
        db.commit()
    if not moved:
        # 常见且无害：另一个读者已经自愈了它，或任务行被删。降级成 debug，
        # 免得轮询并发时刷 warning；真正需要知道「结果被丢弃」的是 worker（见 _finalize）。
        logger.debug(f'MCP 同步任务已不在 running，忽略收尾 task={task_id} status={status}')
    return bool(moved)


def _finalize(
    task_id: int,
    *,
    status: str,
    result: Optional[Dict[str, Any]] = None,
    error: Optional[str] = None,
) -> None:
    """worker 收尾：写不进去说明任务已被判超时收掉，本次结果丢弃（审计行仍是真的）。"""
    if not _finish(task_id, status=status, result=result, error=error):
        logger.warning(f'MCP 同步任务已收尾，本次结果丢弃 task={task_id} status={status}（审计行不受影响）')


# ── 快照（前端轮询的响应体） ──
def _snapshot(task: Dict[str, Any], *, reused: bool = False) -> Dict[str, Any]:
    """任务快照。``reused`` 只在建任务响应里有意义：true = 复用了正在跑的任务，
    前端可据此说明「已有同步在进行中」，而不是让用户以为又发起了一次。"""
    result: Optional[Dict[str, Any]] = None
    if task.get('result_json'):
        try:
            result = json.loads(task['result_json'])
        except ValueError:  # pragma: no cover - 只有写坏了才会到这里
            result = None
    return {
        'task_id': task['id'],
        'status': task['status'],
        'reused': reused,
        'provider': task['provider'],
        'account': {'group': task['account_group'], 'id': task['upstream_account_id']},
        'ledger_id': task['ledger_id'],
        'result': result,
        'error': task['error_message'],
        'created_at': _iso(task.get('created_at')),
        'started_at': _iso(task.get('started_at')),
        'finished_at': _iso(task.get('finished_at')),
    }


def _iso(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat() if value is not None else None


# ── 去重 / 幂等 ──
def _running_for(user_id: int, provider: str, group: str, account_id: str) -> Optional[Dict[str, Any]]:
    """同一账户（用户 + provider + 组 + 上游 id）正在跑的任务；过期孤儿不算。"""
    with user_session() as db:
        task = (
            db.query(McpSyncTask)
            .filter(
                McpSyncTask.user_id == user_id,
                McpSyncTask.provider == provider,
                McpSyncTask.account_group == group,
                McpSyncTask.upstream_account_id == account_id,
                McpSyncTask.status == STATUS_RUNNING,
            )
            .order_by(McpSyncTask.id.desc())
            .first()
        )
        if task is None:
            return None
        row = _row_dict(task)
    if _age_seconds(row['started_at'] or row['created_at']) > RUNNING_TTL_SECONDS:
        return None
    return row


def _reap_stale(user_id: int, provider: str, group: str, account_id: str) -> int:
    """把该账户下过期的 running 收成 error，返回收掉的条数。

    必须在插入之前收：唯一部分索引保证「同账户最多一条 running」，一条进程重启留下
    的孤儿行只要还挂着 running，新同步就永远插不进去——用户会被一条死任务永久挡住。
    时间基准取 ``started_at or created_at``：认领过就从认领算，没认领过（spawn 失败）
    就从建行算。
    """
    now = _naive(now_shanghai())
    cutoff = now - timedelta(seconds=RUNNING_TTL_SECONDS)
    with user_session() as db:
        reaped = (
            db.query(McpSyncTask)
            .filter(
                McpSyncTask.user_id == user_id,
                McpSyncTask.provider == provider,
                McpSyncTask.account_group == group,
                McpSyncTask.upstream_account_id == account_id,
                McpSyncTask.status == STATUS_RUNNING,
                func.coalesce(McpSyncTask.started_at, McpSyncTask.created_at) < cutoff,
            )
            .update(
                {
                    McpSyncTask.status: STATUS_ERROR,
                    McpSyncTask.error_message: TIMEOUT_MESSAGE,
                    McpSyncTask.finished_at: now,
                },
                synchronize_session=False,
            )
        )
        db.commit()
    if reaped:
        logger.warning(f'MCP 同步任务超时未收尾，按失败处理 user={user_id} provider={provider} count={reaped}')
    return int(reaped or 0)


def _claim(task_id: int) -> bool:
    """worker 一次性认领（CAS）：只有把 ``started_at`` 从 NULL 写成时间的那一个能执行。

    防的是同一个 task 被 spawn 两次——重复执行 = 上游被调两次 + 审计多一行，而任务行
    看起来还是一次同步。目前 spawn 只有 dispatch 一处，但这是幂等的底盘：将来加
    「手动重跑卡住的任务」时不必再想一遍这件事。
    """
    with user_session() as db:
        claimed = (
            db.query(McpSyncTask)
            .filter(
                McpSyncTask.id == task_id,
                McpSyncTask.status == STATUS_RUNNING,
                McpSyncTask.started_at.is_(None),
            )
            .update({McpSyncTask.started_at: _naive(now_shanghai())}, synchronize_session=False)
        )
        db.commit()
    return bool(claimed)


def _start_or_reuse(
    user_id: int,
    provider: str,
    group: str,
    account_id: str,
    ledger_id: int,
    force: bool,
) -> Tuple[Dict[str, Any], bool]:
    """建任务或复用正在跑的那个，返回 ``(行, 是否复用)``。

    三层，缺一层都不算幂等：
    1. 先收过期孤儿（死任务会占住唯一索引，见 ``_reap_stale``）；
    2. 查在跑的——连点走这条，零写入；
    3. 插入撞唯一索引 ⇒ 并发的另一个请求刚提交，重查并复用**它的**任务。
       第 3 层是兜底而不是冗余：第 2 步的 SELECT 与插入是两个独立事务，双击时
       两个请求完全可能都读到空，这正是当初 ``bind()`` 那个「先查后插」的形状。
    """
    _reap_stale(user_id, provider, group, account_id)
    running = _running_for(user_id, provider, group, account_id)
    if running is not None:
        logger.debug(f'复用进行中的同步任务 task={running["id"]} provider={provider}')
        return running, True
    try:
        task_id = _create(user_id, provider, group, account_id, ledger_id, force)
    except IntegrityError:
        existing = _running_for(user_id, provider, group, account_id)
        if existing is None:
            raise  # 不是「同账户在跑」引起的冲突，别把真错误吞成一次「复用」
        logger.debug(f'并发建任务撞唯一索引，复用已有任务 task={existing["id"]}')
        return existing, True
    created = _load(task_id)
    if created is None:  # pragma: no cover - 刚建的行不可能读不到
        raise RuntimeError('同步任务创建失败')
    return created, False


# ── 线程 ──
def _spawn(task_id: int) -> None:
    """起 worker 线程（测试替换这一缝为同步执行，避免真起线程打网络）。"""
    threading.Thread(target=_run, args=(task_id,), daemon=True, name=f'mcp-sync-{task_id}').start()


def _run(task_id: int) -> None:
    """worker 线程体：跑同步并落终态。**任何异常都必须落到任务行**，否则前端轮询到超时。"""
    if not _claim(task_id):
        # 已经被别的线程认领（重复 spawn），或已被读侧自愈收尾（状态已不是 running）
        logger.warning(f'MCP 同步任务已被接管或已收尾，跳过重复执行 task={task_id}')
        return
    task = _load(task_id)
    if task is None:  # pragma: no cover - 认领成功却能删行，今天没有删除入口
        logger.warning(f'MCP 同步任务行丢失 task={task_id}')
        return
    accounts: List[Dict[str, Any]] = [{'group': task['account_group'], 'id': task['upstream_account_id']}]
    try:
        result = run_sync(
            task['provider'],
            task['user_id'],
            accounts,
            task['ledger_id'],
            bool(task['force']),
        )
    except McpError as exc:
        # 上游 / 凭据类失败：user_message 已经脱敏，可直接给用户看
        _finalize(task_id, status=STATUS_ERROR, error=exc.user_message)
    except ValueError as exc:
        # 选择类错误（账户类型错位、账本越权）——建任务后权限可能已变
        _finalize(task_id, status=STATUS_ERROR, error=str(exc))
    except Exception:  # noqa: BLE001 - 线程不能静默死亡，必须把失败写进任务行
        logger.exception(f'MCP 同步任务异常退出 task={task_id}')
        _finalize(task_id, status=STATUS_ERROR, error=RUN_ERROR_FALLBACK)
    else:
        _finalize(task_id, status=STATUS_SUCCESS, result=result)


# ── 对外入口 ──
def dispatch(
    provider: str,
    user_id: int,
    accounts: List[Dict[str, Any]],
    ledger_id: int,
    force: bool = False,
) -> Dict[str, Any]:
    """校验 → 建任务或复用 → 起线程，立即返回任务快照（视图层转 202）。

    幂等语义：同一账户在跑时，**重复 POST 返回同一个 task_id**（``reused=True``），
    不会再起第二个 worker——双击、超时重试、两个标签页都是这个路径。

    Raises:
        SyncSelectionError: 账户没选 / 类型错位 / 账本越权（视图层转 422，**在建任务之前**）。
    """
    validate_sync_request(provider, user_id, accounts, ledger_id)
    account = accounts[0]
    group = str(account.get('group') or '')
    account_id = str(account.get('id') or '')

    row, reused = _start_or_reuse(user_id, provider, group, account_id, ledger_id, force)
    # 先取快照再起线程：202 的语义恒定是「刚建好、running」。若先起线程，
    # 极快的上游会让响应体偶尔带 success，客户端就得处理「202 但已完成」两套路径。
    snapshot = _snapshot(row, reused=reused)
    if not reused:
        _spawn(row['id'])
    return snapshot


def get_task(user_id: int, provider: str, task_id: int) -> Optional[Dict[str, Any]]:
    """读任务状态；不属于该用户 / 该 provider 一律返回 None（不泄露任务是否存在）。"""
    task = _load(task_id)
    if task is None or task['user_id'] != user_id or task['provider'] != provider:
        return None
    if (
        task['status'] == STATUS_RUNNING
        and _age_seconds(task['started_at'] or task['created_at']) > RUNNING_TTL_SECONDS
    ):
        # 孤儿自愈：线程已随进程消失，任务行还挂着 running，读一次就收尾
        logger.warning(f'MCP 同步任务超时未收尾，按失败处理 task={task_id}')
        _finish(task_id, status=STATUS_ERROR, error=TIMEOUT_MESSAGE)
        task = _load(task_id) or task
    return _snapshot(task)
