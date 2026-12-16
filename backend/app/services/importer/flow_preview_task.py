# -*- coding: utf-8 -*-
"""异步流水预览任务：POST 建任务即返回，worker 线程跑预览，前端轮询状态/进度。

WHY（2026-12-16）：天天基金流水预览是**同步**的，详情拉取 120 条 × 0.6s ≈ 70s，
而前端 `previewMcpFlows` 超时只有 60s（`frontend/src/api/mcp.ts`）⇒ 后端还在跑、
前端已经报「流水拉取失败」，用户重试又重复打上游（配额 300/天）。与对账任务
2026-11-29 的事故同构（见 ``services/mcp/sync_task`` 的 WHY）。

与对账任务的差别：
- 跑的东西不同：这里跑 ``preview_connector_flows``（只读、产出勾选行），不是
  ``run_reconcile``（改绑定、写审计）⇒ 独立成表，不共用 mcp_sync_tasks。
- 多了**进度**：worker 拉详情时逐条回调，节流写回 progress_done/total，
  前端据此显示「已拉取 N / M 条」——同步接口给不了这截可见性。

结构照搬 ``mcp/sync_task``：POST 只建一行 running（毫秒级）就返回 202，daemon
线程跑，结果写回；连点复用同账户在跑的任务（三层去重 + CAS 认领 + 孤儿自愈），
状态只前进不回退。这里只写服务层，端点在 ``domains/mcp/flow_views``。
"""

import json
import threading
from datetime import datetime, timedelta
from typing import Any, Callable, Dict, Optional, Tuple

from loguru import logger
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from app.core.coerce import iso_or_none as _iso
from app.core.database import user_session
from app.core.time_utils import now_shanghai
from app.models.mcp_flow_preview_task import (
    STATUS_ERROR,
    STATUS_RUNNING,
    STATUS_SUCCESS,
    McpFlowPreviewTask,
)
from app.services.connectors.errors import ConnectorError
from app.services.connectors.registry import is_connector
from app.services.importer.connector_flow import preview_connector_flows
from app.services.importer.flow_errors import FlowPreviewError
from app.services.importer.mcp_flow import flow_policy, preview_flows
from app.services.mcp.errors import McpError

#: running 超过这个时长仍未收尾 ⇒ 视为孤儿（进程重启 / 线程异常死亡）。
#: 单批 120 条 × 0.6s ≈ 70s，加 429 退避 ≤15s，5 分钟足够宽松。
RUNNING_TTL_SECONDS = 300

#: 进度写库节流：每拉这么多条才落一次库（避免 120 条 = 120 次短事务）。
PROGRESS_WRITE_STEP = 5

RUN_ERROR_FALLBACK = '流水预览过程中出现内部错误，请稍后重试'
TIMEOUT_MESSAGE = '预览超时未返回（服务可能重启过），请重新发起'

_FIELDS = (
    'id',
    'user_id',
    'provider',
    'account_group',
    'upstream_account_id',
    'ledger_id',
    'mode',
    'account_name',
    'as_of',
    'start',
    'end',
    'status',
    'progress_done',
    'progress_total',
    'result_json',
    'error_message',
    'created_at',
    'started_at',
    'finished_at',
)


# ── 时间口径 ──
def _naive(value: Optional[datetime]) -> Optional[datetime]:
    """统一成 naive 墙钟：SQLite 不保留时区偏移，read 回来是 naive。"""
    return value.replace(tzinfo=None) if value is not None and value.tzinfo else value


def _age_seconds(created_at: Optional[datetime]) -> float:
    created = _naive(created_at)
    if created is None:
        return 0.0
    return (_naive(now_shanghai()) - created).total_seconds()


