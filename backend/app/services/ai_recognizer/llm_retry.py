# -*- coding: utf-8 -*-
"""LLM 调用的**失败处置**（分类 / 退避 / 重试循环）。

为什么单独成模块（2026-12-01，D144 块级 SSE）：
- **体量**：`llm.call_llm` 的最长函数已到 services 体量基线的 max_func 上限
  （120 行，见 ``scripts/guard_service_size.py``）。守卫自己的建议是「先把重试 /
  退避整段下沉成独立函数，别继续往这个函数里塞」——本模块就是那次下沉。
- **单一判定源**：非流式（``llm.call_llm``）与流式（``llm.stream``）两条路径
  **共用同一套**失败分类与退避口径。429 分两类（额度 / 限流）的判据一旦各写
  一份，必然漂移——历史上就漂移过一次（探针判额度耗尽、运行时还在白重试）。
- **不碰 HTTP 与业务**：发请求、token 记账、解析响应体仍在 ``llm.py``（那里才有
  记账口径）；本模块只回答「这次失败之后怎么办」。

口径（唯一）：
- **可重试**：5xx / 超时 / 连接失败 / 响应体异常 / 限流类 429；
- **立即终止**：其余 4xx（401 key 错、400 参数错、422 schema 错…）与
  **额度 / 模型限额类 429**（``SetLimitExceeded`` / ``QuotaExceeded``）——重试
  不可能让坏请求变好，只白白拖长失败路径、烧真金白银的 token；
- **取消不是失败**：命中取消谓词抛 ``LLMAborted``，由调用方按「用户主动停止」
  收尾，不落 503。
"""

import time
from typing import Callable, Optional, Tuple

import requests
from loguru import logger

from app.services.ai_recognizer import retry_policy


class LLMAborted(Exception):
    """调用被协作式取消中断——**不是失败，也不该报 503**。

    由调用方的 ``should_abort`` 谓词触发：发起请求前、以及可重试失败后的
    退避等待中各查一次取消信号，命中即抛本异常。把用户的「停止」翻译成一次
    服务端故障（用户会看到「AI 服务暂时繁忙」）是错的——取消是用户的主动动作，
    账本侧记一笔 cancelled 即可（见 agent_loop 的检查点）。
    """


def classify_failure(err: Exception) -> Tuple[bool, str]:
    """把失败分为「可重试」与「立即终止」，返回 (是否可重试, 原因标签)。

    - 429 分两类（判定见 ``retry_policy.retry_decision``）：额度/模型限额 → 立即终止，
      限流与未知类 → 可重试；
    - 5xx / 超时 / 连接失败 / 响应体异常 → 可重试（瞬态，等一等可能变好）；
    - 其余 4xx → 立即终止（客户端错误，重试不可能让坏请求变好）。

    顺序敏感：HTTPError 也是 RequestException，requests 的 JSONDecodeError 也是
    ValueError，先特后泛才能贴对标签（否则坏 JSON 会被误标成 network）。
    """
    if isinstance(err, requests.HTTPError):
        status = getattr(err.response, 'status_code', None)
        if status is None:
            return True, 'http-unknown'  # 理论上 raise_for_status 必带 response，兜底按瞬态处理
        if status == 429:
            return retry_policy.retry_decision(err.response)
        if status >= 500:
            return True, f'http={status}'
        return False, f'http={status}'  # 其余 4xx/3xx：立即终止
    if isinstance(err, (requests.Timeout, requests.ConnectionError)):
        return True, 'network'
    if isinstance(err, (ValueError, KeyError, IndexError, TypeError)):
        return True, 'bad-body'  # 坏 JSON / choices 缺失等响应体异常
    if isinstance(err, requests.RequestException):
        return True, 'network'
    return False, 'unexpected'


