# -*- coding: utf-8 -*-
"""经理深度报告异步生成任务状态机（#4150，设计稿 §5）。

阶段：``facts_ready → enriching → drafting → qcing → ready / failed``。

硬边界：
- 请求路径只做本地事实计算 + 建/复用任务行，**零 LLM / 跨网络调用**；
- worker 线程独立开 user / market 两域会话（零 join），任何异常都落 `failed`；
- 部分唯一索引 + `started_at` CAS + running TTL 自愈三层保证幂等；
- 只在 `ready` 时按家庭幂等发一条报告就绪通知，QC 不过不缓存、不发通知。
"""

from __future__ import annotations

import json
import threading
from contextlib import closing
from datetime import datetime, timedelta
from typing import Any, Callable, Dict, Optional, Tuple

from loguru import logger
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from app.core import db_factory as db_f
from app.core.coerce import iso_or_none
from app.core.exceptions import ErrorCode, SBException
from app.core.notification_categories import NotificationCategory, NotificationSourceType
from app.core.time_utils import now_shanghai
from app.domains.funds.models import Manager
from app.domains.usage.models import UserUsage
from app.models.manager_report_task import (
    ACTIVE_STATUSES,
    STATUS_DRAFTING,
    STATUS_ENRICHING,
    STATUS_FACTS_READY,
    STATUS_FAILED,
    STATUS_QCING,
    STATUS_READY,
    ManagerReportTask,
)
from app.services.ai_recognizer import guards, llm, llm_response
from app.services.ai_recognizer.retry_policy import SERVICE_UNAVAILABLE_MESSAGE
from app.services.manager import (
    manager_decision_card_access,
    manager_deep_analysis,
    manager_deep_quota,
    manager_narrative,
    manager_narrative_generate,
    manager_report_debug,
)
from app.services.manager.manager_cap_tier_override import get_override as get_cap_tier_override
from app.services.manager.manager_code import bare_manager_code
from app.services.notification.notification_service import build_dedup_key, emit_many

#: 未终态任务的超时自愈阈值。叙事冷启动走 LLM（单次 60s 超时 + 重试），实测
#: 2026-12-27 一轮 305s；原值 300s 会在合法任务仍在生成时被轮询触发的 `_reap_stale`
#: 误收成 failed。放宽到 900s，前端轮询上限与之对齐。
RUNNING_TTL_SECONDS = 900
TIMEOUT_MESSAGE = '报告生成超时未返回（服务可能重启过），请重新发起'
RUN_ERROR_FALLBACK = '报告生成出现内部错误，请稍后重试'
QC_ERROR_MESSAGE = manager_narrative_generate.QC_DEGRADED_MESSAGE
#: 上游空正文与 QC 违规分开：前者是服务可用性故障，后者才是模型输出不合规
UPSTREAM_EMPTY_MESSAGE = manager_narrative_generate.UPSTREAM_EMPTY_MESSAGE

_FIELDS = (
    'id',
    'user_id',
    'family_id',
    'mgr_code',
    'legs',
    'fact_fingerprint',
    'prompt_version',
    'audience',
    'status',
    'result_json',
    'error_message',
    'created_at',
    'started_at',
    'finished_at',
    'notified_at',
)


def _bad(message: str, status_code: int = 400) -> SBException:
    return SBException(code=ErrorCode.INVALID_PARAMS.value[0], message=message, status_code=status_code)


def _naive(value: Optional[datetime]) -> Optional[datetime]:
    return value.replace(tzinfo=None) if value is not None and value.tzinfo else value


def _now() -> datetime:
    return _naive(now_shanghai())


def _age_seconds(value: Optional[datetime]) -> float:
    created = _naive(value)
    return (_now() - created).total_seconds() if created is not None else 0.0


def _row_dict(task: ManagerReportTask) -> Dict[str, Any]:
    return {field: getattr(task, field) for field in _FIELDS}


def _load(task_id: int) -> Optional[Dict[str, Any]]:
    with db_f.user_session_factory()() as db:
        task = db.get(ManagerReportTask, task_id)
        return None if task is None else _row_dict(task)


