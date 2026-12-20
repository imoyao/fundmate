# -*- coding: utf-8 -*-
"""防打转护栏的指纹与展示键（2026-12-20，源 https://github.com/imoyao/fundmate/issues/3823）。

为什么单独一个模块
------------------
``loop_guard.py`` 受体量守卫冻结（只减不增），而「plan 形态也算指纹」与「提问指纹」
是新增逻辑，故键构造整体落在这里，``loop_guard`` 只留裁决骨架。

指纹为什么必须区分 plan
-----------------------
plan 形态（多子问编排）两个键都在 ``plan[i]`` 里，顶层 ``tool_name`` / ``tool_params``
缺席 ⇒ 旧 ``_fp(None, None)`` 对所有 plan 算出同一个空指纹 99b7882e3884 ⇒ 三步完全
不同的计划被判「连续 3 轮完全相同」而锁死会话（实测会话 0751674f…）。
"""

import hashlib
import json

from app.services.ai_recognizer.safety.repeat_tracker import normalize


def hash_key(*parts) -> str:
    """各部件 JSON 序列化（键序归一）后取 md5 前 12 位。"""
    payload = json.dumps(parts, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.md5(payload.encode('utf-8')).hexdigest()[:12]


def _steps(action: dict) -> list:
    """plan 步骤（合法形态才返回；其余返回空 → 退回单工具口径）。"""
    plan = action.get('plan')
    if not isinstance(plan, list):
        return []
    return [s for s in plan if isinstance(s, dict)]


def action_fp(action: dict) -> str:
    """动作指纹：单工具 ``('tool', name, params)`` / plan ``('plan', [(name, params), …])``。

    两者都带形态标签：同参数的单工具与 plan 不撞键（换了形态也是换了动作）。
    """
    steps = _steps(action)
    if steps:
        return hash_key('plan', [(_step_name(s), s.get('tool_params') or {}) for s in steps])
    return hash_key('tool', action.get('tool_name'), action.get('tool_params'))


def action_label(action: dict) -> str:
    """拦截文案里展示的动作：真实工具名，永不出现 ``None``。

    plan 形如 ``plan(list_position_pnl → get_fund_nav)``；单工具就是工具名；
    都没给（模型畸形输出）退回「未知动作」——绝不把 None 拼进用户可见文案。
    """
    names = [n for n in (_step_name(s) for s in _steps(action)) if n]
    if names:
        return f'plan({" → ".join(names)})'
    name = action.get('tool_name')
    return name if isinstance(name, str) and name else '未知动作'


def _step_name(step: dict) -> str:
    tool = step.get('tool')
    if isinstance(tool, str) and tool:
        return tool
    skill = step.get('skill_name')
    return f'skill:{skill}' if isinstance(skill, str) and skill else ''


def question_fp(user_input: str) -> str:
    """本轮提问指纹：与 repeat_tracker 同一归一化（标点 / 空白 / 大小写不敏感）。"""
    return hash_key('q', normalize(user_input or ''))


__all__ = ['action_fp', 'action_label', 'hash_key', 'question_fp']