def sleep_unless_aborted(delay: float, should_abort: Optional[Callable[[], bool]]) -> None:
    """退避等待，但每 0.1s 查一次取消信号——命中即抛 LLMAborted（不再等满）。

    为什么等待必须可中断：一次可重试失败后的退避是指数退避（1.5 / 3 / 6…秒），
    用户在这段时间点「停止」，若照睡满再发一次请求，等于取消完全没生效——而且
    那一次重试是要真金白银的（一次决策调用可能几千 token）。

    **没传取消谓词时逐字保持旧行为**（一次 ``time.sleep(delay)``）：既有单测
    （test_llm_backoff）钉的正是「退避序列 [1.5, 3.0]」这个形态，碎睡会打碎它；
    切片只服务于「传了谓词、需要在等待中随时叫醒」的路径。
    """
    if should_abort is None:
        time.sleep(delay)
        return
    deadline = time.monotonic() + max(0.0, delay)
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        if should_abort():
            raise LLMAborted('退避等待中收到取消信号')
        time.sleep(min(0.1, remaining))


class RetryExhausted(Exception):
    """重试耗尽 / 立即终止的统一信号（由调用方转成对外错误信封）。

    为什么不让本模块直接抛 503：对外话术（额度类说「额度已用尽」、瞬态类说
    「稍后重试」）与错误码归 ``llm`` 层管，本模块只负责「失败原因标签」。

    :param reason: 失败原因标签（``classify_failure`` 的第二项），决定对外话术；
    :param last_err: 最近一次异常（排障用）。
    """

    def __init__(self, reason: str, last_err: Optional[BaseException] = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.last_err = last_err


def run_with_retry(
    attempt: Callable[[int], Tuple[object, object]],
    *,
    retries: int,
    should_abort: Optional[Callable[[], bool]] = None,
    tag: str = 'llm.call',
    abort_retry: Optional[Callable[[Exception], bool]] = None,
) -> object:
    """执行一次尝试并按分类退避重试，返回 attempt 的第一个返回值。

    :param attempt: 接收尝试序号（从 0 计），返回 ``(值, 响应对象)``；失败时抛异常。
        响应对象用于读 429 的 Retry-After 头（``backoff_seconds``）。
    :param retries: 额外重试次数（0 = 不重试）。
    :param should_abort: 取消谓词（无参返回 bool）；命中即抛 ``LLMAborted``。
    :param tag: 日志前缀（``[llm.call]`` / ``[llm.stream]``）。
    :param abort_retry: 额外闸门——返回 True 时**即便**本次失败可重试也不重试
        （流式路径用：已经吐过字就不能重来，否则用户会看到同一段话两遍）。

    失败穷尽时抛 :class:`RetryExhausted`（带原因标签），成功时返回 attempt 的值。
    """
    attempts = retries + 1
    last_err: Optional[BaseException] = None
    made = 0  # 实际发出的请求数（fail-fast 时可能 < attempts，日志别报虚数）
    fail_reason = ''  # 最近一次失败的原因标签：决定收尾话术（额度类不能说「稍后重试」）
    for index in range(attempts):
        # 取消检查点①：发起请求前——用户已点停止就别再花钱（这是最贵的一处）
        if should_abort is not None and should_abort():
            raise LLMAborted('发起请求前收到取消信号')
        made = index + 1
        try:
            value, resp = attempt(index)
            return value
        except LLMAborted:
            raise  # 取消不是失败：不分类、不重试、不落 503
        except Exception as e:  # noqa: BLE001  收全再分类：分类表见 classify_failure
            last_err = e
            retryable, fail_reason = classify_failure(e)
            if not retryable:
                logger.error('[{}] fail-fast attempt={} reason={} err={}', tag, made, fail_reason, e)
                break
            if abort_retry is not None and abort_retry(e):
                logger.error('[{}] fail-no-retry attempt={} reason={} err={}', tag, made, fail_reason, e)
                break
            if index < retries:
                delay = retry_policy.backoff_seconds(index, getattr(e, 'response', None))
                logger.warning(
                    '[{}] retry attempt={}/{} reason={} backoff={:.2f}s err={}',
                    tag,
                    made,
                    retries,
                    fail_reason,
                    delay,
                    e,
                )
                # 取消检查点②：退避等待中——睡满再发一次，等于取消没生效
                sleep_unless_aborted(delay, should_abort)
    logger.error('[{}] fail attempts={} last_err={}', tag, made, last_err)
    raise RetryExhausted(fail_reason, last_err)
