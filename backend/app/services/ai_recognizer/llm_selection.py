# -*- coding: utf-8 -*-
"""本轮 LLM 选择的作用域（contextvar）与纯数据描述。

为什么不把用户选定的模型一路作为参数传给 agent_loop 的每个调用点：
决策 / 叙事 / 记忆压缩 / 技能等多处都调 ``call_llm(model=ARK_MODEL_AGENT)``，
逐点加参数会扩散到十几个签名，且容易漏一处导致同一轮里决策与叙事跑不同上游。
这里用 contextvar 在**一轮对话入口**绑定一次，``llm_providers.route`` 在
agent 档（``model == agent_default``）时读取并返回覆盖的 spec——OCR / 显式模型
档不受影响（图片硬约束 ARK）。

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


def bind_selection(selection: Optional[Selection]):
    """Selection → context manager（system 档不绑定任何覆盖）。"""
    spec = selection.spec if selection is not None and selection.kind != SYSTEM else None
    return use_provider(spec)
