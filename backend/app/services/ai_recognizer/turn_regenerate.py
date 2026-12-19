# -*- coding: utf-8 -*-
"""「重新生成最后一条回答」（#3760 P2）：保留原回答为历史分支，以同一用户问题重跑一轮.

为什么走「摘掉最后一条 → 交给 run_agent → 回填 id / variants」而不是给 run_agent 加参数：

- `run_agent` 的签名已有 7 个参数，它的两个调用方（HTTP 视图 / SSE 工作线程）与单测桩
  （`test_agent_chat_stream.py::fake_run_agent` 用显式 kwargs）都要跟着改，改面远大于收益；
- 重新生成在语义上就是「这一轮还没回答过」：把最后一条摘下来、按原问题重跑，`run_agent`
  的 prompt 分层 / 轮次闸 / 工具选择 / 护栏**全部原样复用**，不存在第二套回答链路。

边界（与 #3760 的「最小版」一致）：

- **只允许最后一条**（`turn_messages.regenerate_index` 校验）：`messages` 是线性轮次，
  重生成中间那条会让后续轮次变成语义悬空的分支；
- **保留原回答为历史分支**：旧 assistant 原文进 ``variants``（最旧在前，上限
  ``MAX_VARIANTS``），当前回答恒为 ``assistant``；
- **取消要还回原回答**：取消语义是「该轮从未发生」（`cancellation.restore_session`），
  而它的快照拍在「摘掉之后」——不回填就等于把用户原本那条回答也丢了；
- **重复追问计数清零**：`repeat_tracker` / `loop_guard` 记的是「用户反复问同一句」；
  点重新生成是**显式**动作，不是把模型问软——不清零的话第二次重生成就会撞上
  「同一问法连续第 3 次」的标准话术。
"""

from typing import NamedTuple, Optional

from app.core.exceptions import ErrorCode, SBException
from app.services.ai_recognizer import turn_messages
from app.services.ai_recognizer.safety import repeat_tracker


class RegeneratePlan(NamedTuple):
    """接管「最后一条轮次」所需的全部上下文（`begin` 产出、`finish` 消费）。"""

    message_id: str
    user_text: str
    previous_answer: str
    variants: list


def begin(session, message_id: str) -> RegeneratePlan:
    """校验目标并把最后一条轮次摘下来（返回重跑计划）。

    摘下来的那条不进 ``session.messages``：`run_agent` 会按 ``user_text`` 追加新占位，
    若保留则同一问题会出现两条轮次。**不扣轮次**——重生成同样烧一次模型调用，
    轮次预算与普通轮等额（trace 与 token 本来就是每轮独立一行 / 一次汇总）。
    """
    msgs = list(session.messages or [])
    index = turn_messages.regenerate_index(msgs, message_id)
    item = msgs[index]
    variants = list(item.get('variants') or [])
    if len(variants) >= turn_messages.MAX_VARIANTS:
        raise SBException(
            ErrorCode.INVALID_PARAMS.code,
            f'这条回答已重新生成 {len(variants)} 次，请改问法或新开一段对话',
            400,
        )
    plan = RegeneratePlan(
        message_id=str(item.get('id') or message_id),
        user_text=str(item.get('user') or ''),
        previous_answer=str(item.get('assistant') or ''),
        variants=variants,
    )
    session.messages = msgs[:index]
    # 显式动作不记入「连续同问」与防打转计数（否则第二次就吃标准话术 / 被 loop_guard 拦）
    repeat_tracker.reset(session.session_id)
    state = dict(session.state or {})
    state.pop('loop', None)
    session.state = state
    return plan


def finish(session, plan: Optional[RegeneratePlan], out: dict) -> dict:
    """收尾：把原 id 与历史分支回填到新回答；取消时原样还回最后那条轮次."""
    if plan is None:
        return out
    msgs = list(session.messages or [])
    if isinstance(out, dict) and out.get('type') == 'cancelled':
        # 取消 = 「该轮从未发生」：run_agent 已把 messages 还原到「摘掉之后」，
        # 这里把用户原来那条回答（含已有 variants）原样接回去。
        session.messages = msgs + [_original_turn(plan)]
        return out
    if not msgs:
        return out
    variants = list(plan.variants)
    if plan.previous_answer.strip():
        variants.append(plan.previous_answer)
    last = dict(msgs[-1])
    last['id'] = plan.message_id
    if variants:
        last['variants'] = variants[-turn_messages.MAX_VARIANTS :]
    msgs[-1] = last
    session.messages = msgs
    if isinstance(out, dict):
        out['message_id'] = plan.message_id
        if last.get('variants'):
            # 回传历史分支：前端据此展示「上一版回答」，刷新后从 sessions/{id}/ 详情同口径拿
            out['variants'] = list(last['variants'])
    return out


def _original_turn(plan: RegeneratePlan) -> dict:
    """取消时还回的那一条（与 `begin` 摘下来的原样一致）."""
    turn = {'id': plan.message_id, 'user': plan.user_text, 'assistant': plan.previous_answer}
    if plan.variants:
        turn['variants'] = list(plan.variants)
    return turn


__all__ = ['RegeneratePlan', 'begin', 'finish']
