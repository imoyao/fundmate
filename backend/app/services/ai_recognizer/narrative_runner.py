# -*- coding: utf-8 -*-
"""叙事轮的**模型调用**（流式 / 非流式的唯一出口；D144 块级 SSE）。

为什么从 agent_loop 下沉（2026-12-01）
-------------------------------------
编排层只该管「什么时候叙事、结果怎么落库」；而「怎么拼 prompt、怎么把小节切开、
每一块要不要过护栏」是另一件事。agent_loop 已是 services 层体量基线的重灾区
（见 ``scripts/guard_service_size.py``），继续往里塞只会顶破基线。

两条路径共用同一份 prompt、同一个模型入口
------------------------------------------
- **非流式**（``on_block`` 缺省）：一次性拿全文——行为与本模块落地前完全一致，
  ``POST /api/agent/chat/`` 走的仍是这条；
- **流式**（``on_block`` 给了）：上游 ``stream=true``，增量切小节，**已完整的小节**
  立刻回调出去（结论块先到）。返回的**仍是完整正文**——落库 / trace / 整篇护栏
  走的仍是非流式那一套契约，故两条路径不可能分叉出两套落库口径。

护栏为什么在流式侧也要跑
------------------------
整篇护栏（``safety.filter_output``）在叙事返回**之后**才跑；若流式把未过护栏的
句子先推给用户，护栏就形同虚设（合规事故）。故每个块先过一遍同一套规则再推；
跨块句子在整篇过滤时仍会被兜底，而最终 ``result`` 事件带的是**整篇过滤后**的
权威文本与 blocks，前端以它为准。

与解析侧的关系：切分口径（``【结论】``/``【明细】``/``【风险提示】``）由
``narrative_blocks.SECTION_MARKERS`` 唯一定义，本模块与它共用同一份标记表。
"""

import json
from typing import Callable, List, Optional

from loguru import logger

from app.services.ai_recognizer import (
    agent_prose_labels,
    continuity,
    llm,
    llm_stream,
    narrative_projection,
    narrative_stream,
    plan_executor,
    safety,
    thinking,
    thinking_stream,
)
from app.services.ai_recognizer import narrative_prompt as narrative_prompt_mod

#: 散文口径的**唯一出口**（确定性兜底，见 ``agent_prose_labels`` 模块头）。
#: 叙事正文在两条路径（非流式 / 流式块）都要过它：只在一个出口过滤，另一条就会
#: 先把脏文本推给用户、再被最终 result 覆盖（用户已经看见了）。
humanize_prose = agent_prose_labels.humanize

# 叙事轮的 system prompt 前缀（写数字的地方，L1 铁律由调用方拼进来）
_ROLE = '你是多多贝账本精灵，负责把指标转成通俗总结，不编造数据。\n'


def _data_json(data, tool_name: str) -> str:
    """工具数据 → prompt 里的 JSON 文本（两条兜底都要，缺一会让模型读 null）。

    ① 不可 JSON 序列化 → 回退字符串表示（不崩）；② 数据为空 / None → 用占位符，
    避免把字面 ``null`` 喂进 prompt（数据健壮性）。
    """
    try:
        data_json = json.dumps(data, ensure_ascii=False)
    except TypeError:
        logger.warning('工具返回数据不可 JSON 序列化，叙事回退为字符串表示，name={}', tool_name)
        data_json = str(data)
    if data is None or data_json in ('null', '[]', '{}'):
        logger.warning('工具返回数据为空，叙事提示无可用数据，name={}', tool_name)
        data_json = '（工具未返回数据）'
    return data_json


def build_prompt(
    *,
    user_input: str,
    tool_name: str,
    result: dict,
    data_json: str,
    thinking_param: Optional[str],
    thread: str = '',
    skill_context: str = '',
) -> str:
    """拼叙事 prompt（用户提问 + 上文 + Skill 上下文 + 工具语义 + 数据来源 + 输出契约 + 尾部约束）。

    ``user_input`` 由调用方**先做单侧截断**（agent_loop 侧的 TURN_SIDE_CAP）——
    截断口径属记忆层，与本模块的 prompt 职责分开，两边各管各的。
    ``thread`` 是 ``continuity.thread_block`` 生成的上文块（可空）：只用于承接与
    指代，**不是数据源**——块内已写明「不要复述其中的数字，本轮数字必须来自工具数据」。
    ``skill_context`` 是本轮加载的 Skill L1 流程参考（#3731，可空）：带固定优先级声明，
    只影响「怎么分析」，不提供任何数值。
    """
    # #1718 第二处根因：叙事 prompt 此前**不含用户提问**，模型不知道要回答什么，
    # 只会产出「市场温度总结」式的通用转述——用户问的三个子问题一个都没覆盖。
    # 同时附工具语义说明（TOOLS_METADATA.description），否则数据里的「短期情绪」
    # 与用户口中的「贪恐指数」无法建立映射。
    tool_desc = plan_executor.describe(result, tool_name)
    # 输出契约（#1712）：固定三小节，后端解析为块结构；行级数据由系统成表，
    # 模型只写要点——禁止模型自行排版表格（数字易抄错，表格必须以工具数据为源）。
    return (
        narrative_prompt_mod.today_clause()
        + f'用户本轮提问：{user_input}\n'
        + (thread or '')
        + (f'{skill_context}\n' if skill_context else '')
        + (f'该工具的语义说明（用于理解字段含义，不得超出数据本身发挥）：{tool_desc}\n' if tool_desc else '')
        + plan_executor.source_line(result, tool_name, data_json)
        + narrative_prompt_mod.OUTPUT_CONTRACT
        + narrative_prompt_mod.LANGUAGE_CONTRACT
        + thinking.numeric_format_clause(thinking_param)
        + narrative_prompt_mod.TAIL_CONSTRAINTS
    )


