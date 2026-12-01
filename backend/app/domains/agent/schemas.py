# -*- coding: utf-8 -*-
# Author : imoyao
# Date : 2026/9/26
# File : schemas.py
"""账本精灵对话请求 schema（#1121 S1；S2 演进为服务端权威会话）."""

from typing import Optional

from pydantic import BaseModel, Field, model_validator

# turn_id 只需短且唯一：前端生成 UUIDv4，这里只挡住畸形 / 超长入参（它是注册表的键）
_TURN_ID_MAX_LEN = 64


class AgentChatRequest(BaseModel):
    """POST /api/agent/chat/ 请求体（S2：状态服务端持有，客户端只回传会话 id）.

    session_id 缺省 → 服务端生成新会话；提供但不存在 / 不属于当前用户 → 404
    （越权口径见 session_store.load_or_create）。旧字段（如 session_state）由
    pydantic 默认忽略，旧客户端平滑过渡；白名单校验（G3）仍在
    ``agent_loop.validate_session_state``，本层只做形状约束，避免两套规则漂移。

    turn_id（2026-12-01）：客户端为**本轮**生成的随机 id，可选。带上它之后取消
    可以按轮寻址，首轮（此时还没有 session_id）也能被取消；不传则退回按会话取消。
    """

    message: str = Field(..., description='本轮用户输入')
    session_id: Optional[str] = Field(default=None, description='会话 id（服务端生成；首轮不传，之后回带响应值）')
    goal: Optional[str] = Field(default=None, description='分析目标（仅新建会话时生效），缺省用默认目标')
    turn_id: Optional[str] = Field(
        default=None,
        max_length=_TURN_ID_MAX_LEN,
        description='本轮请求 id（客户端生成，随机且唯一）；用于取消端点按轮定向取消',
    )


class AgentCancelRequest(BaseModel):
    """POST /api/agent/chat/cancel/ 请求体（#1714 协作式取消）.

    两种寻址，**至少要给一个**：
    - ``turn_id``：本轮请求 id（推荐）。首轮也能取消，且不受「置位早于开跑」限制；
    - ``session_id``：会话 id（旧客户端兼容路径），只取消本轮开始之后置位的标志。

    标志为一次性：由 run_agent 入口 / finally 清理；无在跑轮次时设置的标志
    由下一次对话入口清掉（见 ai_recognizer/cancellation.py 生命周期说明）。
    """

    session_id: Optional[str] = Field(default=None, description='要取消的会话 id')
    turn_id: Optional[str] = Field(
        default=None,
        max_length=_TURN_ID_MAX_LEN,
        description='要取消的本轮请求 id（与 chat 请求带入的 turn_id 一致）',
    )

    @model_validator(mode='after')
    def _require_one_target(self):
        if not (self.session_id or '').strip() and not (self.turn_id or '').strip():
            raise ValueError('session_id 与 turn_id 至少要给一个')
        return self