# ── 请求校验（建任务前做，选错立即 422，不等一轮轮询）──
def validate_preview_request(provider: str, user_id: int, ledger_id: int, mode: str) -> None:
    """校验 provider / 模式 / 账本归属；任一项失败抛 ``FlowPreviewError``（视图转 422）。

    只做廉价的同步校验（DB 读 + 字符串判断），不碰上游——真正的取数在 worker 里。
    """
    if is_connector(provider):
        from app.services.importer.connector_flow import _FLOW_SOURCES  # noqa: PLC0415

        if provider not in _FLOW_SOURCES:
            raise FlowPreviewError(f'连接器 {provider} 暂不支持流水同步')
        if mode != 'history':
            raise FlowPreviewError('该连接器不支持按期初建仓；请改用历史流水')
    elif mode not in ('history', 'opening'):
        raise FlowPreviewError(f'未知模式 {mode!r}')
    if flow_policy(user_id, ledger_id) is None:
        raise FlowPreviewError('目标账本不存在或不属于当前账号')


# ── 行读写（每次一个短事务，绝不跨上游调用）──
def _row_dict(task: McpFlowPreviewTask) -> Dict[str, Any]:
    return {field: getattr(task, field) for field in _FIELDS}


def _load(task_id: int) -> Optional[Dict[str, Any]]:
    with user_session() as db:
        task = db.get(McpFlowPreviewTask, task_id)
        return None if task is None else _row_dict(task)


def _create(
    user_id: int,
    provider: str,
    group: str,
    account_id: str,
    ledger_id: int,
    mode: str,
    account_name: str,
    as_of: Optional[str],
    start: Optional[str],
    end: Optional[str],
) -> int:
    """插一行 running。撞唯一索引说明同账户已有在跑的任务，由调用方重查。"""
    with user_session() as db:
        task = McpFlowPreviewTask(
            user_id=user_id,
            provider=provider,
            account_group=group,
            upstream_account_id=account_id,
            ledger_id=ledger_id,
            mode=mode,
            account_name=account_name,
            as_of=as_of,
            start=start,
            end=end,
            status=STATUS_RUNNING,
        )
        db.add(task)
        try:
            db.commit()
        except IntegrityError:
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
    """跑完落终态；只允许 running → 终态，返回是否真的迁移了（条件更新）。"""
    values = {
        McpFlowPreviewTask.status: status,
        McpFlowPreviewTask.result_json: None if result is None else json.dumps(result, ensure_ascii=False),
        McpFlowPreviewTask.error_message: (error or '')[:500] or None,
        McpFlowPreviewTask.finished_at: _naive(now_shanghai()),
    }
    with user_session() as db:
        moved = (
            db.query(McpFlowPreviewTask)
            .filter(McpFlowPreviewTask.id == task_id, McpFlowPreviewTask.status == STATUS_RUNNING)
            .update(values, synchronize_session=False)
        )
        db.commit()
    if not moved:
        logger.debug(f'流水预览任务已不在 running，忽略收尾 task={task_id} status={status}')
    return bool(moved)


def _finalize(
    task_id: int,
    *,
    status: str,
    result: Optional[Dict[str, Any]] = None,
    error: Optional[str] = None,
) -> None:
    if not _finish(task_id, status=status, result=result, error=error):
        logger.warning(f'流水预览任务已收尾，本次结果丢弃 task={task_id} status={status}')


def _set_progress(task_id: int, *, done: int, total: int) -> None:
    """进度写回（worker 线程调用，节流后每 N 条一次）。同样只更新 running 行。"""
    with user_session() as db:
        db.query(McpFlowPreviewTask).filter(
            McpFlowPreviewTask.id == task_id,
            McpFlowPreviewTask.status == STATUS_RUNNING,
        ).update(
            {
                McpFlowPreviewTask.progress_done: max(0, int(done)),
                McpFlowPreviewTask.progress_total: max(0, int(total)),
            },
            synchronize_session=False,
        )
        db.commit()


# ── 快照（前端轮询的响应体）──
def _snapshot(task: Dict[str, Any], *, reused: bool = False) -> Dict[str, Any]:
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
        'account': {'group': task['account_group'], 'id': task['upstream_account_id'], 'name': task['account_name']},
        'ledger_id': task['ledger_id'],
        'mode': task['mode'],
        'progress': {'done': task['progress_done'] or 0, 'total': task['progress_total'] or 0},
        'result': result,
        'error': task['error_message'],
        'created_at': _iso(task.get('created_at')),
        'started_at': _iso(task.get('started_at')),
        'finished_at': _iso(task.get('finished_at')),
    }