def _ensure_quota_row(user_id: int) -> None:
    period = now_shanghai().date()
    with db_f.user_session_factory()() as db:
        row = (
            db.query(UserUsage)
            .filter_by(
                user_id=user_id,
                feature=manager_narrative_generate.NARRATIVE_FEATURE,
                period_date=period,
            )
            .first()
        )
        if row is None:
            db.add(
                UserUsage(
                    user_id=user_id,
                    feature=manager_narrative_generate.NARRATIVE_FEATURE,
                    period_date=period,
                    count=0,
                    quota=manager_narrative_generate.NARRATIVE_DAILY_QUOTA,
                )
            )
            db.commit()


def _require_quota(user_id: int) -> None:
    """请求路径配额预检：配额耗尽当场 429，不建任务、不让 worker 事后静默失败。

    只在「缓存未命中且没有可复用的在跑任务」这条新建路径上调用——缓存命中不消耗配额，
    复用在跑任务也不应因同批配额已在途而被拒。
    """
    _ensure_quota_row(user_id)
    feature = manager_narrative_generate.NARRATIVE_FEATURE
    info = guards.check_usage(user_id, feature=feature)
    if info['remaining'] <= 0:
        # 文案与 guards.consume_usage 的 429 口径一致（同一条用户可见提示）
        raise SBException(
            code=ErrorCode.USAGE_LIMIT_EXCEEDED.code,
            message=f'今日 {feature} 识别次数已用完（{info["quota"]} 次/天），请明日再试',
            status_code=ErrorCode.USAGE_LIMIT_EXCEEDED.http_status,
        )


def _active_for(
    user_id: int, mgr_code: str, legs: str, fact_fingerprint: str, prompt_version: str
) -> Optional[Dict[str, Any]]:
    with db_f.user_session_factory()() as db:
        task = (
            db.query(ManagerReportTask)
            .filter(
                ManagerReportTask.user_id == user_id,
                ManagerReportTask.mgr_code == mgr_code,
                ManagerReportTask.legs == legs,
                ManagerReportTask.fact_fingerprint == fact_fingerprint,
                ManagerReportTask.prompt_version == prompt_version,
                ManagerReportTask.status.in_(ACTIVE_STATUSES),
            )
            .order_by(ManagerReportTask.id.desc())
            .first()
        )
        return None if task is None else _row_dict(task)


def _reap_stale(user_id: Optional[int] = None) -> int:
    """把超时的未终态任务收成 failed（进程重启留下的孤儿不能永久挡住新任务）。"""
    cutoff = _now() - timedelta(seconds=RUNNING_TTL_SECONDS)
    with db_f.user_session_factory()() as db:
        query = db.query(ManagerReportTask).filter(
            ManagerReportTask.status.in_(ACTIVE_STATUSES),
            func.coalesce(ManagerReportTask.started_at, ManagerReportTask.created_at) < cutoff,
        )
        if user_id is not None:
            query = query.filter(ManagerReportTask.user_id == user_id)
        reaped = query.update(
            {
                ManagerReportTask.status: STATUS_FAILED,
                ManagerReportTask.error_message: TIMEOUT_MESSAGE,
                ManagerReportTask.finished_at: _now(),
            },
            synchronize_session=False,
        )
        db.commit()
    return int(reaped or 0)


def _create(
    user_id: int,
    family_id: int,
    mgr_code: str,
    legs: str,
    fact_fingerprint: str,
    prompt_version: str,
    audience: str = manager_narrative.AUDIENCE_PUBLIC,
) -> int:
    with db_f.user_session_factory()() as db:
        task = ManagerReportTask(
            user_id=user_id,
            family_id=family_id,
            mgr_code=mgr_code,
            legs=legs,
            fact_fingerprint=fact_fingerprint,
            prompt_version=prompt_version,
            audience=audience,
            status=STATUS_FACTS_READY,
        )
        db.add(task)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            raise
        return int(task.id)


