# -*- coding: utf-8 -*-
"""会话死循环护栏：动作指纹 + 澄清零进展，两层确定性拦截。

G4 轮次闸软化后，原闸承担的「多轮收敛失败兜底」由本模块接住：总轮次是最粗糙的
代理指标（正常长对话也会增长），真正要拦的是**无进展的重复**。

- 第一层：``execute_tool`` 的动作指纹连续 N 轮完全相同（单工具看 ``tool_name +
  tool_params``，plan 形态逐看各步——见 ``loop_guard_keys.action_fp``）；
- 第二层：``ask_clarification`` 的 ``missing_params`` 指纹连续 N 轮相同。

设计取舍：指纹是哈希比对（确定性、零 token）；状态存 ``session.state['loop']``
（随会话落库、取消快照回滚不污染计数）；**连击只对同一提问累计**——提问变了即清零
（护栏只该拦「同一问题的无进展重复」，换问法是它自己给出的自救路径，必须真能恢复）。
触发即抛 ``AGENT_TURN_LIMIT_EXCEEDED``（拦截前一并落一行 blocked trace 留痕），
由 `loop_guard_recovery` 还原幽灵轮次。
"""

from typing import Optional

from loguru import logger

from app.core.exceptions import ErrorCode, SBException
from app.services.ai_recognizer import loop_guard_keys as keys
from app.services.ai_recognizer import loop_guard_trace

#: 同动作同参数连续重复次数上限（第 3 次触发即拦；允许 1 次网络抖动重试 + 1 次确认）
FP_STREAK_LIMIT = 3

#: 重复追问同一批参数的连续轮数上限
CLAR_STREAK_LIMIT = 3


def _carry(loop: dict, question: str) -> dict:
    """带入上一轮计数；换了提问（或老会话无提问指纹）即从空字典重新数。"""
    q = keys.question_fp(question)
    return loop if loop.get('q') == q else {'q': q}


def check(state: dict, action: dict, is_retry: bool = False, question: str = '') -> Optional[str]:
    """更新防打转计数并裁决。返回拦截原因（str）或 None（放行）。

    ``state`` 是清洗后的会话状态（就地更新 ``loop`` 键，随本轮收尾落库）。
    ``question`` 是本轮用户提问：指纹与上次不同即连击归零（老会话无该键同样归零）。
    ``is_retry=True``（同轮内工具失败后的错误反馈重试）不累计连击，换动作则覆盖本轮
    指纹；其他动作只清计数，不拦。
    """
    loop = _carry(state.get('loop') if isinstance(state.get('loop'), dict) else {}, question)
    state['loop'] = loop
    act = action.get('action')
    if act == 'execute_tool':
        fp = keys.action_fp(action)
        if is_retry:
            if loop.get('fp') != fp:
                loop.update(fp=fp, fp_n=1, sig=None, clar_n=0)  # 重试换了动作：覆盖本轮指纹
            return None  # 同轮原样重发不累计，不拦
        streak = (loop.get('fp_n', 0) + 1) if loop.get('fp') == fp else 1
        loop.update(fp=fp, fp_n=streak, sig=None, clar_n=0)
        if streak >= FP_STREAK_LIMIT:
            return (
                f'连续 {streak} 轮请求完全相同的工具调用（{keys.action_label(action)}），'
                '疑似循环无进展；请换一种问法，或开新会话继续'
            )
    elif act == 'ask_clarification':
        sig = keys.hash_key('clar', action.get('missing_params') or [])
        clar = (loop.get('clar_n', 0) + 1) if loop.get('sig') == sig else 1
        loop.update(sig=sig, clar_n=clar, fp=None, fp_n=0)
        if clar >= CLAR_STREAK_LIMIT:
            return f'连续 {clar} 轮追问同一批参数而未获得新信息，疑似无进展空转；请换一种问法补充信息，或开新会话继续'
    else:
        loop.update(fp=None, fp_n=0, sig=None, clar_n=0)
    return None


def enforce(state: dict, action: dict, session=None, is_retry: bool = False, question: str = '') -> None:
    """裁决并拦截（agent_loop 决策后的唯一接线点）：命中即抛，放行无副作用。

    复用 ``AGENT_TURN_LIMIT_EXCEEDED`` 错误码（前端展示路径现成）；拦截前先落一行
    blocked trace（拦截点在 ``_write_trace`` 正常落点之前，不补就没有可观测痕迹），
    再抛给 ``agent_loop`` → ``loop_guard_recovery`` 还原本轮幽灵轮次后原样上抛。
    """
    verdict = check(state, action, is_retry=is_retry, question=question)
    if verdict:
        logger.warning('[agent.loop_guard] 拦截 session={}：{}', getattr(session, 'session_id', ''), verdict)
        loop_guard_trace.write_blocked(session)
        raise SBException(
            ErrorCode.AGENT_TURN_LIMIT_EXCEEDED.code,
            verdict,
            ErrorCode.AGENT_TURN_LIMIT_EXCEEDED.http_status,
        )


__all__ = ['CLAR_STREAK_LIMIT', 'FP_STREAK_LIMIT', 'check', 'enforce']
