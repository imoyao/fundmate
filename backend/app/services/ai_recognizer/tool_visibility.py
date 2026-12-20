# -*- coding: utf-8 -*-
"""工具可见性：**声明长在工具自己身上，判定从工具定义自动派生**（2026-12-18 治理）。

背景：能力目录曾把 ``TOOLS_METADATA`` 全量渲染成用户可点卡片，导致查用户私有账本
的同花顺工具、连接器自发现元工具（华宝 list_apis/schema）都暴露给用户；用户点了
又调不通/调出来与预期不符。根因是「工具能调用」与「用户该看见」没有分离。

三层可见性（详见 docs/spec/agent-tool-visibility.md）：
- ``public``（默认对外可见）：能力目录可见可点 + Agent 可调用；
- ``agent_only``：能力目录不展示，但 Agent 可按自然语言调用（私有数据查询 / 需外部 ID）；
- ``internal``：注册表保留（派生链完整），但模型 prompt 不渲染、执行入口拒绝，模型不可调用。

为什么是「spec 字段」而不是「中央名单 / 平行表」
--------------------------------------------------
两类失败设计都在历史上出现过：
1. 中央黑名单：维护者新增外部工具时若忘了登记，默认 public 静默泄漏，守卫以名单为真源
   发现不了漏登；
2. 平行声明表（每个工具模块一张）：仍是「加工具 + 加声明」两处编辑，会漂移。

最终设计把 ``visibility`` 做成工具 spec（``McpToolSpec`` / ``EtfToolSpec`` /
``ConnectorToolSpec``）的字段，默认 ``PUBLIC``：
- 新增工具时可见性**天然随定义走**——普通工具什么都不用写（默认 public），
  敏感工具就在**它自己的那一行**标 ``AGENT_ONLY`` / ``INTERNAL``，只有一处；
- 本模块只做派生（遍历三张 spec 表读字段），不维护任何第二份名单；
- 自有域工具（fund/macro/advisor/transactions/账户级）是策展过的只读分析工具，
  不在外部 spec 表里，默认 public，无需声明。

判定函数保持 name-based：``render_catalog`` / ``ToolExecutor.run`` 只有工具名也能判定。
惰性 import spec 表是为了避开 ai_recognizer 包内循环依赖（tools → tool_visibility → tools_*）。
"""

from __future__ import annotations

from enum import Enum
from functools import lru_cache


class ToolVisibility(str, Enum):
    PUBLIC = 'public'
    AGENT_ONLY = 'agent_only'
    INTERNAL = 'internal'


@lru_cache(maxsize=1)
def _declared() -> dict[str, ToolVisibility]:
    """从四张工具 spec 表派生「非 public」映射（进程内缓存，单一真源的唯一读点）。

    第四张是 ``tools_resolve.RESOLVE_TOOLS``（2026-12-20）：``resolve_target`` 是
    「工具的工具」，模型必须看得见、用户能力卡不该出现，正是 ``agent_only`` 的定义。
    """
    from app.services.ai_recognizer.tools_connector import CONNECTOR_TOOLS
    from app.services.ai_recognizer.tools_etf import ETF_TOOLS
    from app.services.ai_recognizer.tools_mcp import MCP_TOOLS
    from app.services.ai_recognizer.tools_resolve import RESOLVE_TOOLS

    out: dict[str, ToolVisibility] = {}
    for tool_map in (MCP_TOOLS, ETF_TOOLS, CONNECTOR_TOOLS, RESOLVE_TOOLS):
        for name, spec in tool_map.items():
            vis = getattr(spec, 'visibility', ToolVisibility.PUBLIC)
            if vis is not ToolVisibility.PUBLIC:
                out[name] = vis
    return out


def declared_non_public() -> dict[str, ToolVisibility]:
    """所有显式声明为非 public 的工具（只读快照；守卫测试据此校验分层）。"""
    return dict(_declared())


def visibility_of(name: str) -> ToolVisibility:
    """工具可见性；未声明者（含自有域工具）默认 public。"""
    return _declared().get(name, ToolVisibility.PUBLIC)


def is_catalog_visible(name: str) -> bool:
    """是否进用户可见的能力目录（可点卡片）。"""
    return visibility_of(name) is ToolVisibility.PUBLIC


def is_agent_visible(name: str) -> bool:
    """是否对模型可见、可调用。internal 为 False（prompt 与执行两处边界拦截）。"""
    return visibility_of(name) is not ToolVisibility.INTERNAL


def clear_cache() -> None:
    """spec 表在测试里被替换后调用，清掉派生缓存。"""
    _declared.cache_clear()


__all__ = [
    'ToolVisibility',
    'clear_cache',
    'declared_non_public',
    'is_agent_visible',
    'is_catalog_visible',
    'visibility_of',
]
