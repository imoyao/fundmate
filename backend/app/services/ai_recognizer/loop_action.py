# -*- coding: utf-8 -*-
"""防打转护栏的「动作身份」：指纹、文案、拦截留痕（`loop_guard` 只留裁决）。

为什么单独成模块
----------------
`loop_guard.py` 在 `scripts/guard_service_size.py` 基线里冻结（107 行，只减不增），而
「怎么认一个动作、怎么跟用户说人话」是可独立测试的纯函数——裁决留给 `loop_guard`，
这些放这里，两边都不会为了对方长胖。

为什么指纹必须看 plan（#3823）
-----------------------------
初版只取动作顶层的 ``tool_name`` / ``tool_params``，而 plan 形态（多子问编排，
``plan_executor.PLAN_INSTRUCTION`` 明写「不要输出 tool_name」）两者都在 ``plan[i]`` 里
⇒ **任何 plan 动作的指纹都相同**（实测就是 ``_fp(None, None)`` = ``99b7882e3884``）。
真机后果（会话 ``0751674f…``，2026-12-20）：三轮完全不同的 plan（基本面 / 风险+行业估值 /
指数估值）被判成「连续 3 轮请求完全相同的工具调用（None）」，用户按提示再问仍是同一条，
会话被锁死。指纹 = 这一步到底调了什么，不是它写在哪个键上。
"""

import hashlib
import json
from typing import Any


def fingerprint(*parts) -> str:
    """动作指纹：各部件 JSON 序列化（键序归一）后取 md5 前 12 位。"""
    payload = json.dumps(parts, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.md5(payload.encode('utf-8')).hexdigest()[:12]


def tool_fingerprint(action: dict) -> str:
    """``execute_tool`` 的动作身份：plan 形态按步骤列表，单工具按 name + params。

    步骤只取「工具名 + 参数」两个字段（``params_from`` / ``$from_step`` 属于编排噪音，
    同一套取证换个写法仍是同一套取证）。
    """
    steps = action.get('plan')
    if isinstance(steps, list) and steps:
        pairs = [(s.get('tool'), s.get('tool_params')) for s in steps if isinstance(s, dict)]
        return fingerprint('plan', pairs)
    return fingerprint('tool', action.get('tool_name'), action.get('tool_params'))


def clar_fingerprint(missing: Any) -> str:
    """``ask_clarification`` 的身份：追问的那批参数（顺序无关，JSON 已 sort_keys）。"""
    return fingerprint('clar', missing or [])


def question_id(user_input: str) -> str:
    """用户提问的身份：只用于「换了问题就重新计数」，不做语义比较。"""
    return fingerprint('q', (user_input or '').strip())


def tools_label(action: dict) -> str:
    """文案里的工具说法：真实名字，绝不出现 ``None``（用户看不懂，也没有信息量）。"""
    steps = action.get('plan')
    if isinstance(steps, list) and steps:
        names = [s.get('tool') for s in steps if isinstance(s, dict) and isinstance(s.get('tool'), str)]
        if names:
            return names[0] if len(names) == 1 else f'{names[0]} 等 {len(names)} 步'
    name = action.get('tool_name')
    return name if isinstance(name, str) and name else '同一分析动作'


def tool_block_text(streak: int, action: dict) -> str:
    """第一层拦截文案（工具指纹）。"""
    return f'连续 {streak} 轮请求相同的工具调用（{tools_label(action)}），疑似循环无进展；请换一种问法，或开新会话继续'


def clar_block_text(streak: int) -> str:
    """第二层拦截文案（反复追问同一批参数）。"""
    return f'连续 {streak} 轮追问同一批参数而未获得新信息，疑似无进展空转；请换一种问法补充信息，或开新会话继续'


def record_block(ctx, exc: BaseException) -> None:
    """护栏拦截落一行 ``agent_trace``（status=blocked）。

    WHY：拦截点在 ``_write_trace`` 之前，不补这行的话线上「被拦过」完全不可见——
    #3823 排障只能靠 ``state.loop`` 里的哈希反推。只认护栏自己的错误码，别把上游
    异常也记成 blocked。
    """
    from app.core.exceptions import ErrorCode

    if getattr(exc, 'code', None) != ErrorCode.AGENT_TURN_LIMIT_EXCEEDED.code:
        return
    from app.services.ai_recognizer.agent_loop import _write_trace

    session = getattr(ctx, 'session', None)
    if session is None:
        return
    _write_trace(
        session,
        intent='blocked',
        status='blocked',
        blocked=True,
        guard_hits=['loop_guard'],
        turn=getattr(ctx, 'attempt_turn', None),
    )


__all__ = [
    'clar_fingerprint',
    'fingerprint',
    'question_id',
    'record_block',
    'tool_block_text',
    'tool_fingerprint',
    'tools_label',
]