def _start_or_reuse(
    user_id: int,
    family_id: int,
    mgr_code: str,
    legs: str,
    fact_fingerprint: str,
    prompt_version: str,
    audience: str = manager_narrative.AUDIENCE_PUBLIC,
    pre_create_check: Optional[Callable[[], None]] = None,
) -> Tuple[Dict[str, Any], bool]:
    _reap_stale(user_id)
    running = _active_for(user_id, mgr_code, legs, fact_fingerprint, prompt_version)
    if running is not None:
        return running, True
    if pre_create_check is not None:
        pre_create_check()
    try:
        task_id = _create(user_id, family_id, mgr_code, legs, fact_fingerprint, prompt_version, audience)
    except IntegrityError:
        existing = _active_for(user_id, mgr_code, legs, fact_fingerprint, prompt_version)
        if existing is None:
            raise
        return existing, True
    created = _load(task_id)
    if created is None:  # pragma: no cover - 刚建的行不可能读不到
        raise RuntimeError('报告任务创建失败')
    return created, False


def _create_ready(
    user_id: int,
    family_id: int,
    mgr_code: str,
    legs: str,
    fact_fingerprint: str,
    prompt_version: str,
    result: Dict[str, Any],
    audience: str = manager_narrative.AUDIENCE_PUBLIC,
) -> int:
    """热集 / 缓存命中时直接落 ready 任务行，用户点开零等待、无需起线程。"""
    with db_f.user_session_factory()() as db:
        task = ManagerReportTask(
            user_id=user_id,
            family_id=family_id,
            mgr_code=mgr_code,
            legs=legs,
            fact_fingerprint=fact_fingerprint,
            prompt_version=prompt_version,
            audience=audience,
            status=STATUS_READY,
            result_json=result,
            started_at=_now(),
            finished_at=_now(),
            notified_at=_now(),
        )
        db.add(task)
        db.commit()
        return int(task.id)


def _claim(task_id: int) -> bool:
    with db_f.user_session_factory()() as db:
        claimed = (
            db.query(ManagerReportTask)
            .filter(
                ManagerReportTask.id == task_id,
                ManagerReportTask.status.in_(ACTIVE_STATUSES),
                ManagerReportTask.started_at.is_(None),
            )
            .update({ManagerReportTask.started_at: _now()}, synchronize_session=False)
        )
        db.commit()
    return bool(claimed)


def _advance(task_id: int, status: str) -> bool:
    with db_f.user_session_factory()() as db:
        changed = (
            db.query(ManagerReportTask)
            .filter(ManagerReportTask.id == task_id, ManagerReportTask.status.in_(ACTIVE_STATUSES))
            .update({ManagerReportTask.status: status}, synchronize_session=False)
        )
        db.commit()
    return bool(changed)


def _finalize(
    task_id: int,
    *,
    status: str,
    result: Optional[Dict[str, Any]] = None,
    error: Optional[str] = None,
) -> bool:
    with db_f.user_session_factory()() as db:
        changed = (
            db.query(ManagerReportTask)
            .filter(ManagerReportTask.id == task_id, ManagerReportTask.status.in_(ACTIVE_STATUSES))
            .update(
                {
                    ManagerReportTask.status: status,
                    ManagerReportTask.result_json: result,
                    ManagerReportTask.error_message: (error or '')[:500] or None,
                    ManagerReportTask.finished_at: _now(),
                },
                synchronize_session=False,
            )
        )
        db.commit()
    return bool(changed)


def _manager_name_for_notification(mgr_code: str) -> str:
    """就绪通知必须带经理姓名：按冗余键 ``mgr_code`` 去 market 域两步查询（不 join）。

    查不到姓名时直接抛错，不退回裸编码——否则消息盒里只剩 ``MGR_xxx``，用户分不清
    是哪位经理的报告；异常由 ``_run`` 的 try/except 记日志，不发无名称的通知。
    """
    code = bare_manager_code(mgr_code)
    with closing(db_f.market_session_factory()()) as market_db:
        manager = market_db.query(Manager).filter(Manager.mgr_code == code).first() if code else None
        name = (manager.name or '').strip() if manager is not None else ''
    if not name:
        raise RuntimeError(f'经理名称缺失，无法发送报告就绪通知：{mgr_code}')
    return name


