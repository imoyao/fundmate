# -*- coding: utf-8 -*-
"""经理研究报告 LM 判断层真实生成与叙事缓存（#4148，契约 §2/§4/§6）。

三层职责边界：
- 事实层 `manager_deep_analysis.build_with_quota` 是唯一数字真相源，带指纹缓存与
  首次分析配额；本模块只读它，绝不重复扣事实层额度。
- 判断层走 `user_llm_scope(allow_text=True)`（BYOK 优先、失败 fail-loud），
  输出经 `manager_narrative.parse_narrative` 机器质检；**QC 不过不半渲染**，
  返回 `status='degraded'` 让报告页只显示确定性事实层。
- `strip_for_audience` 是渲染裁剪唯一出口；`private` 由数据库层独立授权决定
  （设计稿 §7 / #4157），与付费等级解耦，未授权显性拒绝。
"""

from __future__ import annotations

import contextlib
import time
from typing import Any, Callable, Dict, Iterator, List, Optional

from app.core import database
from app.core.exceptions import ErrorCode, SBException
from app.core.time_utils import today_shanghai
from app.domains.usage.models import UserUsage
from app.models.manager_narrative_cache import ManagerNarrativeCache
from app.services.ai_recognizer import guards, llm, llm_response, llm_selection, llm_user_scope
from app.services.ai_recognizer.llm_report_model import ARK_MODEL_MANAGER_REPORT
from app.services.ai_recognizer.retry_policy import SERVICE_UNAVAILABLE_MESSAGE
from app.services.manager import (
    manager_decision_card_access,
    manager_deep_quota,
    manager_narrative,
    manager_narrative_prompt,
    manager_narrative_revision,
    manager_report_debug,
)

NARRATIVE_FEATURE = 'manager_narrative'
NARRATIVE_DAILY_QUOTA = 10  # 与 guards._get_usage 预置行一致，不挤占 OCR / research_summary
NARRATIVE_LABEL = 'AI 解释 · 待核对'
#: LLM 侧失败的可执行下一步：空响应 / QC 违规 / 服务不可用连续出现时，换源往往比原地重试更有效
LLM_SOURCE_HINT = '如反复失败，可在「AI 模型设置」更换 LLM 源后重试'
#: 上游空正文的用户可见提示：与「AI 解释未通过质量核对」分开，避免误导成内容违规
UPSTREAM_EMPTY_MESSAGE = f'AI 服务未返回正文，请稍后重试；确定性事实层可直接阅读。{LLM_SOURCE_HINT}'
QC_DEGRADED_MESSAGE = f'AI 解释未通过质量核对，请稍后重试；确定性事实层可直接阅读。{LLM_SOURCE_HINT}'


def _bad(message: str, status_code: int = 400) -> SBException:
    return SBException(code=ErrorCode.INVALID_PARAMS.value[0], message=message, status_code=status_code)


def _ensure_quota_row(user_id: int) -> None:
    """预置叙事独立配额行，使 guards.consume_usage 按本 feature 计次。"""
    period = today_shanghai()
    with database.get_session() as usage_db:
        row = (
            usage_db.query(UserUsage).filter_by(user_id=user_id, feature=NARRATIVE_FEATURE, period_date=period).first()
        )
        if row is None:
            usage_db.add(
                UserUsage(
                    user_id=user_id,
                    feature=NARRATIVE_FEATURE,
                    period_date=period,
                    count=0,
                    quota=NARRATIVE_DAILY_QUOTA,
                )
            )
            usage_db.commit()


def _qc_bundle(fact_bundle: Dict[str, Any]) -> Dict[str, Any]:
    """QC 数字收集用事实包副本：剔除顶层指纹 hex，避免指纹里的数字段误放行编造数字。"""
    return {key: value for key, value in fact_bundle.items() if key != 'fact_fingerprint'}


def _cache_row(market_db, mgr_code: str, legs: str, fact_fingerprint: str, prompt_version: str):
    return (
        market_db.query(ManagerNarrativeCache)
        .filter(
            ManagerNarrativeCache.mgr_code == mgr_code,
            ManagerNarrativeCache.legs == legs,
            ManagerNarrativeCache.fact_fingerprint == fact_fingerprint,
            ManagerNarrativeCache.prompt_version == prompt_version,
        )
        .first()
    )


def _save_cache(market_db, mgr_code: str, legs: str, fact_fingerprint: str, prompt_version: str, payload: dict):
    """写入叙事缓存；同键并发撞唯一约束时回滚并复用已有行（与事实层同口径）。"""
    row = _cache_row(market_db, mgr_code, legs, fact_fingerprint, prompt_version)
    if row is None:
        row = ManagerNarrativeCache(
            mgr_code=mgr_code,
            legs=legs,
            fact_fingerprint=fact_fingerprint,
            prompt_version=prompt_version,
            contract_version=manager_narrative.CONTRACT_VERSION,
            payload_json=payload,
        )
        market_db.add(row)
    else:
        row.payload_json = payload
        row.computed_at = today_shanghai()
    try:
        market_db.commit()
    except Exception:  # noqa: BLE001 - 并发写入同键：撞唯一约束时复用已有行
        market_db.rollback()
        existing = _cache_row(market_db, mgr_code, legs, fact_fingerprint, prompt_version)
        if existing is None:
            raise
        return existing.payload_json
    return payload