def run_narrative(
    llm_call,
    *,
    user_input: str,
    tool_name: str,
    result: dict,
    system_prompt: str,
    on_block: Optional[Callable[[dict], None]] = None,
    usage: dict,
    cancel_check,
    messages: Optional[List[dict]] = None,
    skill_context: str = '',
) -> str:
    """跑一轮叙事，返回**完整正文**（两条路径同一契约）。

    Args:
        llm_call: 本轮绑定思考档位的模型调用器（D145）；流式路径经它的 ``on_delta``
            回调拿增量。
        user_input: 用户本轮提问（调用方已截断）。
        tool_name / result: 本轮工具名与工具结果（取数据与语义说明）。
        system_prompt: 叙事轮 system prompt（含 L1 铁律，由调用方拼）。
        on_block: 可选块回调（D144 块级 SSE）。给了它就走上游流式：收到增量就切
            小节，已完整的小节立刻回调（结论块先到）；不给则一次性拿全文。
        usage: token 汇出槽（#1736 S4 trace）。
        cancel_check: 取消谓词（无参返回 bool）。
        messages: 本轮之前的对话原文（调用方已去掉本轮）——内部转成上文块，只用于承接。

    失败语义：上游 503 等异常照常上抛，由调用方按既有口径处置；取消由模型层的
    ``LLMAborted`` 表达，同样上抛（调用方把它翻译成「本轮从未发生」）。
    """
    prompt = build_prompt(
        user_input=user_input,
        tool_name=tool_name,
        result=result,
        # #3430：行数组只喂「聚合计数 + 首尾摘录」。投影只影响 prompt——工具出参、
        # 前端表格、trace 仍是全量，故答案与页面不会对不上。
        data_json=_data_json(narrative_projection.project(result.get('data'), tool_name), tool_name),
        thinking_param=getattr(llm_call, 'thinking_param', None),
        thread=continuity.thread_block(messages or []),
        skill_context=skill_context,
    )
    if on_block is None:
        return humanize_prose(
            llm_call(
                content=[{'type': 'text', 'text': prompt}],
                system_prompt=system_prompt,
                usage_sink=usage,
                model=llm.ARK_MODEL_AGENT,
                should_abort=cancel_check,
            )
        )
    return _stream_narrative(
        llm_call,
        prompt,
        on_block=on_block,
        usage=usage,
        cancel_check=cancel_check,
        system_prompt=system_prompt,
    )


def _stream_narrative(
    llm_call,
    prompt: str,
    *,
    on_block,
    usage: dict,
    cancel_check,
    system_prompt: str,
) -> str:
    """流式叙事：边收增量边切小节，已完整的小节立刻推给前端。

    每个块先过一遍输出护栏再推（理由见模块注释）；跨块句子在整篇过滤时兜底。
    """
    splitter = narrative_stream.SectionSplitter()

    def _push(marker, text: str) -> None:
        if not text.strip():
            return
        # 先过散文口径再推：流式是**用户第一眼看到的东西**，只在最终 result 上过滤
        # 等于「先给用户看字段名、再偷偷换掉」。
        text = humanize_prose(text)
        filtered = safety.filter_output(text, used_tools=True)
        if filtered.blocked:
            logger.warning('[agent.safety] 流式块命中规则 {}，已替换对应句', filtered.hit_rules)
            text = filtered.sanitized
        on_block({'type': narrative_stream.block_type(marker), 'text': text})

    def _on_delta(piece: str) -> None:
        for marker, text in splitter.feed(piece):
            _push(marker, text)

    # 思考外发（#3518）：句级过护栏后作为独立块类型推给前端；作用域只覆盖本次调用
    # （sink 是线程局部的，见 llm_stream.reasoning_sink 的取舍说明）。
    thought = thinking_stream.ThinkingStream(lambda text: on_block({'type': thinking_stream.BLOCK_TYPE, 'text': text}))
    with llm_stream.reasoning_sink(thought.feed):
        narrative = llm_call(
            content=[{'type': 'text', 'text': prompt}],
            system_prompt=system_prompt,
            usage_sink=usage,
            model=llm.ARK_MODEL_AGENT,
            should_abort=cancel_check,
            on_delta=_on_delta,
        )
    thought.flush()
    for marker, text in splitter.flush():
        _push(marker, text)
    return narrative


def system_prompt(l1_truth: str) -> str:
    """叙事轮 system prompt = 角色 + L1 数据真实性铁律（与决策轮同一段铁律）。"""
    return _ROLE + l1_truth
