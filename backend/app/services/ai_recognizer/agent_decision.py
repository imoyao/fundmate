# -*- coding: utf-8 -*-
"""决策轮一回合：调用 → 解析 → 预筛失控后的「二次注入」。

为什么单独成模块
----------------
``agent_loop._run_turn`` 已是最长函数（303 行）、文件 795 行被 ``guard_service_size``
冻结（只减不增）。把「一次决策调用」的完整语义收在这里，循环体只留编排；顺带让
「什么时候该重问一次」这件有争议的策略有独立的测试位，而不是埋在 300 行里。

二次注入解决什么
----------------
按域预筛会把某域工具的 schema 移出 prompt。用户**换域追问**时，模型看得见的工具里
没有能回答的那个，于是有两种失控形态：
1. 走 ``ask_clarification`` 说「当前不支持该类问题」——它没有撒谎，但用户无法区分
   「没做」与「不支持」，系统缺陷因此被伪装成能力边界（实例：首轮问「000001 净值」
   → 次轮问「那它和市场比呢」→ 命中 market 域 → 5 个基金工具全部消失）。
2. 按能力全景的短标签**编一个不存在的工具名**（实例：2026-12-19 用户追问里提到 ETF
   → 只命中 etf 域，指数工具不可见 → 模型先编 ``get_index_valuation``、重试再编
   ``wind_index_valuation``，两次都被白名单拒绝，整轮以 error 收尾）。

触发判据刻意收得很窄：**只有「预筛过（有域命中）且模型没选到真实工具」才重问**。
- 未知工具名（不在当前注册表）→ 它多半是没看见真实工具后猜的，带全量清单重问；
- 无 missing_params 的追问：回答「无法回答/需要更多信息」但没给 missing_params 的，
  正是「它想说不支持」的形态；
- ``missing_params`` 非空 = 模型已找对工具、只缺参数 → 重问无用，直接问用户；
- 本轮本来就是全量清单（无域命中）→ 不存在「没看见」，重问纯浪费；
- 本轮提问与最近两轮完全相同（``continuity.is_repeat``）→ 模型在承接上文，
  再给全量清单也变不出新数据，重问只会把承接话术换成重复调用（2026-12-03 实测）。

代价与可观测性
--------------
最坏每轮多一次决策调用；实际触发率极低（本轮盘点的 25 条本地 trace 里 0 例）。
每次触发打 ``[agent.escalate]`` 日志（命中域 + 两次结论），便于回看这笔钱该不该花。
"""

import time

from loguru import logger

from app.services.ai_recognizer import continuity, tool_budget

#: 决策轮温度。收在这里而非调用方，是因为它属于「决策轮」这条路径的固有参数，
#: 与 ``agent_loop`` 里执行/叙事两条路径无关。
DECISION_TEMPERATURE = 0.1


def _parse(raw):
    """按 ``agent_loop.parse_agent_action`` 解析（局部导入：避免与 agent_loop 循环引用）。"""
    from app.services.ai_recognizer.agent_loop import parse_agent_action

    return parse_agent_action(raw)


def _call(llm_call, content, system_prompt, usage_sink, should_abort, model):
    """一次决策调用。``LLMAborted`` 直接上抛，由调用方按「取消」收尾。"""
    return llm_call(
        content=[{'type': 'text', 'text': content}],
        system_prompt=system_prompt,
        response_format={'type': 'json_object'},
        temperature=DECISION_TEMPERATURE,
        usage_sink=usage_sink,
        model=model,
        should_abort=should_abort,
    )


def _unknown_tool(action):
    """``execute_tool`` 是否选了注册表里不存在的工具；返回第一个未知工具名或 None。

    预筛会把未命中域的工具移出 prompt，模型只能照能力全景里的短标签猜名字。
    工具名是否合法以 ``TOOLS_METADATA`` 为唯一真源（MCP 工具在首决策轮已懒加载）。
    """
    if action.get('action') != 'execute_tool':
        return None
    plan = action.get('plan')
    names = (
        [step.get('tool') for step in plan if isinstance(step, dict)]
        if isinstance(plan, list) and plan
        else [action.get('tool_name')]
    )
    from app.services.ai_recognizer.tools import TOOLS_METADATA

    known = {m['name'] for m in TOOLS_METADATA}
    for name in names:
        if not isinstance(name, str) or name not in known:
            return name if isinstance(name, str) and name else '<无工具名>'
    return None


def _needs_escalation(action, user_input, history=None):
    """是否属于「预筛把工具藏起来」的可疑输出（重复的无参追问除外）。"""
    if not tool_budget.matched_domains(user_input):
        return False
    if action.get('action') == 'execute_tool':
        return bool(_unknown_tool(action))
    return (
        action.get('action') == 'ask_clarification'
        and not action.get('missing_params')
        and not continuity.is_repeat(history, user_input)
    )


def _prefer(new, old, *, old_unknown=False):
    """重问后的取用规则：拿到合法动作或具体缺参才覆盖，否则保留原结论。

    重问仍是无参数追问，说明「确实答不了」，此时保留首次的回答（措辞通常更贴用户提问），
    不用一句可能更生硬的话把它换掉；但首次本身就是不存在的工具时，追问比让它继续
    往白名单上撞更有用。
    """
    if new.get('action') == 'execute_tool' and not _unknown_tool(new):
        return new
    if new.get('missing_params'):
        return new
    if old_unknown and new.get('action') == 'ask_clarification':
        return new
    return old


def run_turn(llm_call, prompt_for, user_input, content, usage_sink=None, should_abort=None, model=None, history=None):
    """跑一次决策，返回 ``(action, elapsed_ms)``。

    ``prompt_for`` 是 ``agent_loop._decision_system_prompt``（按 ``user_input`` 预筛；
    传 ``''`` 得全量清单）。传函数而不是两个字符串，是为了让全量 prompt 只在真要重问时
    才拼出来——绝大多数轮次不该为兜底付拼装成本。
    ``history`` 是本轮之前的对话原文：只用于判断「是不是把上一轮的问题再问一遍」，
    命中则不让二次注入覆盖模型已经写好的承接话术。
    """
    started = time.monotonic()
    raw = _call(llm_call, content, prompt_for(user_input), usage_sink, should_abort, model)
    action = _parse(raw)

    unknown = _unknown_tool(action)
    if not _needs_escalation(action, user_input, history):
        return action, (time.monotonic() - started) * 1000

    logger.warning(
        '[agent.escalate] 预筛命中 {} 后模型{}，带全量清单重问一次：{}',
        tool_budget.matched_domains(user_input),
        f'选了未知工具 {unknown!r}' if unknown else '答「不支持」（无缺参）',
        (action.get('content') or '')[:80],
    )
    raw = _call(llm_call, content, prompt_for(''), usage_sink, should_abort, model)
    retried = _parse(raw)
    chosen = _prefer(retried, action, old_unknown=bool(unknown))
    logger.info(
        '[agent.escalate] 重问结论 action={} tool={} missing={} 采用={}',
        retried.get('action'),
        retried.get('tool_name'),
        retried.get('missing_params'),
        'second' if chosen is retried else 'first',
    )
    return chosen, (time.monotonic() - started) * 1000


__all__ = ['DECISION_TEMPERATURE', 'run_turn']
