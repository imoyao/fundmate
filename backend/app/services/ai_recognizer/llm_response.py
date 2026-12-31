# -*- coding: utf-8 -*-
"""LLM 响应正文校验：把「上游空返回」与「模型输出不合规」分开。

WHY：上游 HTTP 200 + usage 完整、但 ``choices[0].message.content`` 为 ``None``
或纯空白时，若直接把空正文交给下游 JSON 解析，会被误报成「输出里找不到 JSON
对象」——把供应商可用性故障伪装成模型内容违规，既误导用户，也让本该退回的
配额被白扣一次（2026-12-31 task=76 实测）。

同时承接 ``[llm.call] ok / empty`` 日志判定：``llm.py`` 在冻结体量基线上，
判空分支不能堆在调用点，职责统一下沉到本模块。
"""

import time
from typing import Optional

from loguru import logger


class EmptyLLMResponseError(RuntimeError):
    """上游返回成功状态，但正文为空 / None。"""


def require_content(content: object) -> str:
    """非空正文原样返回；空 / None / 纯空白抛 :class:`EmptyLLMResponseError`。"""
    if content is None or not str(content).strip():
        raise EmptyLLMResponseError('AI 服务返回了空正文，请稍后重试')
    return content


def log_call_outcome(
    text: object,
    attempt: int,
    model: str,
    tokens: int,
    cached: int,
    finish_reason: Optional[str],
    started: float,
) -> None:
    """统一记录单次非流式调用结果；空正文打 warning，绝不冒充 ok。"""
    elapsed = time.monotonic() - started
    if text is None or not str(text).strip():
        logger.warning(
            '[llm.call] empty attempt={} model={} tokens={} cached={} finish_reason={} elapsed={:.2f}s',
            attempt,
            model,
            tokens,
            cached,
            finish_reason,
            elapsed,
        )
    else:
        logger.info(
            '[llm.call] ok attempt={} model={} tokens={} cached={} elapsed={:.2f}s',
            attempt,
            model,
            tokens,
            cached,
            elapsed,
        )


__all__ = ['EmptyLLMResponseError', 'log_call_outcome', 'require_content']