def get_cached_narrative(market_db, mgr_code: str, legs: str, fact_fingerprint: str, prompt_version: str):
    """公开给异步 worker 与热集预生成读取叙事缓存。"""
    return _cache_row(market_db, mgr_code, legs, fact_fingerprint, prompt_version)


def save_narrative_cache(
    market_db, mgr_code: str, legs: str, fact_fingerprint: str, prompt_version: str, payload: dict
):
    """公开给异步 worker 与热集预生成写入叙事缓存（仅写 QC 通过的 payload）。"""
    return _save_cache(market_db, mgr_code, legs, fact_fingerprint, prompt_version, payload)


def generate_narrative(
    *,
    user_id: int,
    family_id: int,
    mgr_code: str,
    legs: str,
    audience: str,
    user_db,
    market_db,
    refresh: bool = False,
    call_llm_fn: Optional[Callable] = None,
) -> Dict[str, Any]:
    """生成（或命中缓存）判断层叙事；QC 不过降级回事实层，不半渲染。"""
    if audience not in manager_narrative.AUDIENCES:
        raise _bad(f'未知渲染档位：{audience}', status_code=400)
    if audience == manager_narrative.AUDIENCE_PRIVATE:
        manager_decision_card_access.require_private_access(user_db, user_id)

    # 与 `manager-deep-analysis` 端点同一编排（同一 user 域认定档 → 同一事实指纹）
    fact_bundle = manager_deep_quota.build_with_quota(user_db, market_db, family_id, mgr_code, refresh=False, legs=legs)
    if fact_bundle is None:
        raise _bad(f'基金经理不存在：{mgr_code}', status_code=404)

    fact_fingerprint = fact_bundle.get('fact_fingerprint')
    if not fact_fingerprint:
        raise _bad('事实层未回显指纹，无法生成判断层', status_code=422)

    prompt_version = manager_narrative.PROMPT_VERSION
    envelope = {
        'contract_version': manager_narrative.CONTRACT_VERSION,
        'prompt_version': prompt_version,
        'fact_fingerprint': fact_fingerprint,
        'mgr_code': mgr_code,
        'legs': legs,
        'audience': audience,
        'label': NARRATIVE_LABEL,
    }

    cached = _cache_row(market_db, mgr_code, legs, fact_fingerprint, prompt_version)
    if cached is not None and not refresh:
        return {
            **envelope,
            'status': 'ok',
            'cached': True,
            'narrative': manager_narrative.strip_for_audience(cached.payload_json, audience),
        }

    invoke = call_llm_fn or llm.call_llm
    _ensure_quota_row(user_id)
    guards.consume_usage(user_id, feature=NARRATIVE_FEATURE)
    try:
        payload = invoke_and_parse(
            fact_bundle,
            fact_fingerprint=fact_fingerprint,
            legs=legs,
            prompt_version=prompt_version,
            invoke=invoke,
            user_id=user_id,
            user_db=user_db,
        )
    except manager_narrative.NarrativeQCError as exc:
        # QC 不过不缓存、不半渲染；报告页据此只展示确定性事实层
        return {
            **envelope,
            'status': 'degraded',
            'cached': False,
            'narrative': None,
            'message': QC_DEGRADED_MESSAGE,
            'qc_violations': exc.violations[:10],
        }
    except llm_response.EmptyLLMResponseError as exc:
        guards.refund_usage(user_id, feature=NARRATIVE_FEATURE)
        raise SBException(
            code=ErrorCode.OCR_SERVICE_UNAVAILABLE.code,
            message=UPSTREAM_EMPTY_MESSAGE,
            status_code=ErrorCode.OCR_SERVICE_UNAVAILABLE.http_status,
        ) from exc
    except Exception:
        guards.refund_usage(user_id, feature=NARRATIVE_FEATURE)
        raise

    saved = _save_cache(market_db, mgr_code, legs, fact_fingerprint, prompt_version, payload)
    return {
        **envelope,
        'status': 'ok',
        'cached': False,
        'narrative': manager_narrative.strip_for_audience(saved, audience),
    }


def _report_model() -> Optional[str]:
    """本次报告调用选择的模型：BYOK 优先，系统档走报告专用档。

    ``llm_providers.route`` 对**显式 model** 一律直连 ARK、不再看用户覆盖，故这里必须先判
    「本轮是否已绑定用户模型」（`llm_user_scope` 绑定的 override）：有 → 返回 None 交回 route
    走用户模型；没有（系统档 / 热集预生成）→ 返回报告专用档 `ARK_MODEL_MANAGER_REPORT`。
    """
    if llm_selection.active_provider() is not None:
        return None
    return ARK_MODEL_MANAGER_REPORT


