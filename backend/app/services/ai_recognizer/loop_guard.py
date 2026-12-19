# -*- coding: utf-8 -*-
"""会话死循环护栏：动作指纹 + 澄清零进展，两层确定性拦截。

为什么需要
----------
G4 轮次闸软化（超限改为强制压缩后续聊，不再封死会话）后，原闸承担的「多轮收敛失败
兜底」需要替代品。总轮次是最粗糙的代理指标——正常长对话也会轮次增长，真正要拦的是
**无进展的重复**。本模块用两层指纹精准打击：

- 第一层：``execute_tool`` 的 ``tool_name + tool_params`` 指纹连续 N 轮完全相同
  （模型对同一问题反复发起同一调用，典型死循环形态）；
- 第二层：``ask_clarification`` 的 ``missing_params`` 指纹连续 N 轮相同
  （反复追问同一批参数而用户没补上，属无进展空转）。

设计取舍
--------
- **确定性、零 token**：指纹是哈希比对，不调模型不做语义分析——语义分析有错杀风险
  且每次拦截都要付一次调用成本，指纹已覆盖已观测的死循环形态；
- **状态存 ``session.state['loop']``**：随会话落库（重启不丢、多实例一致），
  ``ALLOWED_KEYS`` 白名单已放行该键；取消回滚快照覆盖 state，幽灵轮不污染计数；
- **触发即抛 ``AGENT_TURN_LIMIT_EXCEEDED``**：复用既有错误码（前端已有该码的展示
  路径），文案说清「换一种问法或开新会话」。checkpoint 已提交本轮占位 ⇒ 由
  `loop_guard_recovery` 还原快照（保留连击计数）、工作线程再提交一次；用户看到
  明确的 error 事件，不会留下空 assistant 轮次。
"""

import hashlib
import json
from typing import Optional

from loguru import logger

from app.core.exceptions import ErrorCode, SBException

#: 同工具同参数连续重复次数上限（第 3 次触发即拦；允许 1 次网络抖动重试 + 1 次确认）
FP_STREAK_LIMIT = 3

#: 重复追问同一批参数的连续轮数上限
CLAR_STREAK_LIMIT = 3


def _fp(*parts) -> str:
    """动作指纹：各部件 JSON 序列化（键序归一）后取 md5 前 12 位。"""
    payload = json.dumps(parts, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.md5(payload.encode('utf-8')).hexdigest()[:12]


def check(state: dict, action: dict, is_retry: bool = False) -> Optional[str]:
    """更新防打转计数并裁决。返回拦截原因（str）或 None（放行）。

    ``state`` 是 ``validate_session_state`` 清洗后的会话状态（就地更新 ``loop`` 键，
    由调用方随本轮收尾落库）。计数语义：

    - ``execute_tool``：指纹与上**轮**相同则连击 +1，不同则重置为 1；命中即拦；
    - ``ask_clarification``：missing_params 指纹相同则连击 +1；用户补了新参数
      （collected_params 增长）或换了执行动作都会把连击清零；
    - ``is_retry=True``（同轮内工具失败后的错误反馈重试）：**不累计连击**——重试是
      错误反馈驱动的正常收敛路径，原样重发不该被当成跨轮死循环；换了动作则只覆盖
      本轮指纹。连击一律按轮结算（每轮 attempt=0 的决策为代表动作）；
    - 其他动作（理论上不会出现）只清计数，不拦。
    """
    loop = state.get('loop') if isinstance(state.get('loop'), dict) else {}
    act = action.get('action')
    if act == 'execute_tool':
        fp = _fp(action.get('tool_name'), action.get('tool_params'))
        if is_retry:
            if loop.get('fp') == fp:
                return None  # 同轮原样重发：不累计，不拦
            loop.update(fp=fp, fp_n=1, sig=None, clar_n=0)  # 重试换了动作：覆盖本轮指纹
            return None
        streak = (loop.get('fp_n', 0) + 1) if loop.get('fp') == fp else 1
        loop.update(fp=fp, fp_n=streak, sig=None, clar_n=0)
        if streak >= FP_STREAK_LIMIT:
            return (
                f'连续 {streak} 轮请求完全相同的工具调用（{action.get("tool_name")}），'
                '疑似循环无进展；请换一种问法，或开新会话继续'
            )
    elif act == 'ask_clarification':
        sig = _fp('clar', action.get('missing_params') or [])
        clar = (loop.get('clar_n', 0) + 1) if loop.get('sig') == sig else 1
        loop.update(sig=sig, clar_n=clar, fp=None, fp_n=0)
        if clar >= CLAR_STREAK_LIMIT:
            return f'连续 {clar} 轮追问同一批参数而未获得新信息，疑似无进展空转；请换一种问法补充信息，或开新会话继续'
    else:
        loop.update(fp=None, fp_n=0, sig=None, clar_n=0)
    state['loop'] = loop
    return None


def enforce(state: dict, action: dict, session_id: str = '', is_retry: bool = False) -> None:
    """裁决并拦截（agent_loop 决策后的唯一接线点）：命中即抛，放行无副作用。

    复用 ``AGENT_TURN_LIMIT_EXCEEDED`` 错误码（前端展示路径现成）；抛给
    `agent_loop` → `loop_guard_recovery` 还原幽灵轮次（连击计数保留）后原样上抛，
    `chat_stream` 再提交一次还原结果并发 error 事件。
    """
    verdict = check(state, action, is_retry=is_retry)
    if verdict:
        logger.warning('[agent.loop_guard] 拦截 session={}：{}', session_id, verdict)
        raise SBException(
            ErrorCode.AGENT_TURN_LIMIT_EXCEEDED.code,
            verdict,
            ErrorCode.AGENT_TURN_LIMIT_EXCEEDED.http_status,
        )


__all__ = ['CLAR_STREAK_LIMIT', 'FP_STREAK_LIMIT', 'check', 'enforce']