# ── 去重 / 幂等 ──
def _running_for(user_id: int, provider: str, group: str, account_id: str) -> Optional[Dict[str, Any]]:
    with user_session() as db:
        task = (
            db.query(McpFlowPreviewTask)
            .filter(
                McpFlowPreviewTask.user_id == user_id,
                McpFlowPreviewTask.provider == provider,
                McpFlowPreviewTask.account_group == group,
                McpFlowPreviewTask.upstream_account_id == account_id,
                McpFlowPreviewTask.status == STATUS_RUNNING,
            )
            .order_by(McpFlowPreviewTask.id.desc())
            .first()
        )
        if task is None:
            return None
        row = _row_dict(task)
    if _age_seconds(row['started_at'] or row['created_at']) > RUNNING_TTL_SECONDS:
        return None
    return row


def _reap_stale(user_id: int, provider: str, group: str, account_id: str) -> int:
    """把该账户下过期的 running 收成 error（进程重启留下的孤儿不能永久占唯一索引）。"""
    cutoff = _naive(now_shanghai()) - timedelta(seconds=RUNNING_TTL_SECONDS)
    with user_session() as db:
        reaped = (
            db.query(McpFlowPreviewTask)
            .filter(
                McpFlowPreviewTask.user_id == user_id,
                McpFlowPreviewTask.provider == provider,
                McpFlowPreviewTask.account_group == group,
                McpFlowPreviewTask.upstream_account_id == account_id,
                McpFlowPreviewTask.status == STATUS_RUNNING,
                func.coalesce(McpFlowPreviewTask.started_at, McpFlowPreviewTask.created_at) < cutoff,
            )
            .update(
                {
                    McpFlowPreviewTask.status: STATUS_ERROR,
                    McpFlowPreviewTask.error_message: TIMEOUT_MESSAGE,
                    McpFlowPreviewTask.finished_at: _naive(now_shanghai()),
                },
                synchronize_session=False,
            )
        )
        db.commit()
    if reaped:
        logger.warning(f'流水预览任务超时未收尾，按失败处理 user={user_id} provider={provider} count={reaped}')
    return int(reaped or 0)


def _claim(task_id: int) -> bool:
    """worker 一次性认领（CAS）：只有把 started_at 从 NULL 写成时间的那一个能执行。"""
    with user_session() as db:
        claimed = (
            db.query(McpFlowPreviewTask)
            .filter(
                McpFlowPreviewTask.id == task_id,
                McpFlowPreviewTask.status == STATUS_RUNNING,
                McpFlowPreviewTask.started_at.is_(None),
            )
            .update({McpFlowPreviewTask.started_at: _naive(now_shanghai())}, synchronize_session=False)
        )
        db.commit()
    return bool(claimed)


def _start_or_reuse(
    user_id: int,
    provider: str,
    group: str,
    account_id: str,
    ledger_id: int,
    mode: str,
    account_name: str,
    as_of: Optional[str],
    start: Optional[str],
    end: Optional[str],
) -> Tuple[Dict[str, Any], bool]:
    """建任务或复用正在跑的那个，返回 ``(行, 是否复用)``。三层去重同 sync_task。"""
    _reap_stale(user_id, provider, group, account_id)
    running = _running_for(user_id, provider, group, account_id)
    if running is not None:
        logger.debug(f'复用进行中的流水预览任务 task={running["id"]} provider={provider}')
        return running, True
    try:
        task_id = _create(user_id, provider, group, account_id, ledger_id, mode, account_name, as_of, start, end)
    except IntegrityError:
        existing = _running_for(user_id, provider, group, account_id)
        if existing is None:
            raise
        logger.debug(f'并发建任务撞唯一索引，复用已有任务 task={existing["id"]}')
        return existing, True
    created = _load(task_id)
    if created is None:  # pragma: no cover
        raise RuntimeError('流水预览任务创建失败')
    return created, False


# ── 线程 ──
def _spawn(task_id: int) -> None:
    """起 worker 线程（测试替换这一缝为同步执行，避免真起线程打网络）。"""
    threading.Thread(target=_run, args=(task_id,), daemon=True, name=f'mcp-flow-preview-{task_id}').start()


