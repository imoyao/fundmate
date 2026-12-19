# -*- coding: utf-8 -*-
"""单轮用量元数据（#3759）：本轮 token / 会话累计 / 模型名 / 上游耗时。

回答什么问题
------------
用户问「这一轮问一句花了多少 token、这次会话累计多少」。答案其实已经在系统里：
本轮在 ``_TurnContext.usage``（决策 + 叙事各次调用的 usage_sink 累加），历史轮次在
``agent_trace.tokens`` 已落库。缺的只是一条出口——turn 信封没有这些字段，前端拿不到。
本模块就是那条出口：**只读、不新增表/列、不改落库形态**。

口径
----
- 本轮 ``usage = {tokens, cached}``：``ctx.usage``（上游没给 usage 时为 0）；
- 会话累计 ``session_tokens``：``agent_trace`` 按 session_id 求和（**含本轮**——本轮的
  trace 是 ``orm.add`` 进会话但**尚未 flush** 的挂起对象，而本站会话是 ``autoflush=False``，
  故查询前显式 flush 一次；不 flush 就会少算本轮，数字与「本轮 tokens」对不上）；
- ``model``：agent 档将要使用的模型名（与 ``llm_providers.route`` 同源的配置解析）；
- ``latency_ms``：本轮上游耗时合计（决策 + 叙事含重试，即 ``ctx.llm_ms``）。

边界
----
- 会话累计拿不到 DB（离线直调 / 单测 new 出来的游离对象）→ 省略该字段，不写 0
  （前端「无数据留空，不显示 0」）；
- 零模型调用的轮次（输入侧护栏拦截）**不调 attach**：那一轮没有 usage 可言，写个
  全 0 的字段只会让前端多渲染一个假数字。
"""

from typing import Any, Optional

from sqlalchemy import func
from sqlalchemy.orm import object_session

from app.domains.agent.models import AgentTrace


def session_tokens(session: Any) -> Optional[int]:
    """该会话累计 token（``agent_trace`` 求和，含本轮）；拿不到 DB 返回 None。"""
    orm = object_session(session)
    if orm is None:
        return None
    try:
        # autoflush=False（core/database.py）：不显式 flush，本轮刚 add 的 trace 查不到
        orm.flush()
        total = (
            orm.query(func.coalesce(func.sum(AgentTrace.tokens), 0))
            .filter(AgentTrace.session_id == session.session_id)
            .scalar()
        )
    except Exception:  # noqa: BLE001 — 用量展示是旁路，算不出来就不写该字段
        return None
    return int(total or 0)


def attach(envelope: dict, ctx: Any) -> dict:
    """给 turn 信封补用量元数据（原地写并返回同一对象；ctx 即 ``_TurnContext``）。

    只在**真发生过模型调用**的轮次调用（result / clarify / error / cancelled）。
    """
    from app.services.ai_recognizer import llm, llm_providers

    usage = getattr(ctx, 'usage', None) or {}
    envelope['usage'] = {'tokens': int(usage.get('tokens', 0)), 'cached': int(usage.get('cached', 0))}
    envelope['model'] = llm_providers.agent_model_name(llm.ARK_MODEL_AGENT)
    envelope['latency_ms'] = int(getattr(ctx, 'llm_ms', 0) or 0)
    total = session_tokens(ctx.session)
    if total is not None:
        envelope['session_tokens'] = total
    return envelope


__all__ = ['attach', 'session_tokens']
