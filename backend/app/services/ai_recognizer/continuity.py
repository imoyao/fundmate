# -*- coding: utf-8 -*-
"""对话续接：让「继续 / 还有呢 / 刚才那个」接得上上文（2026-12-03 会话实测缺口）。

问题现场（会话 f58ace06）
--------------------------
用户问「最近市场有什么机会吗」→ 工具失败 → 说「继续」→ 助手给了一份全新的市场温度
报告；再问同一个问题 → 又调同一工具，把同一批数字复述一遍，最后补一句「数据里没有
行业/板块信息」。用户的原话：「明显看到没有实现续接，而且对话牛头不对马嘴。」

三处缺口，各补一块确定性能力：
- 决策轮（``tool_budget.decision_prompt`` 的 system prompt）虽然看得到最近 3 轮原文，
  但规则只写「以最新提问为准、必须选一个能回答的工具」——没有「重复问题不要重复同一
  调用 / 省略式按上文补全」的判据，于是同题同工具再跑一遍；本模块提供 ``RULES``。
- 叙事轮（``narrative_runner.build_prompt``）只有「本轮提问 + 本轮工具数据」，完全看不到
  上文，既不能承接（「接着你刚才问的…」），也不知道自己上一轮已经答过；本模块提供
  ``thread_block``。
- 决策轮的二次注入（``agent_decision._needs_escalation``）会把「我已承接上一轮」的追问
  当成「模型没看见工具」，带全量清单重问——重问变不出新数据，只会把承接话术换成重复
  调用（2026-12-03 实测）；``is_repeat`` 让这条兜底在重复提问上让路。

边界（为什么这样切）
--------------------
- 上文**不是数据源**：叙事轮 prompt 里明确写「不要复述其中的段落或数字，本轮所有数字
  必须来自本轮工具数据」——防幻觉安全区不因为续接而放宽。
- 只保留最近 ``THREAD_KEEP`` 轮、每侧截断 ``_THREAD_SIDE_CAP`` 字符：与
  ``agent_loop.RECENT_KEEP`` 同口径（有界性优先于完整性），约多 300 token。
- 没有上文时 ``thread_block`` 返回空串，叙事 prompt 逐字不变（既有断言不受影响）。
"""

import json
from typing import List

#: 叙事轮带几轮上文（决策轮的窗口是 agent_loop.RECENT_KEEP=3，含本轮）
THREAD_KEEP = 2
#: 单侧（用户 / 助手）截断长度：够承接，不够把上一轮整篇搬进 prompt
_THREAD_SIDE_CAP = 240

#: 决策轮续接判据（插在 L1 铁律之后、工具清单之前）
RULES = (
    '续接与去重判据（选工具前先过一遍）：\n'
    '- 最新提问是「继续 / 还有呢 / 那呢 / 然后」这类省略式：先按「最近对话原文」补全指代对象，'
    '再决定动作，不要当成全新问题。\n'
    '- 最新提问与最近已答问题相同或等价：不要重复上一轮用过的工具与参数；优先换一个能补充'
    '新维度的工具。确实没有可补充的工具时，action=ask_clarification：content 先用一句话承接'
    '上文（例如「你刚才问的市场机会，我上一轮查的是市场温度」），再说明当前能查的范围，'
    '并请用户选一个方向（市场整体 / 我的持仓 / 自选），missing_params 留空。\n'
    '- 问「机会 / 该不该 / 后市 / 会不会」这类需要判断的问题：只给客观读数，不给结论；'
    '不要用单一读数工具硬答，先说明数据边界（没有行业、板块、资金流数据）。\n'
)


def _clip(text) -> str:
    value = str(text or '')
    return value if len(value) <= _THREAD_SIDE_CAP else value[:_THREAD_SIDE_CAP] + '…'


def prior_turns(messages: List[dict], keep: int = THREAD_KEEP) -> List[dict]:
    """最近 ``keep`` 轮对话（调用方负责先去掉本轮那条，见 ``agent_loop`` 的 ``messages[:-1]``）。"""
    rows = [m for m in (messages or []) if isinstance(m, dict)]
    return [{'user': _clip(m.get('user')), 'assistant': _clip(m.get('assistant'))} for m in rows[-keep:]]


def is_repeat(messages: List[dict], user_input: str) -> bool:
    """本轮提问是否与最近 ``THREAD_KEEP`` 轮里某一轮完全相同（去首尾空白后比对）。

    只做**完全一致**判定：这是「同一句话再问一遍」的确定性信号，用来阻止决策轮的
    二次注入把它当成「能力不足」重问（重问只会把承接结论换成重复调用，2026-12-03 实测
    正是 `[agent.escalate]` 把模型已经写好的承接话术换掉了）。近义改写不在此列——那属
    语义判断，交给 prompt 判据，不在这里猜。
    """
    text = (user_input or '').strip()
    if not text:
        return False
    rows = [m for m in (messages or []) if isinstance(m, dict)]
    return any(str(m.get('user') or '').strip() == text for m in rows[-THREAD_KEEP:])


def thread_block(messages: List[dict], keep: int = THREAD_KEEP) -> str:
    """叙事轮的上文块；没有上文返回空串，prompt 不出现空行。"""
    turns = prior_turns(messages, keep)
    if not turns:
        return ''
    return (
        '上文（仅用于承接与指代：不要复述其中的段落或数字，本轮所有数字必须来自本轮工具数据）'
        f'：{json.dumps(turns, ensure_ascii=False)}\n'
    )


__all__ = ['RULES', 'THREAD_KEEP', 'is_repeat', 'prior_turns', 'thread_block']
