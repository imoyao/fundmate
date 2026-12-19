# -*- coding: utf-8 -*-
# File : llm_backup.py
"""LLM 备用上游：OpenRouter 免费模型（OpenAI 兼容端点）。

两个用途：
1. **系统默认档兜底**：主上游（ARK / DeepSeek）瞬态失败、重试耗尽后，仅对
   agent 纯文本档切到 ``OPENROUTER_MODEL``；OCR/图片不兜底（硬约束 ARK），
   用户选定档（免费列表 / BYOK）**绝不**静默回落系统 Key（fail-loud）。
2. **用户可选免费档的调用实现**：``llm_providers.route`` 在绑定覆盖 spec 后
   直接走通用路径；本模块只保留兜底与直调辅助。

开关：``LLM_BACKUP_ENABLED=1`` 且 ``OPENROUTER_API_KEY``、``OPENROUTER_MODEL``
都就绪时才兜底；缺一不可，否则主上游失败后直接按原话术抛 503，现网行为零变化。
"""

import time
from typing import Callable, Optional, Tuple

import requests
from loguru import logger

from app.core.exceptions import ErrorCode, SBException
from app.services.ai_recognizer import (
    llm_openrouter,
    llm_providers,
    llm_retry,
    llm_selection,
    retry_policy,
    usage_stats,
)

# 兼容旧导入面（既有测试 / 外部脚本可能引用这些常量）
OPENROUTER_ENDPOINT = llm_openrouter.endpoint()
BACKUP_RETRIES = 0


def openrouter_spec() -> llm_providers.ProviderSpec:
    """构造 OpenRouter 兜底 spec（thinking 不发，未知模型默认不带 response_format）。"""
    return llm_openrouter.openrouter_spec(charge='free')


def is_enabled() -> bool:
    return llm_openrouter.backup_enabled()


def _backup_headers(spec: llm_providers.ProviderSpec) -> dict:
    return llm_providers.headers(spec)


def _backup_payload(payload: dict, spec: llm_providers.ProviderSpec) -> dict:
    out = {**payload, 'model': spec.model}
    llm_providers.adapt_payload(out, spec)
    return out


def _eligible(spec: Optional[llm_providers.ProviderSpec]) -> bool:
    """兜底条件：agent 档 + 系统默认档（无用户覆盖）+ 备用就绪。"""
    if spec is None or not spec.is_agent or spec.name == 'openrouter' or spec.charge != 'system':
        return False
    if llm_selection.active_provider() is not None:
        return False
    return is_enabled()


def call_openrouter(
    payload: dict,
    *,
    timeout: int,
    usage_sink: Optional[dict],
    should_abort: Optional[Callable[[], bool]],
    spec: llm_providers.ProviderSpec,
    on_delta: Optional[Callable[[str], None]] = None,
) -> str:
    """向 OpenRouter 发一次请求，返回完整正文；失败抛 SBException(503)。

    复用 ``run_with_retry(retries=0)``：备用本身就是兜底，不再重试。
    传了 ``on_delta`` 时走上游流式（复用 llm_stream 的 SSE 解析与 UTF-8 解码）。
    """
    body = _backup_payload(payload, spec)
    if on_delta is not None:
        return _call_stream(
            body, timeout=timeout, usage_sink=usage_sink, should_abort=should_abort, spec=spec, on_delta=on_delta
        )

    def _attempt(_index: int) -> Tuple[str, Optional[requests.Response]]:
        started = time.monotonic()
        resp = requests.post(
            spec.endpoint,
            headers=_backup_headers(spec),
            json=body,
            timeout=timeout,
        )
        resp.raise_for_status()
        data = resp.json()
        tokens, _cached = usage_stats.record(data.get('usage') or {}, usage_sink, charge=spec.charge)
        logger.info(
            '[llm.backup] ok model={} tokens={} elapsed={:.2f}s', spec.model, tokens, time.monotonic() - started
        )
        return data['choices'][0]['message']['content'], resp

    try:
        return llm_retry.run_with_retry(
            _attempt,
            retries=BACKUP_RETRIES,
            should_abort=should_abort,
            tag='llm.backup',
        )
    except llm_retry.RetryExhausted as e:
        raise SBException(
            code=ErrorCode.OCR_SERVICE_UNAVAILABLE.code,
            message=f'备用 OpenRouter 也不可用（{e.reason}）；{retry_policy.failure_message(e.reason)}',
            status_code=ErrorCode.OCR_SERVICE_UNAVAILABLE.http_status,
        ) from e.last_err


def _call_stream(
    body: dict,
    *,
    timeout: int,
    usage_sink: Optional[dict],
    should_abort: Optional[Callable[[], bool]],
    spec: llm_providers.ProviderSpec,
    on_delta: Callable[[str], None],
) -> str:
    """备用流式调用：复用 llm_stream 的读取/重试机制，但显式 charge=free。"""
    from app.services.ai_recognizer import llm_stream

    return llm_stream.stream_text(
        {**body},
        timeout=timeout,
        model=spec.model,
        on_delta=on_delta,
        should_abort=should_abort,
        usage_sink=usage_sink,
        spec=spec,
        retries=BACKUP_RETRIES,
        allow_backup=False,
    )


def handle_non_stream_failure(
    payload: dict,
    *,
    spec: llm_providers.ProviderSpec,
    err: llm_retry.RetryExhausted,
    timeout: int,
    usage_sink: Optional[dict],
    should_abort: Optional[Callable[[], bool]],
) -> str:
    """非流式主上游失败后的出口：可兜底就调备用，否则按原话术抛 503。

    切换前先 adapt_payload（thinking / response_format 按备用能力裁剪），
    避免把 ARK 专属参数原样带给免费模型导致 400。
    """
    if _eligible(spec):
        if should_abort is not None and should_abort():
            raise llm_retry.LLMAborted('备用切换前收到取消信号')
        logger.warning(
            '[llm.backup] primary failed reason={} model={}, falling back to openrouter', err.reason, spec.model
        )
        return call_openrouter(
            payload,
            timeout=timeout,
            usage_sink=usage_sink,
            should_abort=should_abort,
            spec=openrouter_spec(),
        )
    raise SBException(
        code=ErrorCode.OCR_SERVICE_UNAVAILABLE.code,
        message=retry_policy.failure_message(err.reason),  # 额度类换话术，错误码不变
        status_code=ErrorCode.OCR_SERVICE_UNAVAILABLE.http_status,
    ) from err.last_err


def try_stream_backup(
    payload: dict,
    *,
    spec: llm_providers.ProviderSpec,
    on_delta: Optional[Callable[[str], None]],
    timeout: int,
    usage_sink: Optional[dict],
    should_abort: Optional[Callable[[], bool]],
) -> Optional[str]:
    """流式主上游失败后的备用出口：不满足条件返回 None（由调用方抛原错误）。"""
    if not _eligible(spec):
        return None
    if should_abort is not None and should_abort():
        raise llm_retry.LLMAborted('备用切换前收到取消信号')
    logger.warning('[llm.backup] primary stream failed model={}, falling back to openrouter', spec.model)
    return call_openrouter(
        payload,
        timeout=timeout,
        usage_sink=usage_sink,
        should_abort=should_abort,
        spec=openrouter_spec(),
        on_delta=on_delta,
    )
