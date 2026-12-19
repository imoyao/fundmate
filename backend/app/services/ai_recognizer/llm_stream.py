# -*- coding: utf-8 -*-
"""上游流式调用（ARK OpenAI 兼容的 ``stream=true``）。

为什么单独一个模块：``llm.py`` 的 ``call_llm`` 已到 services 体量基线的 max_func
上限（120 行），而流式是**另一种传输形态**——增量回调、自己的解码坑。塞进
call_llm 会顶破基线，而这里的逻辑与 call_llm 的非流式路径只有「发请求 → 取文本」
这一步相同。

协议形状（2026-12-01 实测，doubao-seed-2-1-lite-260915）：
- 响应 ``200`` + ``Content-Type: text/event-stream``，**没有 charset** ⇒ requests
  按 ISO-8859-1 解码，中文必乱码。本模块**自己按 UTF-8 解码**（见 ``_consume``），
  绝不用 ``iter_lines(decode_unicode=True)``。
- 每行 ``data: {json}``；正文增量在 ``choices[0].delta.content``。开思考时先来
  ``choices[0].delta.reasoning_content``——**默认丢弃**（思考内容不是答案）；
  叙事轮需要展示思考时由 ``reasoning_sink`` 接管（见下 #3518）。
- 终态两帧：``finish_reason`` 帧 + ``data: [DONE]``。
- **token 账在最后一帧**：必须显式传 ``stream_options: {include_usage: true}``，
  否则整条流没有 usage，账本会记 0 token（#1736 S4 的 trace 随之失真）。

与 call_llm 的返回契约一致：都返回**完整正文**（流式只是多了一个增量回调），
所以调用方可以只用流式接口而不必改上层逻辑。

失败处置（分类 / 退避 / 取消检查）复用 ``llm_retry``——流式与非流式共用同一套
判定，只有**「吐过字就不再重试」**这一条是流式独有（见 ``abort_retry``）。
"""

import json
import threading
import time
from contextlib import contextmanager
from typing import Callable, Dict, List, Optional, Tuple

import requests
from loguru import logger

from app.core.exceptions import ErrorCode, SBException
from app.services.ai_recognizer import llm, llm_providers, retry_policy, usage_stats
from app.services.ai_recognizer.llm_retry import LLMAborted, RetryExhausted, run_with_retry

# SSE 行前缀与终态哨兵（OpenAI 兼容协议）
_DATA_PREFIX = 'data:'
_DONE = '[DONE]'

# 思考增量的**旁路出口**（#3518）。为什么不是 call_llm 的参数：
# ``llm.py`` 冻结在 211 行（``scripts/guard_service_size.py`` 的 BASELINE，只减不增），
# 加一个形参就破基线；而 reasoning 只有叙事轮要展示，不值得为它拓宽公共签名。
# 用线程局部而非模块全局：``chat_stream`` 每轮一个工作线程、线程内模型调用串行，
# 作用域由 ``reasoning_sink`` 的 with 块兜住，异常路径也能还原。
_REASONING = threading.local()


@contextmanager
def reasoning_sink(callback: Optional[Callable[[str], None]]):
    """在 with 块内接管思考增量（``None`` = 丢弃，回到默认行为）。

    嵌套时按栈语义还原上一个回调——叙事轮外面若还有更外层的观察者，不会被吃掉。
    """
    previous = getattr(_REASONING, 'callback', None)
    _REASONING.callback = callback
    try:
        yield
    finally:
        _REASONING.callback = previous


def _reasoning_callback() -> Optional[Callable[[str], None]]:
    return getattr(_REASONING, 'callback', None)


def _decode_line(raw) -> str:
    """把一行原始 bytes 解成文本。

    **必须自己按 UTF-8 解码**：``text/event-stream`` 不带 charset，requests 会退回
    ISO-8859-1，中文全变乱码（2026-11-17 与 2026-12-01 两次实测同一坑）。
    ``errors='replace'`` 而不是抛异常——单行坏字节不该让整轮对话失败。
    """
    if isinstance(raw, bytes):
        return raw.decode('utf-8', 'replace')
    return str(raw)


