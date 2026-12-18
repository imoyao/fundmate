# -*- coding: utf-8 -*-
"""历史决策 trace 的只读出口（D176）：把 ORM 行投影成可下发的最小结构。

放在 services 而不是 views：视图层只做「归属校验 → 调服务 → 组信封」，
查询与序列化都在这里（`check_view_thickness` 的 orm_queries 仍为 0）。

不返回工具返回值原文——`agent_trace` 本就不存返回值，这里也只投影
既有列（参数入库前已脱敏），避免历史回放成为新的数据出口。
"""

from app.domains.agent.models import AgentTrace

TRACE_LIMIT = 200


def session_trace_rows(db, session_id: str, limit: int = TRACE_LIMIT) -> list:
    """按时间正序返回该会话的决策时间轴；空列表表示「该轮之前没有 trace」。"""
    rows = (
        db.query(AgentTrace)
        .filter_by(session_id=session_id)
        .order_by(AgentTrace.id.asc())
        .limit(limit)
        .all()
    )
    return [
        {
            'id': r.id,
            'turn': r.turn,
            'intent': r.intent,
            'tool_name': r.tool_name,
            # 入库前已由 agent_loop._redact_params 脱敏；这里只兜底 None
            'tool_params': r.tool_params or {},
            'latency_ms': r.latency_ms,
            'tokens': r.tokens or 0,
            'status': r.status,
            'blocked': bool(r.blocked),
            'guard_hits': r.guard_hits or [],
            'created_at': r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]
