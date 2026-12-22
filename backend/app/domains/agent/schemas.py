# -*- coding: utf-8 -*-
# Author : imoyao
# Date : 2026/9/26
# File : schemas.py
"""账本精灵对话请求 schema（#1121 S1；S2 演进为服务端权威会话）."""

from typing import Literal, Optional

from pydantic import BaseModel, Field, model_validator

# turn_id 只需短且唯一：前端生成 UUIDv4，这里只挡住畸形 / 超长入参（它是注册表的键）
_TURN_ID_MAX_LEN = 64

# 单轮提问字符上限（2026-12-22 用户反馈「上千字照发，有成本问题」）。
# 为什么必须有：本字段此前零约束——实测前端填 3000 字发送按钮照常可点，
# 这一整段会连同账本上下文一起进上游模型，输入越长单轮 token 成本越高，
# 而账本问答的实际提问（「哪只基金最近回撤大」）长不到两位数。
# 口径：Python len()（Unicode 码点），与前端 utils/textLength 一致（D73）；
# 值必须与前端 AgentComposer 的 COMPOSER_MAX_CHARS 同值，否则前端放行、后端 422。
_MESSAGE_MAX_LEN = 2000

# 深度思考档位（D145）。三档而非开关两态：auto=保持服务端默认（今天的默认行为），
# fast=显式关（实测首字 27.7s→1.5s），deep=显式开（不依赖服务端默认——它随模型档变化）。
# 为什么要显式传 enabled 而不是「不传=开」：2026-11-17 换档实测证明服务端默认会变，
# 显式传参才可控。缺省 auto 保持旧客户端行为不变。
#
# 为什么定义在**接口层**（而不是 services 的映射模块）：档位是**对外契约**，
# 请求 schema 才是它的第一顺位主人；services 层的档位→上游两态映射从这里取值
# （services 依赖 domains 是合法方向，反过来不合法——见 guard_layer_direction）。
THINKING_MODES: tuple[str, ...] = ('auto', 'fast', 'deep')


class AgentChatRequest(BaseModel):
    """POST /api/agent/chat/ 请求体（S2：状态服务端持有，客户端只回传会话 id）.

    session_id 缺省 → 服务端生成新会话；提供但不存在 / 不属于当前用户 → 404
    （越权口径见 session_store.load_or_create）。旧字段（如 session_state）由
    pydantic 默认忽略，旧客户端平滑过渡；白名单校验（G3）仍在
    ``agent_loop.validate_session_state``，本层只做形状约束，避免两套规则漂移。

    turn_id（2026-12-01）：客户端为**本轮**生成的随机 id，可选。带上它之后取消
    可以按轮寻址，首轮（此时还没有 session_id）也能被取消；不传则退回按会话取消。

    thinking（2026-12-01，D145）：本轮的深度思考档位，可选，缺省 ``auto``
    （= 保持服务端默认，与本字段引入前完全一致，旧客户端平滑）。``fast`` 显式关
    思考、``deep`` 显式开思考——**为什么给用户三档而不是全局开关**：全局改环境变量
    会把所有用户钉在同一档且不可逆；逐轮给选才是「复杂问题才开思考」。
    实测（doubao 档）：开思考首字中位 27.7s、关思考 1.5s，且关思考后三小节结构
    / 子问覆盖 / 幻觉率均无退化（详见 docs/spec/decisions.md 的 D145）。
    """

    message: str = Field(
        default='',
        max_length=_MESSAGE_MAX_LEN,
        description='本轮用户输入（重新生成时可留空，服务端取原提问）',
    )
    session_id: Optional[str] = Field(default=None, description='会话 id（服务端生成；首轮不传，之后回带响应值）')
    goal: Optional[str] = Field(default=None, description='分析目标（仅新建会话时生效），缺省用默认目标')
    turn_id: Optional[str] = Field(
        default=None,
        max_length=_TURN_ID_MAX_LEN,
        description='本轮请求 id（客户端生成，随机且唯一）；用于取消端点按轮定向取消',
    )
    thinking: Optional[str] = Field(
        default=None,
        description='本轮深度思考档位：auto（缺省，保持服务端默认）/ fast（关思考，首字更快）/ deep（开思考）',
    )
    regenerate_id: Optional[str] = Field(
        default=None,
        max_length=_TURN_ID_MAX_LEN,
        description='重新生成的目标消息 id（#3760）：给出即按该消息的用户原话重跑一轮，旧回答进历史分支',
    )

    @model_validator(mode='after')
    def _check_regenerate(self):
        """重新生成必须有 session_id（会话是唯一能取到原提问的地方），且此时 message 可留空."""
        if self.regenerate_id is None:
            if not (self.message or '').strip():
                raise ValueError('message 不能为空')
            return self
        if not (self.session_id or '').strip():
            raise ValueError('重新生成必须带 session_id')
        return self

    @model_validator(mode='after')
    def _check_thinking(self):
        mode = (self.thinking or 'auto').strip().lower()
        if mode not in THINKING_MODES:
            raise ValueError(f'thinking 只能是 {"/".join(THINKING_MODES)} 之一')
        self.thinking = mode
        return self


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


class AgentFeedbackRequest(BaseModel):
    """POST /api/agent/feedback/ 请求体（#3758 P1：二元赞踩，不收文字原因）.

    ``session_id`` 必有且必须归属当前用户（越权 / 不存在一律 404，与 chat 同口径）；
    ``message_id`` 是前端 ChatMessage.id（#3757 起稳定，流式替换与历史回放都不换）。
    ``rating`` 只认 like / dislike —— 二元即用户拍板的全部范围，量表与文字原因都不做。
    """

    session_id: str = Field(..., min_length=1, max_length=36, description='所属会话 id')
    message_id: str = Field(..., min_length=1, max_length=64, description='消息稳定 id（前端分配）')
    rating: Literal['like', 'dislike'] = Field(..., description='二元评价：like / dislike')


class AgentFeedbackListQuery(BaseModel):
    """GET /api/agent/feedback/ 查询参数（读回，2026-12-19 用户「加上」）.

    一次性按**会话**取回本人在该会话里已表态的 `{message_id: rating}`，而不是
    每个按钮各查一次（一屏几十条消息就是几十个请求）。归属校验与写入同口径。
    """

    session_id: str = Field(..., min_length=1, max_length=36, description='要读回反馈的会话 id')


class AgentFeedbackWithdrawQuery(BaseModel):
    """DELETE /api/agent/feedback/ 查询参数（撤销赞踩，用户 2026-12-19 要求）.

    撤销只需要 `message_id`：唯一键是 `(user_id, message_id)`，`user_id` 取当前登录者
    ⇒ 他人的行匹配不上，归属天然收口（不必再带 session_id 做第二道校验）。
    """

    message_id: str = Field(..., min_length=1, max_length=64, description='要撤销反馈的消息稳定 id')