def _consume(
    resp,
    *,
    on_delta: Optional[Callable[[str], None]],
    should_abort: Optional[Callable[[], bool]],
    usage_sink: Optional[dict],
    usage_out: Optional[Dict[str, int]] = None,
    charge: str = 'system',
) -> Tuple[str, bool]:
    """读完整个流：返回 (完整正文, 是否已经吐过字)。

    「是否吐过字」决定失败后**能不能重试**：已经推给用户的内容无法撤回，
    重试从头再来会让用户看到同一段话两遍（见 stream_text 的重试裁决）。
    挂了 ``reasoning_sink`` 时，**已外发的思考也算吐过字**（同一段思考同样撤不回）。

    ``usage_out``：**本次尝试**的 token 明细。与 ``usage_sink`` 分工——sink 是
    「本轮全部调用累计」（给 trace），槽是「这一次」（给 ``[llm.stream]`` 日志）；
    拿 sink 反推单次用量只能靠减法，而叙事轮之后的每次调用都会污染差值。
    上游 usage 也可能分多帧到（个别厂商每帧都带累计值），故累加而非取最后一帧。
    """
    parts: List[str] = []
    emitted = False
    for raw in resp.iter_lines(decode_unicode=False):
        # 取消检查点：流式读循环里每行查一次——已发出的那次请求仍不可中断
        # （边界同 call_llm），但「下一个 chunk 到来时」就能收尾，不必等整流跑完。
        if should_abort is not None and should_abort():
            raise LLMAborted('流式读取中收到取消信号')
        if not raw:
            continue
        line = _decode_line(raw).strip()
        if not line.startswith(_DATA_PREFIX):
            continue
        data = line[len(_DATA_PREFIX) :].strip()
        if data == _DONE:
            break
        try:
            obj = json.loads(data)
        except ValueError:
            continue  # 心跳 / 注释行 / 非 JSON 垃圾：跳过，不让整流崩掉
        usage = obj.get('usage')
        if usage:
            total, cached = usage_stats.record(usage, usage_sink, charge=charge)
            if usage_out is not None:
                usage_out['tokens'] = usage_out.get('tokens', 0) + total
                usage_out['cached'] = usage_out.get('cached', 0) + cached
        for choice in obj.get('choices') or []:
            delta = choice.get('delta') or {}
            # 思考增量（#3518）：默认丢弃；叙事轮挂了 sink 才外发。
            # 外发过就计「吐过字」——否则断流重试会让用户看到同一段思考两遍。
            # 没有 sink 时思考不落地，不该因此放弃重试（决策轮仍按原口径退避）。
            reasoning = delta.get('reasoning_content')
            sink = _reasoning_callback() if reasoning else None
            if reasoning and sink is not None:
                emitted = True
                sink(reasoning)
            piece = delta.get('content')
            if not piece:
                continue
            parts.append(piece)
            emitted = True
            if on_delta is not None:
                on_delta(piece)
    return ''.join(parts), emitted


