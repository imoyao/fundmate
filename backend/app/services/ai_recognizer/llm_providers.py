# -*- coding: utf-8 -*-
# File : llm_providers.py
"""LLM provider 适配层：把「上游是谁」收进一处，``llm`` 只管发请求。

回答什么问题
------------
生产要支持「用户输入自己的 key 驱动 agent」（不能默认用系统的），以及
系统档从 429 停摆的 ``glm-5-2`` 切到 DeepSeek。差异以官方文档为准，
能力矩阵最后一次校准 2026-12-18（旧结论 2026-12-02 已过期）：

1. **缓存字段名**：方舟 ``prompt_tokens_details.cached_tokens``、DeepSeek 原生 ``prompt_cache_hit_tokens``——已由 ``usage_stats`` 归一。
2. **能力矩阵**：图片输入只有 ARK 有（OCR 档硬约束）；``thinking`` 两家都支持——DeepSeek 旧别名 ``deepseek-chat`` 静默忽略，2026-07 起官方模型名为 ``deepseek-flash`` 且**缺省即开思考**，故未带参数时本层显式补 ``disabled``，保证「用户没点深度思考＝关」不被上游默认值反转。
3. **错误归类**：429 ``SetLimitExceeded``（模型级封顶，方舟）、401 ``authentication_error``（key 无效，**message 回显 key 后 4 位**——日志层脱敏属用户 key 里程碑，本层只归类）、402（余额不足）、400 ``invalid_request_error``（模型名不对，并列出可用模型）。

路由规则
--------
``route`` 只按「档位」分流：图片档 / 显式模型永远 ARK（图片硬约束），
纯文本作用域（OCR 文本识别 / 摘要）允许读用户选定覆盖；
agent 档读 ``AGENT_LLM_PROVIDER``（默认 ``ark`` 保持现网行为不变），
``deepseek`` 且 ``DEEPSEEK_CHAT_API_KEY`` 就绪才切换——**配置了却缺 key 直接抛错**，
静默回落到已知 429 停摆的 ARK 等于把故障藏起来（fail-loud，不 fail-open）。

职责边界
--------
本模块不 import ``llm``（llm 单向 import 本模块，避免环）；ARK 的常量与
monkeypatch 语义留在 ``llm``——``route`` 接收现成的 ark spec，测试打桩
``llm_mod.ARK_API_KEY`` 的既有用例不受影响。
"""

from dataclasses import dataclass
from typing import Optional, Tuple

from app.core.exceptions import ErrorCode, SBException

DEEPSEEK_ENDPOINT = 'https://api.deepseek.com/chat/completions'


@dataclass(frozen=True)
class ProviderSpec:
    """一次调用所需的上游全部信息；``llm`` 拿到它之后不再感知「上游是谁」。

    默认值保持旧调用点（ark_spec/deepseek_spec）零改动：
    - ``extra_headers``：OpenRouter 推荐的来源/标题头；
    - ``supports_response_format``：未知能力默认不传（免 400），ARK/DeepSeek 保持 True；
    - ``is_agent``：仅 agent 档可走备用兜底（OCR 图片硬约束 ARK，不能切纯文本备用）；
    - ``charge``：``system`` 计入全站 token 预算；``free``（OpenRouter 免费）/``user``
      （BYOK）不烧系统预算，只记本轮 trace。
    """

    name: str
    endpoint: str
    api_key: str
    model: str
    strip_thinking: bool  # 能力矩阵裁决：静默忽略才删；支持但默认开时要显式补关
    supports_image: bool
    extra_headers: Tuple[Tuple[str, str], ...] = ()
    supports_response_format: bool = True
    is_agent: bool = False
    charge: str = 'system'


def ark_spec(endpoint: str, api_key: str, default_model: str) -> ProviderSpec:
    return ProviderSpec('ark', endpoint, api_key, default_model, strip_thinking=False, supports_image=True)


def deepseek_spec(api_key: str) -> ProviderSpec:
    import os

    model = os.getenv('DEEPSEEK_AGENT_MODEL', 'deepseek-flash').strip() or 'deepseek-flash'
    return ProviderSpec(
        'deepseek', DEEPSEEK_ENDPOINT, api_key, model, strip_thinking=False, supports_image=False, is_agent=True
    )


