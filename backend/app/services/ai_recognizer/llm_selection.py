# -*- coding: utf-8 -*-
"""本轮 LLM 选择的作用域（contextvar）与纯数据描述。

为什么不把用户选定的模型一路作为参数传给 agent_loop 的每个调用点：
决策 / 叙事 / 记忆压缩 / 技能等多处都调 ``call_llm(model=ARK_MODEL_AGENT)``，
逐点加参数会扩散到十几个签名，且容易漏一处导致同一轮里决策与叙事跑不同上游。
这里用 contextvar 在**一轮用户调用入口**绑定一次，``llm_providers.route`` 在
agent 档（``model == agent_default``）时读取并返回覆盖的 spec；纯文本作用域
（OCR 文本识别 / 摘要，``allow_text`` 置位）的缺省档也可读取覆盖，图片档与
显式模型档永不受影响（图片硬约束 ARK）。

线程模型：``chat_stream`` 每轮一个工作线程，绑定发生在该线程内（视图取好的纯值
spec 传入），contextvar 天然按线程隔离，不会串到别的用户。
"""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any, Optional

SYSTEM = 'system'
OPENROUTER_FREE = 'openrouter_free'
CUSTOM = 'custom'

SELECTION_KINDS = (SYSTEM, OPENROUTER_FREE, CUSTOM)

_ACTIVE: ContextVar[Optional[Any]] = ContextVar('agent_llm_provider', default=None)
# 纯文本作用域（OCR 文本识别 / 摘要）：允许缺省档路由读取用户覆盖；图片档永不置位。
_TEXT_SCOPE: ContextVar[bool] = ContextVar('agent_llm_text_scope', default=False)


@dataclass(frozen=True)
class Selection:
    """一次解析后的模型选择（纯值，可跨线程传给流式工作线程）。"""

    kind: str = SYSTEM
    label: str = '系统默认'
    model_id: str = ''
    config_id: Optional[int] = None
    spec: Optional[Any] = None  # ProviderSpec；system 档为 None

    @property
    def is_system(self) -> bool:
        return self.kind == SYSTEM


@contextmanager
def use_provider(spec: Optional[Any]):
    """在 with 块内把 agent 档路由到 ``spec``（None = 恢复系统默认）。"""
    token = _ACTIVE.set(spec)
    try:
        yield
    finally:
        _ACTIVE.reset(token)


def active_provider():
    """当前作用域内生效的覆盖 spec；系统默认档返回 None。"""
    return _ACTIVE.get()


def allow_text_scope() -> bool:
    """当前纯文本作用域是否允许缺省档读取用户覆盖。"""
    return _TEXT_SCOPE.get()


@contextmanager
def bind_selection(selection: Optional[Selection], *, allow_text: bool = False):
    """Selection → context manager（system 档不绑定任何覆盖）。

    ``allow_text`` 仅由纯文本场景置位；图片档保持 False，保证视觉硬约束不被绕过。
    """
    spec = selection.spec if selection is not None and selection.kind != SYSTEM else None
    token = _TEXT_SCOPE.set(bool(allow_text and spec is not None))
    try:
        with use_provider(spec):
            yield
    finally:
        _TEXT_SCOPE.reset(token)