def _progress_reporter(task_id: int) -> Callable[[int, int], None]:
    """生成节流的进度回调：每 PROGRESS_WRITE_STEP 条（或最后一条）才落一次库。"""
    state = {'last_written': 0}

    def report(done: int, total: int) -> None:
        if done - state['last_written'] >= PROGRESS_WRITE_STEP or done >= total:
            _set_progress(task_id, done=done, total=total)
            state['last_written'] = done

    return report


def _run(task_id: int) -> None:
    """worker 线程体：跑预览并落终态。任何异常都必须落到任务行。"""
    if not _claim(task_id):
        logger.warning(f'流水预览任务已被接管或已收尾，跳过重复执行 task={task_id}')
        return
    task = _load(task_id)
    if task is None:  # pragma: no cover
        logger.warning(f'流水预览任务行丢失 task={task_id}')
        return
    account = {
        'group': task['account_group'],
        'id': task['upstream_account_id'],
        'name': task['account_name'] or '',
    }
    on_progress = _progress_reporter(task_id)
    try:
        if is_connector(task['provider']):
            result = preview_connector_flows(
                task['provider'],
                task['user_id'],
                account=account,
                ledger_id=task['ledger_id'],
                mode=task['mode'],
                as_of=task['as_of'],
                start=task['start'],
                end=task['end'],
                progress_cb=on_progress,
            )
        else:
            result = preview_flows(
                task['provider'],
                task['user_id'],
                account=account,
                ledger_id=task['ledger_id'],
                mode=task['mode'],
                as_of=task['as_of'],
                start=task['start'],
                end=task['end'],
            )
    except FlowPreviewError as exc:
        _finalize(task_id, status=STATUS_ERROR, error=str(exc))
    except McpError as exc:
        _finalize(task_id, status=STATUS_ERROR, error=exc.user_message)
    except ConnectorError as exc:
        _finalize(task_id, status=STATUS_ERROR, error=exc.user_message)
    except ValueError as exc:
        _finalize(task_id, status=STATUS_ERROR, error=str(exc))
    except Exception:  # noqa: BLE001 - 线程不能静默死亡
        logger.exception(f'流水预览任务异常退出 task={task_id}')
        _finalize(task_id, status=STATUS_ERROR, error=RUN_ERROR_FALLBACK)
    else:
        _finalize(task_id, status=STATUS_SUCCESS, result=result)


# ── 对外入口 ──
def dispatch(
    provider: str,
    user_id: int,
    *,
    account: Dict[str, Any],
    ledger_id: int,
    mode: str,
    as_of: Optional[str] = None,
    start: Optional[str] = None,
    end: Optional[str] = None,
    account_name: str = '',
) -> Dict[str, Any]:
    """校验 → 建任务或复用 → 起线程，立即返回任务快照（视图层转 202）。"""
    validate_preview_request(provider, user_id, ledger_id, mode)
    group = str(account.get('group') or '')
    account_id = str(account.get('id') or '')
    row, reused = _start_or_reuse(
        user_id,
        provider,
        group,
        account_id,
        ledger_id,
        mode,
        account_name,
        as_of,
        start,
        end,
    )
    # 先取快照再起线程：202 语义恒为「刚建好、running」，客户端只处理一条路径。
    snapshot = _snapshot(row, reused=reused)
    if not reused:
        _spawn(row['id'])
    return snapshot


def get_task(user_id: int, provider: str, task_id: int) -> Optional[Dict[str, Any]]:
    """读任务状态；不属于该用户 / provider 一律 None（不泄露任务是否存在）。"""
    task = _load(task_id)
    if task is None or task['user_id'] != user_id or task['provider'] != provider:
        return None
    if (
        task['status'] == STATUS_RUNNING
        and _age_seconds(task['started_at'] or task['created_at']) > RUNNING_TTL_SECONDS
    ):
        logger.warning(f'流水预览任务超时未收尾，按失败处理 task={task_id}')
        _finish(task_id, status=STATUS_ERROR, error=TIMEOUT_MESSAGE)
        task = _load(task_id) or task
    return _snapshot(task)
