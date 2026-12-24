# -*- coding: utf-8 -*-
"""工具可见性分层守卫（2026-12-18，docs/spec/agent-tool-visibility.md）。

事故复盘：能力目录曾把 TOOLS_METADATA 全量渲染，查用户私有账本的同花顺工具、
连接器自发现元工具（华宝 list_apis/schema）都成了用户可点卡片；华泰经理评分卡
无参数裸调，用户拿天天基金 ID 填华泰内码，400 后被错误重试两次耗尽。

可见性声明长在各工具 spec 上（McpToolSpec / EtfToolSpec / ConnectorToolSpec），
默认 PUBLIC，判定层从 spec 自动派生。本测试钉住：
1. 判定派生正确：默认 public；非 public 来自各 spec 的 visibility 字段；
2. 具体事故工具确实被正确分层（同花顺私账本 / 华宝元工具 / 华泰经理）；
3. 三处边界：agent_only 不进目录但可调用；internal 仍在注册表（派生链完整），
   但目录 / 模型 prompt / 执行入口都拦（模型看不到、调不到）。
"""

from app.services.ai_recognizer import capability_catalog as cc
from app.services.ai_recognizer import tools as tools_mod
from app.services.ai_recognizer.tool_visibility import (
    ToolVisibility,
    declared_non_public,
    is_agent_visible,
    is_catalog_visible,
    visibility_of,
)


def test_default_visibility_is_public():
    assert visibility_of('get_assets_overview') is ToolVisibility.PUBLIC
    assert is_catalog_visible('get_assets_overview')
    assert is_agent_visible('get_assets_overview')


def test_non_public_declaration_only_contains_real_tools():
    """派生表里的每个名字都必须真实存在于某张 spec 白名单（防笔误/僵尸声明）。"""
    from app.services.ai_recognizer.tools_connector import CONNECTOR_TOOLS
    from app.services.ai_recognizer.tools_etf import ETF_TOOLS
    from app.services.ai_recognizer.tools_mcp import MCP_TOOLS
    from app.services.ai_recognizer.tools_resolve import RESOLVE_TOOLS

    whitelist = set(MCP_TOOLS) | set(ETF_TOOLS) | set(CONNECTOR_TOOLS) | set(RESOLVE_TOOLS)
    for name in declared_non_public():
        assert name in whitelist, f'{name} 被声明为非 public，但不在任何工具白名单里'


def test_agent_only_hidden_from_catalog_but_callable():
    catalog = {c['key'] for c in cc.build_capability_catalog() if c['source'] == 'tool'}
    for name, vis in declared_non_public().items():
        if vis is ToolVisibility.AGENT_ONLY:
            assert name not in catalog, f'{name} 是 agent_only，不应出现在能力目录'
            assert is_agent_visible(name), f'{name} 是 agent_only，Agent 仍须可调用'


def test_internal_hidden_from_catalog_prompt_and_execution():
    """internal 仍进注册表（派生链完整），但在目录/模型 prompt/执行三处边界被拦。"""
    from app.services.ai_recognizer.catalog_render import render_catalog
    from app.services.ai_recognizer.tools import ToolExecutor

    catalog = {c['key'] for c in cc.build_capability_catalog() if c['source'] == 'tool'}
    registered = {m['name'] for m in tools_mod.TOOLS_METADATA}
    for name, vis in declared_non_public().items():
        if vis is ToolVisibility.INTERNAL:
            assert name not in catalog, f'{name} 是 internal，不应出现在能力目录'
            assert name in registered, f'{name} 仍须在注册表（保持域表/标签/预算派生链完整）'
            assert not is_agent_visible(name)
            # 模型 prompt 里没有它的签名
            meta = next((m for m in tools_mod.TOOLS_METADATA if m['name'] == name), None)
            if meta is not None:
                assert name not in render_catalog([meta])
            # 执行入口直接拒绝
            out = ToolExecutor.run(name, {})
            assert out['status'] == 'error' and '不可调用' in out['msg']


def test_incident_tools_are_correctly_layered():
    """事故里暴露的三类工具，逐类钉住分层结论，防回退。"""
    # 同花顺账本私有数据查询：仅隐藏卡片，Agent 仍可调用
    for name in (
        'queryClearedPosition',
        'queryDayCalendarSummary',
        'queryDayProfitSummary',
        'queryFundAccount',
        'queryFundConfirmNav',
    ):
        assert visibility_of(name) is ToolVisibility.AGENT_ONLY
    # 华泰经理：需外部 ID，粗暴点卡必失败
    for name in ('htbr_manager_image', 'htbr_manager_viewpoint'):
        assert visibility_of(name) is ToolVisibility.AGENT_ONLY
    # 华宝元工具：系统自发现用，模型不可调用
    for name in ('fsfund_list_apis', 'fsfund_schema'):
        assert visibility_of(name) is ToolVisibility.INTERNAL


def test_internal_tools_remain_registered_for_derivation():
    """internal 工具仍在注册表与执行器映射里——派生链（域表/标签/预算）不断。"""
    for name in ('fsfund_list_apis', 'fsfund_schema'):
        assert name in tools_mod._FUNCTION_MAP


def test_visibility_declared_on_spec_not_parallel_table():
    """可见性是工具 spec 的字段（单一真源），新增工具默认 public，无需去别处登记。"""
    from app.services.ai_recognizer.tools_connector import CONNECTOR_TOOLS
    from app.services.ai_recognizer.tools_etf import ETF_TOOLS
    from app.services.ai_recognizer.tools_mcp import MCP_TOOLS

    for tool_map in (MCP_TOOLS, ETF_TOOLS, CONNECTOR_TOOLS):
        for name, spec in tool_map.items():
            # 每个 spec 都直接带 visibility 字段（NamedTuple 定义保证），不依赖外部表。
            assert hasattr(spec, 'visibility'), f'{name} 的 spec 没有 visibility 字段'
            assert spec.visibility in tuple(ToolVisibility)
