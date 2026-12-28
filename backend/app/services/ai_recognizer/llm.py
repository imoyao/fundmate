# -*- coding: utf-8 -*-
# Author : imoyao
# Date : 2026/8/13
# File : llm.py
"""AI 识别域 LLM 调用层：火山方舟 OpenAI 兼容端点（doubao 全模态）。

从旧 `ocr_service.py` 的 `_call_ark` 迁出并泛化（P1 抽象）：
- 系统 prompt 改为按场景传入（自选 / 持仓识别各不相同）；
- 超时/token 记账逻辑原样保留；重试升级为**分类退避**（#1121 S1-C）：
  429/5xx/超时/响应体异常才重试，其余 4xx（401 key 错、400 参数错、
  422 schema 错…）立即终止——重试不可能让坏请求变好，只白白拖长失败路径；
  429 再分一层（2026-11-18）：额度/模型限额（`SetLimitExceeded`/`QuotaExceeded`）
  同样立即终止，只有限流类才退避——判据与话术见 `retry_policy`；
- 成功与失败都打 `[llm.call]` 结构化日志行，排障按 tag 过滤；
- 技术决策见 explore-watchlist-enhancement-2026-08-12.md §6。
"""

import os
import time
from typing import Callable, List, Optional, Tuple

import requests
from dotenv import load_dotenv
from loguru import logger

from app.services.ai_recognizer import llm_backup, llm_providers, llm_retry, retry_policy, usage_stats  # noqa: F401

# LLMAborted 是**兼容导出**（定义已下沉到 llm_retry）：agent_loop 的 `except llm.LLMAborted`
# 与既有测试都从本模块取它，搬家会让这些引用点散落到两个模块里。
from app.services.ai_recognizer.llm_retry import LLMAborted, RetryExhausted, run_with_retry  # noqa: F401

# 失败处置（分类 / 退避 / 重试循环）已下沉到 llm_retry（2026-12-01 D144）：
# call_llm 的最长函数已到 services 体量基线的 max_func 上限（120 行），
# 而「失败之后怎么办」是横切职责——流式与非流式两条路径共用同一套判定。
# 下面两个别名保留给既有引用方（retry_policy 文档 / llm_stream / 探针脚本）。
_classify_failure = llm_retry.classify_failure  # noqa: F401
_sleep_unless_aborted = llm_retry.sleep_unless_aborted  # noqa: F401

load_dotenv()  # 独立脚本直接 import 时也能读到 .env（main.py 已 load 则幂等）

# ── 环境配置 ──
ARK_ENDPOINT = 'https://ark.cn-beijing.volces.com/api/v3/chat/completions'
ARK_API_KEY = os.getenv('ARK_API_KEY', '')
# OCR / 结构化识别档（默认档）：必须**支持图片输入**，故保留 doubao 视觉模型。
# 2026-10-25 起缺省换 2-1-lite：原 2-0-mini 实测 429 SetLimitExceeded（账号用量上限暂停），
# 报错文案指向方舟控制台「安全体验模式」，不是 key 失效。
# ⚠️ 换成纯文本模型（如 deepseek 系）会让图片识别直接 400，OCR 请勿走这一档。
ARK_MODEL = os.getenv('ARK_MODEL', 'doubao-seed-2-1-lite-260915')
# OCR 档的深度思考开关：'disabled' / 'enabled' / 'none'（none = 不传该参数）。
# 实测（2026-10-25，2-1-lite 识一张 260x80 的代码图）：
#   默认（不传，服务端开思考）→ 112.2s / 9002 token，且漏识别一个代码；
#   thinking=disabled          →   5.9s / 1367 token，三个代码全对。
# 不关思考会超过 ARK_TIMEOUT(60s) 直接 ReadTimeout→503，故默认 disabled；
# 若换回不支持该参数的模型（如 doubao-seed-2-0 系）置 none。
ARK_OCR_THINKING = os.getenv('ARK_OCR_THINKING', 'disabled').strip().lower()
# 账本精灵（对话 Agent）档：与 OCR 解耦（2026-11-17 起 glm-5-2-260617，纯文本推理系）；
# 旧 deepseek-v4-1-flash-economy 触发 429 SetLimitExceeded（按模型封顶，非账号级）。
# 思考缺省不传（服务端默认）；实测开思考会推理失控（单次叙事 37k token / 200s+），A/B 见下。
ARK_MODEL_AGENT = os.getenv('ARK_MODEL_AGENT', 'glm-5-2-260617')
# 基金经理研究报告（LM 判断层）专用档：**测试阶段**（2026-12-28）切到 doubao-seed-2-2-turbo-261215。
# 只影响报告叙事生成（manager_narrative_generate.invoke_and_parse），与 OCR 视觉档（ARK_MODEL）、
# 对话 Agent 档（ARK_MODEL_AGENT）解耦；用户 BYOK / 免费档仍优先于此档。
# 回滚：env 置空值（`ARK_MODEL_MANAGER_REPORT=`）即 `or ARK_MODEL` 回落 OCR 档（旧行为），或改回 2-1-lite。
# 实测（2026-12-28）：模型可用；支持 thinking=disabled（reasoning_tokens=0，1.4s 返回合法 JSON）。
ARK_MODEL_MANAGER_REPORT = os.getenv('ARK_MODEL_MANAGER_REPORT', 'doubao-seed-2-2-turbo-261215').strip() or ARK_MODEL
# LLM 单次请求超时（秒）：图片/长文本识别较慢，30s 在数据量大时易 ReadTimeout → 503
ARK_TIMEOUT = int(os.getenv('ARK_TIMEOUT', '60'))
# 可重试类失败（限流/未知类 429、5xx、超时、响应体异常）的最大重试次数（0 = 不重试）
# 注意：额度类 429（SetLimitExceeded 等）不计入重试，见 retry_policy.retry_decision
ARK_RETRIES = int(os.getenv('ARK_RETRIES', '1'))