def route(
    model: Optional[str],
    agent_default: str,
    ark: ProviderSpec,
) -> Tuple[ProviderSpec, str]:
    """按档位路由并确保 key 就绪（``ensure_ready`` 收进来，调用方一行拿齐）。

    返回 ``(spec, used_model)``。``model`` 为 None = OCR 默认档；等于 ``agent_default``
    = agent 档；其余显式模型按 ARK 直传（历史上只有 ARK 有多档模型）。
    OCR/显式模型永远 ARK 不是实现偷懒：图片输入只有 ARK 支持（能力矩阵硬约束）。
    agent 档配置了 deepseek 却缺 key 直接抛错——静默回落到已知 429 停摆的 ARK
    等于把故障藏起来（fail-loud，不 fail-open）。
    """
    import os

    from app.services.ai_recognizer import llm_selection

    if model is None or model != agent_default:
        # None = 缺省档（图片硬约束 ARK）；显式模型按 ARK 直传。
        # 仅纯文本作用域（OCR 文本识别 / 摘要）允许读用户覆盖，图片档永不走这里。
        if model is None and llm_selection.allow_text_scope():
            override = llm_selection.active_provider()
            if override is not None:
                ensure_ready(override)
                return override, override.model
        ensure_ready(ark)
        return ark, model or ark.model
    override = llm_selection.active_provider()
    if override is not None:
        # 本轮用户选定档（OpenRouter 免费 / 自定义 BYOK）：只覆盖 agent 档，OCR 永不走这里。
        ensure_ready(override)
        return override, override.model
    provider = os.getenv('AGENT_LLM_PROVIDER', 'ark').strip().lower()
    if provider == 'deepseek':
        key = os.getenv('DEEPSEEK_CHAT_API_KEY', '').strip()
        if not key:
            raise SBException(
                code=ErrorCode.OCR_SERVICE_UNAVAILABLE.code,
                message='AGENT_LLM_PROVIDER=deepseek 但未配置 DEEPSEEK_CHAT_API_KEY，agent 决策不可用',
                status_code=ErrorCode.OCR_SERVICE_UNAVAILABLE.http_status,
            )
        spec = deepseek_spec(key)
        ensure_ready(spec)
        return spec, spec.model
    ensure_ready(ark)
    from dataclasses import replace

    return replace(ark, is_agent=True), model or ark.model


def agent_model_name(agent_default: str) -> str:
    """agent 档**将要**使用的模型名（只读配置、不校验 key、不抛错）——用量展示用（#3759）。

    与 ``route`` 的 provider 分流同源（读 ``AGENT_LLM_PROVIDER``）：展示的模型名必须与
    真正打上游的那个一致，否则「运维切了 deepseek、页面还写 glm」——两套模型名比不写更坏。
    与 ``route`` 的唯一差别：**不调 ensure_ready**（缺 key 抛错属于调用的职责，展示不该因
    此炸掉整轮）。
    """
    import os

    provider = os.getenv('AGENT_LLM_PROVIDER', 'ark').strip().lower()
    if provider == 'deepseek':
        return deepseek_spec('').model
    return agent_default


def ensure_ready(spec: ProviderSpec) -> None:
    """key 缺失即抛（fail-loud）；话术按 provider 区分，ARK 保持原文（测试钉着）。"""
    if spec.api_key:
        return
    message = (
        '服务端未配置 ARK_API_KEY，AI 识别功能暂不可用'
        if spec.name == 'ark'
        else f'服务端未配置 {spec.name.upper()} 的 API key，AI 功能暂不可用'
    )
    raise SBException(
        code=ErrorCode.OCR_SERVICE_UNAVAILABLE.code,
        message=message,
        status_code=ErrorCode.OCR_SERVICE_UNAVAILABLE.http_status,
    )


def adapt_payload(payload: dict, spec: ProviderSpec) -> None:
    """按能力矩阵就地裁剪 payload：静默忽略则删，缺省即开则显式补关。"""
    import os

    if spec.strip_thinking:
        payload.pop('thinking', None)
    elif spec.name == 'deepseek' and 'thinking' not in payload:
        payload['thinking'] = {'type': 'disabled'}
    if not spec.supports_response_format:
        payload.pop('response_format', None)
    # 报告长 JSON 需 ~5k completion tokens，上游默认 4096 会截断末尾闭合括号（env 可覆盖/置 0 关闭）
    max_tokens = int(os.getenv('ARK_MAX_TOKENS') or 16384)
    if spec.name == 'ark' and max_tokens > 0:
        payload.setdefault('max_tokens', max_tokens)


def headers(spec: ProviderSpec) -> dict:
    """统一请求头：Bearer + JSON + 上游自定义头（OpenRouter 的来源/标题头）。"""
    out = {'Authorization': f'Bearer {spec.api_key}', 'Content-Type': 'application/json'}
    out.update(dict(spec.extra_headers))
    return out


#: 错误归类 → 用户话术。kind 判定只看状态码 + 上游错误码子串，两家通吃。
USER_MESSAGES = {
    'auth': 'AI 服务鉴权失败：API key 无效或已被删除',
    'balance': 'AI 服务余额不足，请充值后重试',
    'quota': 'AI 服务额度已达上限，请稍后再试',
    'bad_request': 'AI 服务拒绝了请求（模型名或参数不合法）',
    'server': 'AI 服务暂时不可用，请稍后再试',
    'other': 'AI 服务调用失败，请稍后再试',
}


def classify_error(status: int, body_text: str = '') -> str:
    """上游错误 → 归类标签（``USER_MESSAGES`` 的键）。

    429 细分留给 ``retry_policy.classify_429``（那里认得方舟的额度码）；
    本函数只做「用户该看到哪句话」的粗分。
    """
    if status == 401:
        return 'auth'
    if status == 402:
        return 'balance'
    if status == 429:
        return 'quota'
    if status == 400:
        return 'bad_request'
    if status >= 500:
        return 'server'
    return 'other'
