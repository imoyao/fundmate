# -*- coding: utf-8 -*-
"""会话死循环护栏：动作指纹 + 澄清零进展，两层确定性拦截。

为什么需要
----------
G4 轮次闸软化（超限改为强制压缩后续聊，不再封死会话）后，原闸承担的「多轮收敛失败
兜底」需要替代品。总轮次是最粗糙的代理指标——正常长对话也会轮次增长，真正要拦的是
**无进展的重复**。指纹 / 文案 / 留痕在 ``loop_action``，本模块只留裁决：

- 第一层：``execute_tool`` 的动作指纹连续 N 轮完全相同（含 plan 多步形态）；
- 第二层：``ask_clarification`` 的 ``missing_params`` 指纹连续 N 轮相同。

设计取舍：指纹是零 token 的哈希比对；计数存 ``session.state['loop']``（随会话落库、
取消快照覆盖、幽灵轮不污染）；命中即抛 ``AGENT_TURN_LIMIT_EXCEEDED`` 复用既有错误码，
由 `loop_guard_recovery` 还原幽灵轮次并留痕；**被拦后换问题即解封**（#3823）——永久
锁死比误拦一次贵，用户按文案换了问法却被同一计数挡在门外，等于护栏堵死自救路径。
"""

from typing import Optional

from loguru import logger

from app.core.exceptions import ErrorCode, SBException
from app.services.ai_recognizer import loop_action

#: 同工具同参数连续重复次数上限（第 3 次触发即拦；允许 1 次网络抖动重试 + 1 次确认）
FP_STREAK_LIMIT = 3

#: 重复追问同一批参数的连续轮数上限
CLAR_STREAK_LIMIT = 3


def _unblock_if_new_question(loop: dict, user_input: str) -> None:
    """被拦过之后，用户换了提问即清零连击（同一问题继续累计，否则等于永久锁死）。"""
    q = loop_action.question_id(user_input) if user_input else ''
    if loop.get('blocked') and q and loop.get('q') != q:
        loop.update(fp=None, fp_n=0, sig=None, clar_n=0, blocked=False)
    if q:
        loop['q'] = q


def _blocked(state: dict, loop: dict, text: str) -> str:
    """拦截收尾：打上 blocked 标记并把计数写回 state（下次换问题即清零）。"""
    loop['blocked'] = True
    state['loop'] = loop
    return text


def check(state: dict, action: dict, is_retry: bool = False, user_input: str = '') -> Optional[str]:
    """更新防打转计数并裁决。返回拦截原因（str）或 None（放行）。

    ``state`` 是 ``validate_session_state`` 清洗后的会话状态（就地更新 ``loop`` 键，
    由调用方随本轮收尾落库）。计数语义：

    - ``execute_tool``：``loop_action.tool_fingerprint``（含 plan 形态）与上**轮**相同
      则连击 +1，不同则重置为 1；命中即拦；
    - ``ask_clarification``：missing_params 指纹相同则连击 +1；用户补了新参数
      （collected_params 增长）或换了执行动作都会把连击清零；
    - ``is_retry=True``（同轮内工具失败后的错误反馈重试）：**不累计连击**——重试是
      错误反馈驱动的正常收敛路径，原样重发不该被当成跨轮死循环；
    - ``user_input``：被拦过之后换了提问即清零（见 ``_unblock_if_new_question``）；
    - 其他动作（理论上不会出现）只清计数，不拦。
    """
    loop = state.get('loop') if isinstance(state.get('loop'), dict) else {}
    _unblock_if_new_question(loop, user_input)
    act = action.get('action')
    if act == 'execute_tool':
        fp = loop_action.tool_fingerprint(action)
        if is_retry:
            if loop.get('fp') == fp:
                return None  # 同轮原样重发：不累计，不拦
            loop.update(fp=fp, fp_n=1, sig=None, clar_n=0)  # 重试换了动作：覆盖本轮指纹
            return None
        streak = (loop.get('fp_n', 0) + 1) if loop.get('fp') == fp else 1
        loop.update(fp=fp, fp_n=streak, sig=None, clar_n=0)
        if streak >= FP_STREAK_LIMIT:
            return _blocked(state, loop, loop_action.tool_block_text(streak, action))
    elif act == 'ask_clarification':
        sig = loop_action.clar_fingerprint(action.get('missing_params'))
        clar = (loop.get('clar_n', 0) + 1) if loop.get('sig') == sig else 1
        loop.update(sig=sig, clar_n=clar, fp=None, fp_n=0)
        if clar >= CLAR_STREAK_LIMIT:
            return _blocked(state, loop, loop_action.clar_block_text(clar))
    else:
        loop.update(fp=None, fp_n=0, sig=None, clar_n=0)
    state['loop'] = loop
    return None


def enforce(state, action, session_id='', is_retry=False, user_input='') -> None:
    """裁决并拦截（agent_loop 决策后的唯一接线点）：命中即抛，放行无副作用。

    复用 ``AGENT_TURN_LIMIT_EXCEEDED`` 错误码（前端展示路径现成）；抛给
    `agent_loop` → `loop_guard_recovery` 还原幽灵轮次（连击计数保留）后原样上抛，
    `chat_stream` 再发一条 error 事件。
    """
    verdict = check(state, action, is_retry=is_retry, user_input=user_input)
    if verdict:
        logger.warning('[agent.loop_guard] 拦截 session={}：{}', session_id, verdict)
        raise SBException(
            ErrorCode.AGENT_TURN_LIMIT_EXCEEDED.code,
            verdict,
            ErrorCode.AGENT_TURN_LIMIT_EXCEEDED.http_status,
        )


__all__ = ['CLAR_STREAK_LIMIT', 'FP_STREAK_LIMIT', 'check', 'enforce']