def call_llm(
    content: List[dict],
    system_prompt: str,
    temperature: float = 0.1,
    timeout: Optional[int] = None,
    response_format: Optional[dict] = None,
    usage_sink: Optional[dict] = None,
    model: Optional[str] = None,
    thinking: Optional[str] = os.getenv('ARK_AGENT_THINKING'),
    should_abort: Optional[Callable[[], bool]] = None,
    on_delta: Optional[Callable[[str], None]] = None,
) -> str:
    """调用火山方舟 OpenAI 兼容端点，返回 choices[0].message.content。

    Args:
        content: 用户消息（文本 / 图片 base64 构成的 OpenAI content 数组）。
        system_prompt: 场景化系统指令（约束输出 JSON schema）。
        temperature / timeout: 覆盖默认值；timeout 缺省用 ARK_TIMEOUT。
        response_format: OpenAI 兼容的响应格式约束（如 {'type': 'json_object'}），
            缺省不传——部分模型/端点不支持该参数，由调用方按需开启。
        usage_sink: 可选 token 汇出槽（#1736 S4 trace）——传 dict 则每次成功调用累加
            {'tokens': int}，供调用方按轮汇总；缺省 None 零影响，重试路径不累加（失败无 usage）。
        model: 覆盖默认档（缺省 ARK_MODEL）。**图片输入必须留在默认档**；
            账本精灵等纯文本对话传 ARK_MODEL_AGENT（见该常量注释）。
        thinking: 深度思考开关，仅取 'enabled' / 'disabled'（其余值不传）。缺省读 ARK_AGENT_THINKING，
            空 = 不传（服务端默认）：实测 glm 开思考会推理失控（37k token / 200s+），关思考 5~17s；
            OCR 链路传 ARK_OCR_THINKING，见该常量注释。
        should_abort: 可选取消谓词（无参返回 bool）。非空时在**每次发起请求前**与
            **退避等待中**检查；命中即抛 LLMAborted（不重试、不报 503）。
            已发出的那一次请求仍不可中断——单次 HTTP 调用发出即占用上游连接，
            能停的是「要不要再发下一次」（见 cancellation 模块的边界说明）。
        on_delta: 可选增量回调（**传了就走流式**）。命中时改用上游 ``stream=true``，
            收到一段正文就调一次回调；**返回契约不变**（仍返回完整正文），故调用方
            不必为流式改上层逻辑。协议形状与两个坑见 ``llm_stream`` 模块注释
            （流式必须显式要 usage；**吐过字后不重试**，否则用户会看到重复内容）。

    兜底设计（用户反馈 503 直报问题）：
    - 超时放宽到 ARK_TIMEOUT（默认 60s，图片/长文本识别慢，30s 易 ReadTimeout）；
    - 可重试失败按 llm_retry.classify_failure 分类退避重试 ARK_RETRIES 次
      （Retry-After 见 retry_policy）；其余 4xx 与 429 里的**额度/模型限额**立即终止
      （重试无解），只有限流才退避；
    - 重试耗尽 / 立即终止都抛 503 由 views 返还配额，但话术分开：额度类说「额度已用尽」，
      瞬态类才说「请稍后重试」；成功打一行 [llm.call] ok，失败打 retry / fail-fast / fail 行。
    """
    ark = llm_providers.ark_spec(ARK_ENDPOINT, ARK_API_KEY, ARK_MODEL)
    spec, used_model = llm_providers.route(model, agent_default=ARK_MODEL_AGENT, ark=ark)
    timeout = timeout or ARK_TIMEOUT
    payload = {
        'model': used_model,
        'messages': [
            {'role': 'system', 'content': system_prompt},
            {'role': 'user', 'content': content},
        ],
        'temperature': temperature,
    }
    if response_format:
        payload['response_format'] = response_format
    if thinking in ('enabled', 'disabled'):
        payload['thinking'] = {'type': thinking}
    # 能力矩阵裁决：DeepSeek 对 thinking 静默忽略（实测 200），不发而不是试错
    llm_providers.adapt_payload(payload, spec)

    # 流式分支：传了增量回调就走上游 stream=true（协议与坑见 llm_stream 模块注释）。
    # 放在 payload 构造之后——流式与非流式**共用同一份 payload**（thinking 等字段
    # 只在这里设一次，两条路径不会漂移）。
    if on_delta is not None:
        from app.services.ai_recognizer import llm_stream  # 局部导入：避免与本模块循环引用

        return llm_stream.stream_text(
            payload,
            timeout=timeout,
            model=used_model,
            on_delta=on_delta,
            should_abort=should_abort,
            usage_sink=usage_sink,
            spec=spec,
        )

    return _post_with_retry(
        payload,
        timeout=timeout,
        model=used_model,
        usage_sink=usage_sink,
        should_abort=should_abort,
        spec=spec,
    )