@contextlib.contextmanager
def _llm_user_scope(user_id: Optional[int], user_db) -> Iterator[None]:
    """按 user_id 决定是否绑定 BYOK 作用域；离线预生成不进来。"""
    if user_id is None:
        yield
        return
    with llm_user_scope.user_llm_scope(user_id, db=user_db, allow_text=True):
        yield


def _call_once(invoke: Callable, content: str, model: Optional[str]) -> str:
    """单次非流式文本调用；空正文由 llm_response 归类，不在此重试。"""
    return llm_response.require_content(
        invoke(
            [{'type': 'text', 'text': content}],
            manager_narrative_prompt.SYSTEM_PROMPT,
            thinking='disabled',
            model=model,
        )
    )


def invoke_and_parse(
    fact_bundle: Dict[str, Any],
    *,
    fact_fingerprint: str,
    legs: str,
    prompt_version: str,
    invoke: Callable,
    user_id: Optional[int] = None,
    user_db=None,
    task_id: Optional[int] = None,
) -> Dict[str, Any]:
    """跑「提示词正文 → 模型调用 → 机器质检」闭环，供同步端点、异步 worker 与热集共用。

    QC 失败且存在具体 violations 时，把「逐条违规 + 首轮原文 + 原事实包」反馈给同一
    模型修订一次（最多 ``MAX_QC_ATTEMPTS`` 轮），修订轮仍跑完整质检，不放宽任何红线；
    空正文 / 服务不可用没有可反馈理由，绝不盲目重发。

    ``user_id`` 非空时走 `user_llm_scope`（BYOK 优先、失败 fail-loud）；热集离线预生成
    不传 `user_id`，直接用系统 Key 且不扣任何用户配额。

    每轮都落一份诊断（带 ``attempt``），详见 ``manager_report_debug``；诊断写入失败
    不影响本函数返回或抛错。
    """
    user_content = manager_narrative_prompt.build_user_content(
        _qc_bundle(fact_bundle),
        legs=legs,
        fact_fingerprint=fact_fingerprint,
    )
    qc_bundle = _qc_bundle(fact_bundle)
    model: Optional[str] = None
    started = time.monotonic()
    raw: Optional[str] = None
    status = 'llm_error'
    violations: Optional[List[str]] = None
    error: Optional[str] = None
    attempt = 0
    dumped_attempt = 0

    def dump(current_status: str) -> None:
        nonlocal dumped_attempt
        dumped_attempt = attempt
        manager_report_debug.dump_generation(
            mgr_code=str(fact_bundle.get('mgr_code') or ''),
            legs=legs,
            fact_fingerprint=fact_fingerprint,
            prompt_version=prompt_version,
            status=current_status,
            raw=raw,
            qc_violations=violations,
            error=error,
            model=model,
            task_id=task_id,
            elapsed_s=time.monotonic() - started,
            attempt=attempt,
        )

    try:
        with _llm_user_scope(user_id, user_db):
            # _report_model 必须在 scope 内求值：active_provider 依赖 scope 绑定的 override
            model = _report_model()
            for attempt in range(1, manager_narrative_revision.MAX_QC_ATTEMPTS + 1):
                raw = _call_once(invoke, user_content, model)
                try:
                    payload = manager_narrative.parse_narrative(
                        raw,
                        qc_bundle,
                        expected_fingerprint=fact_fingerprint,
                        expected_prompt_version=prompt_version,
                    ).model_dump()
                except manager_narrative.NarrativeQCError as exc:
                    status = 'qc_failed'
                    violations = list(exc.violations)
                    dump(status)
                    if attempt >= manager_narrative_revision.MAX_QC_ATTEMPTS:
                        raise
                    user_content = manager_narrative_revision.build_revision_content(user_content, raw, violations)
                    continue
                status = 'ok'
                violations = None
                dump(status)
                return payload
    except llm_response.EmptyLLMResponseError as exc:
        status = 'empty_response'
        error = str(exc)
        raise
    except SBException as exc:
        status = 'llm_error'
        error = f'{type(exc).__name__}: {exc.message}'
        if exc.message == SERVICE_UNAVAILABLE_MESSAGE:
            # 可用性故障引导换源；配额/权益等业务规则异常原样透传，不误导用户换模型
            exc.message = f'{exc.message}。{LLM_SOURCE_HINT}'
        raise
    except Exception as exc:  # noqa: BLE001 - 诊断后再原样上抛，由调用方处置
        status = 'llm_error'
        error = f'{type(exc).__name__}: {exc}'
        raise
    finally:
        if dumped_attempt != attempt:
            dump(status)