def _emit_ready_notification(task: Dict[str, Any]) -> None:
    """仅 `ready` 发一次就绪通知；通知失败不回滚已就绪的任务。"""
    mgr_name = _manager_name_for_notification(task['mgr_code'])
    source_type = NotificationSourceType.MANAGER_REPORT_READY.value
    with db_f.user_session_factory()() as db:
        claimed = (
            db.query(ManagerReportTask)
            .filter(
                ManagerReportTask.id == task['id'],
                ManagerReportTask.status == STATUS_READY,
                ManagerReportTask.notified_at.is_(None),
            )
            .update({ManagerReportTask.notified_at: _now()}, synchronize_session=False)
        )
        if not claimed:
            db.rollback()
            return
        emit_many(
            db,
            task['family_id'],
            [
                {
                    'level': 'P2',
                    'category': NotificationCategory.REPORT.value,
                    'source_type': source_type,
                    'source_key': task['mgr_code'],
                    'title': f'{mgr_name}的研究报告已生成',
                    'body': f'{mgr_name}（{task["mgr_code"]}）的研究报告已就绪，点击查看',
                    'dedup_key': build_dedup_key(source_type, f'{task["mgr_code"]}:{task["fact_fingerprint"]}'),
                }
            ],
        )
        db.commit()


def _task_result(task: Dict[str, Any]) -> Dict[str, Any]:
    payload = task.get('result_json')
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except ValueError:
            payload = None
    return {
        'task_id': task['id'],
        'status': task['status'],
        'mgr_code': task['mgr_code'],
        'legs': task['legs'],
        'fact_fingerprint': task['fact_fingerprint'],
        'prompt_version': task['prompt_version'],
        'result': payload,
        'error': task['error_message'],
        'notified': task['notified_at'] is not None,
        'created_at': iso_or_none(task.get('created_at')),
        'started_at': iso_or_none(task.get('started_at')),
        'finished_at': iso_or_none(task.get('finished_at')),
    }


def enqueue(
    *,
    user_id: int,
    family_id: int,
    mgr_code: str,
    legs: str,
    audience: str = manager_narrative.AUDIENCE_PUBLIC,
    spawn_fn: Optional[Callable[[int], None]] = None,
) -> Dict[str, Any]:
    """建/复用异步报告任务；请求级只做本地事实计算，不做任何跨网络调用。"""
    if audience not in manager_narrative.AUDIENCES:
        raise _bad(f'未知渲染档位：{audience}', status_code=400)
    with closing(db_f.user_session_factory()()) as user_db, closing(db_f.market_session_factory()()) as market_db:
        if audience == manager_narrative.AUDIENCE_PRIVATE:
            manager_decision_card_access.require_private_access(user_db, user_id)
        override = get_cap_tier_override(user_db, family_id, mgr_code)
        fact_bundle = manager_deep_analysis.build_manager_deep_analysis(
            market_db,
            mgr_code,
            legs=legs,
            tier_override=override,
            on_first_analysis=lambda: manager_deep_quota.consume_first_analysis(user_db, family_id),
        )
        if fact_bundle is None:
            raise _bad(f'基金经理不存在：{mgr_code}', status_code=404)
        fingerprint = fact_bundle.get('fact_fingerprint')
        if not fingerprint:
            raise _bad('事实层未回显指纹，无法生成判断层', status_code=422)
        prompt_version = manager_narrative.PROMPT_VERSION
        cached = manager_narrative_generate.get_cached_narrative(market_db, mgr_code, legs, fingerprint, prompt_version)
        if cached is not None:
            # 热集离线预生成 / 既有缓存命中：直接秒读，不起线程也不发重复就绪通知
            ready_result = {
                'contract_version': manager_narrative.CONTRACT_VERSION,
                'prompt_version': prompt_version,
                'fact_fingerprint': fingerprint,
                'mgr_code': mgr_code,
                'legs': legs,
                'audience': audience,
                'label': manager_narrative_generate.NARRATIVE_LABEL,
                'status': 'ok',
                'narrative': manager_narrative.strip_for_audience(cached.payload_json, audience),
            }
            task_id = _create_ready(
                user_id, family_id, mgr_code, legs, fingerprint, prompt_version, ready_result, audience
            )
            return {**_task_result(_load(task_id)), 'reused': False}
        task, reused = _start_or_reuse(
            user_id,
            family_id,
            mgr_code,
            legs,
            fingerprint,
            prompt_version,
            audience,
            pre_create_check=lambda: _require_quota(user_id),
        )
    if not reused:
        (spawn_fn or _spawn)(task['id'])
    return {**_task_result(task), 'reused': reused}