def _post_with_retry(
    payload: dict,
    *,
    timeout: int,
    model: str,
    usage_sink: Optional[dict],
    should_abort: Optional[Callable[[], bool]],
    spec: llm_providers.ProviderSpec,
) -> str:
    """发一次请求并按分类退避重试（失败处置在 llm_retry，本函数只管「打一次」）。

    分成两层的原因（2026-12-01 D144）：call_llm 的最长函数已达 services 体量
    基线的 max_func 上限（120 行），再往里塞重试逻辑必然顶破基线；把「打一次」
    与「失败之后怎么办」分开后，两条路径（非流式 / 流式）共用同一套分类与退避，
    不会各写一份而漂移。

    费用护栏：成功响应里的 usage 立刻记账（图片输入按 token 计费，见 issue #823）；
    失败路径无 usage，不记账。
    """
    state = {'attempt': 0}

    def _attempt(_index: int) -> Tuple[str, Optional[requests.Response]]:
        state['attempt'] += 1
        started = time.monotonic()
        resp = requests.post(
            spec.endpoint,
            headers=llm_providers.headers(spec),
            json=payload,
            timeout=timeout,
        )
        resp.raise_for_status()
        data = resp.json()
        tokens, cached = usage_stats.record(data.get('usage') or {}, usage_sink, charge=spec.charge)
        text = data['choices'][0]['message']['content']
        logger.info(
            '[llm.call] ok attempt={} model={} tokens={} cached={} elapsed={:.2f}s',
            state['attempt'],
            model,
            tokens,
            cached,
            time.monotonic() - started,
        )
        return text, resp

    try:
        return run_with_retry(
            _attempt,
            retries=ARK_RETRIES,
            should_abort=should_abort,
        )
    except RetryExhausted as e:
        return llm_backup.handle_non_stream_failure(
            payload, spec=spec, err=e, timeout=timeout, usage_sink=usage_sink, should_abort=should_abort
        )
