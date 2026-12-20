# -*- coding: utf-8 -*-
"""账本精灵兜底话术：任何出口都不给空白回复，且说清「哪一步没跑成 → 数据没事 → 下一步怎么做」。

源 issue：GitHub #3830（2026-12-20 差评集中）。

两类真机 Bad Case：
1. 编程问题（``print('hello.world') 排查 + 写斐波那契代码``）→ 决策轮解析失败或模型
   只回了 ``{"action":"ask_clarification"}``，``_clarify_outcome`` 取
   ``action.get('content', '')`` 得到空串 ⇒ 用户看到**完全空白**的回复；
2. 工具失败 → ``tool_errors.user_text(INTERNAL)`` 只有一句「这次分析没跑完，已经记到
   日志里了」，既没说哪个环节失败，也没给可执行的下一步。

统一结构（本模块唯一维护）：
- **哪一步没跑成**：用 ``TOOL_LABELS`` 的中文能力名，不暴露内部工具名 / 异常；
- **数据有没有事**：每条都明确「账本数据没有受影响」；
- **下一步做什么**：重试 / 换个说法 / 给出具体问法示例。

为什么单独一个模块：``agent_loop.py`` 与 ``tool_errors.py`` 都被
``scripts/guard_service_size.py`` 冻结在基线行数（只减不增），话术与步骤推导放这里，
编排层只替换一处调用。
"""

from typing import Optional

from app.services.ai_recognizer import tool_errors
from app.services.ai_recognizer.tool_domains import TOOL_LABELS

#: 域拦截（没有工具能回答 / 模型未给 content）时的兜底：说明范围 + 能查什么 + 怎么问
CLARIFY_SCOPE_FALLBACK = (
    '这个问题不在我可以查询的范围内：我只查你的持仓、基金和市场数据，编程或写代码类问题帮不上忙。'
    '可以换个问法，比如「我的持仓现在值多少钱」「010658 最近净值多少」；'
    '如果是账本使用问题，直接说具体页面和现象就行。'
)

#: 决策输出不可解析（空响应 / 非 JSON / 非法 action）时的兜底
CLARIFY_PARSE_FALLBACK = (
    '刚才这一轮没能生成有效回答，请把你的问题再发一次。'
    '我能帮你查的是你的持仓、基金和市场数据，比如「我的持仓现在值多少钱」「010658 最近净值多少」。'
)

#: 叙事轮返回空文本时的兜底（含输出护栏过滤后为空）
NARRATIVE_FALLBACK = (
    '这一轮没有生成有效内容，请再问一次。如果是查账本数据，直接说基金代码或想看的指标（持仓盈亏、净值、市场温度）即可。'
)


def _failed_tool(result: dict, tool_name: Optional[str]) -> Optional[str]:
    """失败的那一步对应的工具名：plan 取 trace_steps 末尾（失败步），否则用主工具。"""
    steps = ((result or {}).get('_plan') or {}).get('trace_steps') or []
    if steps and isinstance(steps[-1], dict):
        return steps[-1].get('tool') or tool_name
    return tool_name


def _step_phrase(result: dict, tool_name: Optional[str]) -> str:
    """用户可读的失败环节。工具名只查中文标签，查不到（未知/内部名）不给用户看。"""
    label = TOOL_LABELS.get(_failed_tool(result, tool_name) or '')
    return f'查询「{label}」这一步没跑成' if label else '这次查询没跑成'


def tool_failure(result: dict, tool_name: Optional[str] = None) -> str:
    """工具重试耗尽 / plan 参数注入失败等的统一用户文案。

    ``result`` 是 ``ToolExecutor.run`` / ``plan_executor.execute`` 的返回值；
    原始异常（SQL / 表名 / 工具名）只留在日志，绝不进这里。
    """
    kind = (result or {}).get('err_kind', tool_errors.INTERNAL)
    step = _step_phrase(result, tool_name)
    if kind == tool_errors.NEEDS_CHOICE:
        # 多候选（#3844）：这不是故障，而是「还差一个选择」——必须把候选念给用户，
        # 否则他会以为这次查询坏了，又回到「请提供 6 位基金代码」的老路。
        return tool_errors.final_text(result)
    if kind == tool_errors.BUSY:
        return f'刚才有别的事务在写账本，{step}。稍等几秒，用同样的问法再问一次就行，账本数据没有受影响。'
    if kind == tool_errors.INVALID:
        return f'{step}：这次查询的参数没对上。换个说法再问一次试试（比如直接给出基金代码或时间范围），账本数据没有受影响。'
    return f'{step}，已经记到日志里了。账本数据没有受影响；可以稍等一会儿再问一次，或换个问法重新提问。'


def clarify_content(action: dict) -> str:
    """追问出口的保底文案：模型没给 content（域拦截/解析失败）时补一句可行动的话。"""
    content = (action or {}).get('content')
    if isinstance(content, str) and content.strip():
        return content
    if (action or {}).get('error'):
        return CLARIFY_PARSE_FALLBACK
    return CLARIFY_SCOPE_FALLBACK


def ensure_narrative(text: str) -> str:
    """叙事出口的保底：空文本 / 纯空白一律换成可行动的兜底句。"""
    if isinstance(text, str) and text.strip():
        return text
    return NARRATIVE_FALLBACK


__all__ = [
    'CLARIFY_PARSE_FALLBACK',
    'CLARIFY_SCOPE_FALLBACK',
    'NARRATIVE_FALLBACK',
    'clarify_content',
    'ensure_narrative',
    'tool_failure',
]