def get_task(task_id: int, user_id: int) -> Optional[Dict[str, Any]]:
    """按 id 查任务（严格按 user_id 隔离）；超时未收尾的自愈为 failed。"""
    _reap_stale(user_id)
    with db_f.user_session_factory()() as db:
        task = (
            db.query(ManagerReportTask)
            .filter(ManagerReportTask.id == task_id, ManagerReportTask.user_id == user_id)
            .first()
        )
        return None if task is None else _task_result(_row_dict(task))


def latest_task(user_id: int, mgr_code: str, legs: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """查该用户某经理最近一次任务（供报告页刷新后恢复轮询）。"""
    _reap_stale(user_id)
    with db_f.user_session_factory()() as db:
        query = db.query(ManagerReportTask).filter(
            ManagerReportTask.user_id == user_id, ManagerReportTask.mgr_code == mgr_code
        )
        if legs:
            query = query.filter(ManagerReportTask.legs == legs)
        task = query.order_by(ManagerReportTask.id.desc()).first()
        return None if task is None else _task_result(_row_dict(task))


def _spawn(task_id: int) -> None:
    threading.Thread(target=_run, args=(task_id,), daemon=True, name=f'manager-report-{task_id}').start()


def _diagnose_worker_failure(task: Dict[str, Any], *, status: str, error: str) -> None:
    """worker 层非 QC 失败（业务异常 / 内部错误 / 空结果）也留一份诊断，便于串起全部失败点。

    LLM 原文类现场由 `invoke_and_parse` 落盘；这里补的是没走到模型或模型之外的失败，
    二者共用 `manager_report_debug` 目录，按时间排序即可还原一次任务的完整轨迹。
    """
    manager_report_debug.dump_generation(
        mgr_code=str(task.get('mgr_code') or ''),
        legs=str(task.get('legs') or ''),
        fact_fingerprint=str(task.get('fact_fingerprint') or ''),
        prompt_version=str(task.get('prompt_version') or ''),
        status=status,
        error=error,
        task_id=task.get('id'),
    )


def _run(task_id: int, call_llm_fn: Optional[Callable] = None) -> None:
    """worker 线程体：逐阶段推进，异常必落 failed，绝不静默死亡。"""
    if not _claim(task_id):
        return
    task = _load(task_id)
    if task is None:  # pragma: no cover
        return
    try:
        result = _execute(task, call_llm_fn=call_llm_fn)
    except manager_narrative.NarrativeQCError as exc:
        # 调试期记全量违规项（不再截断到 3 条）+ 完整上下文，模型原文见 manager_report_debug 诊断文件
        logger.warning(
            f'报告任务 QC 未过 task={task_id} mgr={task["mgr_code"]} legs={task["legs"]} '
            f'prompt_version={task["prompt_version"]} fingerprint={task["fact_fingerprint"]} '
            f'violations={exc.violations}'
        )
        _finalize(task_id, status=STATUS_FAILED, error=QC_ERROR_MESSAGE)
        return
    except llm_response.EmptyLLMResponseError as exc:
        logger.warning(
            f'报告任务上游空正文 task={task_id} mgr={task["mgr_code"]} legs={task["legs"]} '
            f'prompt_version={task["prompt_version"]} fingerprint={task["fact_fingerprint"]} error={exc}'
        )
        _finalize(task_id, status=STATUS_FAILED, error=UPSTREAM_EMPTY_MESSAGE)
        return
    except SBException as exc:
        # 业务性失败（配额耗尽 / 权益校验等）保留原始文案：前端直接展示 error，不能吞成
        # 通用「内部错误」——用户会误判成服务坏了，而实际是「今日次数已用完，请明日再试」。
        message = exc.message or RUN_ERROR_FALLBACK
        if message == SERVICE_UNAVAILABLE_MESSAGE:
            # 「AI 识别服务暂时不可用」属 LLM 可用性故障，与配额/权益类业务异常分开引导
            message = f'{message}。{manager_narrative_generate.LLM_SOURCE_HINT}'
        logger.warning(f'报告任务业务失败 task={task_id}: {message}')
        _diagnose_worker_failure(task, status='task_error', error=message)
        _finalize(task_id, status=STATUS_FAILED, error=message)
        return
    except Exception as exc:  # noqa: BLE001 - 线程不能静默死亡
        logger.exception(f'报告任务异常退出 task={task_id}: {exc}')
        _diagnose_worker_failure(task, status='task_error', error=f'{type(exc).__name__}: {exc}')
        _finalize(task_id, status=STATUS_FAILED, error=RUN_ERROR_FALLBACK)
        return
    if result is None:
        _diagnose_worker_failure(task, status='task_error', error=RUN_ERROR_FALLBACK)
        _finalize(task_id, status=STATUS_FAILED, error=RUN_ERROR_FALLBACK)
        return
    if not _finalize(task_id, status=STATUS_READY, result=result):
        return
    try:
        _emit_ready_notification(task)
    except Exception:  # noqa: BLE001 - 通知失败不回滚 ready
        logger.exception(f'报告就绪通知发送失败 task={task_id}')


def _execute(task: Dict[str, Any], call_llm_fn: Optional[Callable] = None) -> Optional[Dict[str, Any]]:
    """推进 enriching → drafting → qcing，返回可渲染的叙事信封。"""
    mgr_code = task['mgr_code']
    legs = task['legs']
    fingerprint = task['fact_fingerprint']
    prompt_version = task['prompt_version']
    audience = task.get('audience') or manager_narrative.AUDIENCE_PUBLIC
    with closing(db_f.user_session_factory()()) as user_db, closing(db_f.market_session_factory()()) as market_db:
        if audience == manager_narrative.AUDIENCE_PRIVATE:
            manager_decision_card_access.require_private_access(user_db, task['user_id'])
        cached = manager_narrative_generate.get_cached_narrative(market_db, mgr_code, legs, fingerprint, prompt_version)
        if cached is not None:
            payload = cached.payload_json
        else:
            payload = _draft_and_qc(
                task,
                user_db=user_db,
                market_db=market_db,
                call_llm_fn=call_llm_fn,
            )
    return {
        'contract_version': manager_narrative.CONTRACT_VERSION,
        'prompt_version': prompt_version,
        'fact_fingerprint': fingerprint,
        'mgr_code': mgr_code,
        'legs': legs,
        'audience': audience,
        'label': manager_narrative_generate.NARRATIVE_LABEL,
        'status': 'ok',
        'narrative': manager_narrative.strip_for_audience(payload, audience),
    }


def _draft_and_qc(task: Dict[str, Any], *, user_db, market_db, call_llm_fn: Optional[Callable]) -> Dict[str, Any]:
    """LLM 调用与机器质检（配额在 user 域，事实与叙事缓存在 market 域）。"""
    task_id = task['id']
    user_id = task['user_id']
    mgr_code = task['mgr_code']
    legs = task['legs']
    fingerprint = task['fact_fingerprint']
    prompt_version = task['prompt_version']

    if not _advance(task_id, STATUS_ENRICHING):
        raise RuntimeError('任务已收尾')
    fact_bundle = manager_deep_analysis.build_manager_deep_analysis(
        market_db, mgr_code, legs=legs, tier_override=get_cap_tier_override(user_db, task['family_id'], mgr_code)
    )
    if not fact_bundle or fact_bundle.get('fact_fingerprint') != fingerprint:
        raise RuntimeError('事实层指纹已变化，请重新发起')

    _ensure_quota_row(user_id)
    guards.consume_usage(user_id, feature=manager_narrative_generate.NARRATIVE_FEATURE)
    _advance(task_id, STATUS_DRAFTING)
    try:
        payload = manager_narrative_generate.invoke_and_parse(
            fact_bundle,
            fact_fingerprint=fingerprint,
            legs=legs,
            prompt_version=prompt_version,
            invoke=call_llm_fn or llm.call_llm,
            user_id=user_id,
            user_db=user_db,
            task_id=task_id,
        )
    except manager_narrative.NarrativeQCError:
        raise
    except Exception:
        guards.refund_usage(user_id, feature=manager_narrative_generate.NARRATIVE_FEATURE)
        raise
    _advance(task_id, STATUS_QCING)
    return manager_narrative_generate.save_narrative_cache(
        market_db, mgr_code, legs, fingerprint, prompt_version, payload
    )