def stream_text(
    payload: Dict,
    *,
    timeout: Optional[int] = None,
    model: Optional[str] = None,
    on_delta: Optional[Callable[[str], None]] = None,
    should_abort: Optional[Callable[[], bool]] = None,
    usage_sink: Optional[dict] = None,
    spec: Optional[llm_providers.ProviderSpec] = None,
    retries: Optional[int] = None,
    allow_backup: bool = True,
) -> str:
    """以流式方式调用上游，返回完整正文（同 call_llm 的返回契约）。

    Args:
        payload: 已构造好的请求体（model / messages / temperature / thinking），
            本函数只补 ``stream`` 与 ``stream_options``——**不重复构造**，
            否则两边字段会漂移（比如 thinking 忘了传）。
        timeout: 单次读超时（缺省 ARK_TIMEOUT）。流式下它是「两个 chunk 之间的
            间隔上限」而非整轮上限，故可以沿用同一个值。
        on_delta: 增量回调，每收到一段正文调一次。
        should_abort: 取消谓词（无参返回 bool）；命中即抛 LLMAborted。
        usage_sink: token 汇出槽（#1736 S4 trace），口径同 call_llm。

    重试裁决（与 call_llm 的唯一差别，也是这里最要紧的一条）：
    **一旦吐过字就不重试**——已经推给用户的内容撤不回来，重试从头再来会让
    用户看到同一段话两遍。尚未吐字（连接失败 / 首帧前 5xx）仍按 call_llm 的
    分类退避重试（由 llm_retry.run_with_retry 统一处理）。
    """
    api_key = spec.api_key if spec else llm.ARK_API_KEY
    endpoint = spec.endpoint if spec else llm.ARK_ENDPOINT
    if not api_key:
        raise SBException(
            code=ErrorCode.OCR_SERVICE_UNAVAILABLE.code,
            message='服务端未配置 ARK_API_KEY，AI 识别功能暂不可用',
            status_code=ErrorCode.OCR_SERVICE_UNAVAILABLE.http_status,
        )
    body = {**payload, 'stream': True, 'stream_options': {'include_usage': True}}
    timeout = timeout or llm.ARK_TIMEOUT
    request_headers = (
        llm_providers.headers(spec)
        if spec
        else {'Authorization': f'Bearer {api_key}', 'Content-Type': 'application/json'}
    )
    charge = spec.charge if spec else 'system'
    state = {'emitted': False, 'attempt': 0, 'resp': None}

    def _attempt(_index: int) -> Tuple[str, Optional[requests.Response]]:
        state['attempt'] += 1
        started = time.monotonic()
        resp = requests.post(
            endpoint,
            headers=request_headers,
            json=body,
            timeout=timeout,
            stream=True,
        )
        state['resp'] = resp
        resp.raise_for_status()
        # 本次尝试的 token 明细：必须单独一个槽，不能用 usage_sink——
        # 后者的口径是「本轮全部调用累计」，拿它反推单次用量只能靠减法，
        # 而叙事轮之后的每次调用都会把差值污染（#3430 结论：命中率此前只能估算）。
        # 重试时新建（每次尝试独立成账），打行在 _attempt 内、失败不产出。
        usage_out: Dict[str, int] = {}
        text, emitted = _consume(
            resp,
            on_delta=on_delta,
            should_abort=should_abort,
            usage_sink=usage_sink,
            usage_out=usage_out,
            charge=charge,
        )
        state['emitted'] = emitted
        logger.info(
            '[llm.stream] ok attempt={} model={} tokens={} cached={} elapsed={:.2f}s',
            state['attempt'],
            model or body.get('model'),
            usage_out.get('tokens', 0),
            usage_out.get('cached', 0),
            time.monotonic() - started,
        )
        return text, resp

    def _no_retry_after_emit(_err: Exception) -> bool:
        """已经吐过字就不许重试（重试会让用户看到同一段话两遍）。"""
        return state['emitted']

    try:
        return run_with_retry(
            _attempt,
            retries=llm.ARK_RETRIES if retries is None else retries,
            should_abort=should_abort,
            tag='llm.stream',
            abort_retry=_no_retry_after_emit,
        )
    except RetryExhausted as e:
        if allow_backup and spec is not None and not state['emitted']:
            from app.services.ai_recognizer import llm_backup

            backup = llm_backup.try_stream_backup(
                payload,
                spec=spec,
                on_delta=on_delta,
                timeout=timeout,
                usage_sink=usage_sink,
                should_abort=should_abort,
            )
            if backup is not None:
                return backup
        raise SBException(
            code=ErrorCode.OCR_SERVICE_UNAVAILABLE.code,
            message=retry_policy.failure_message(e.reason),  # 额度类换话术，错误码不变
            status_code=ErrorCode.OCR_SERVICE_UNAVAILABLE.http_status,
        ) from e.last_err
    finally:
        # 流连接必须显式释放：流式响应不读完时连接会一直挂着（gunicorn 下累积成泄漏）。
        resp = state['resp']
        if resp is not None:
            resp.close()
