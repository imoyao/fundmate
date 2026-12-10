# -*- coding: utf-8 -*-
"""agent MCP 工具桥（tools_mcp）的行为钉子。

覆盖三件事：
1. **装载**：采样表 ∩ 白名单 → 注册表，schema 缺失/不可解析不暴露（宁缺勿编）；
2. **执行**：派发到 MCP transport、审计传参（capability 落 mcp_call_logs）、结果截断；
3. **筛选**：mcp 域命中时白名单工具进本轮清单，未装载的缺席不报错。

目录级 conftest 已把工具面钉空：本文件在测试体内覆盖 ``_build_surface`` /
``resolve_token`` 走假数据（不依赖真实采样与 Token）。
"""

import json
import time

import pytest

from app.services.ai_recognizer import tool_budget, tools_mcp
from app.services.ai_recognizer import tools as tools_mod
from app.services.mcp.credentials import DataScope


@pytest.fixture()
def mcp_env(monkeypatch):
    """给一次「有数据」的装载环境：假采样行 + 假 Token + 假 transport。

    结束后把注册表里的 MCP 条目清掉、工具面钉回空，不污染同进程其它用例。
    """
    from app.services.mcp import transport as transport_mod

    schema = {
        'type': 'object',
        'properties': {
            'fund_codes': {'type': 'array', 'items': {'type': 'string'}, 'description': '基金代码列表'},
            'window': {'type': ['string', 'null'], 'description': '可选窗口'},
        },
        'required': ['fund_codes'],
    }
    row = type(
        'Row',
        (),
        {
            'provider': 'qieman',
            'tool_name': 'GetFundsBackTest',
            'description': '基于基金列表进行回测分析。',
            'input_schema': json.dumps(schema, ensure_ascii=False),
        },
    )()
    calls: list = []

    class FakeTransport:
        def call_tool(self, tool, arguments, *, token, capability=None, scope=None):
            calls.append({'tool': tool, 'arguments': arguments, 'capability': capability, 'scope': scope})
            return 'x' * (tools_mcp.RESULT_CAP + 100)

    monkeypatch.setattr(tools_mcp, '_read_sampled_rows', lambda names: [row])
    monkeypatch.setattr(tools_mcp, 'resolve_token', lambda provider, scope: 'fake-token')
    monkeypatch.setattr(tools_mcp, '_transport_for', lambda provider, token: FakeTransport())
    monkeypatch.setattr(transport_mod, 'McpTransport', FakeTransport)  # 防御：防止误触真网
    monkeypatch.setattr(tools_mcp, '_surface', None)
    monkeypatch.setattr(tools_mcp, '_surface_at', 0.0)
    yield calls
    # 还原注册表与缓存（autouse 钉空 fixture 在各自用例前重新生效，这里是进程级清场）
    tools_mod.TOOLS_METADATA[:] = [m for m in tools_mod.TOOLS_METADATA if m['name'] not in tools_mcp.MCP_TOOLS]
    for name in tools_mcp.MCP_TOOLS:
        tools_mod._FUNCTION_MAP.pop(name, None)
    tools_mcp._surface = []
    tools_mcp._surface_at = time.monotonic()


def test_load_registers_whitelisted_tool_with_normalized_schema(mcp_env):
    metas = tools_mcp.ensure_mcp_tools()
    names = [m['name'] for m in metas]
    assert names == ['GetFundsBackTest']  # 采样表只有这一个白名单行
    meta = next(m for m in tools_mod.TOOLS_METADATA if m['name'] == 'GetFundsBackTest')
    # 类型归一：["string","null"] → "string"；required 保留
    assert meta['parameters']['properties']['window']['type'] == 'string'
    assert meta['parameters']['required'] == ['fund_codes']
    # 执行器已注册（ToolExecutor 按 _FUNCTION_MAP 派发）
    assert callable(tools_mod._FUNCTION_MAP['GetFundsBackTest'])


def test_schema_missing_or_unparsable_tool_not_exposed(mcp_env, monkeypatch):
    bad = type(
        'Row', (), {'provider': 'qieman', 'tool_name': 'SearchFunds', 'description': 'x', 'input_schema': '{}'}
    )()
    unparsable = type(
        'Row', (), {'provider': 'qieman', 'tool_name': 'GuessFundCode', 'description': 'x', 'input_schema': 'not-json'}
    )()
    monkeypatch.setattr(tools_mcp, '_read_sampled_rows', lambda names: [bad, unparsable])
    metas = tools_mcp.ensure_mcp_tools()
    assert metas == [], 'schema 缺失 / 不可解析的工具必须不暴露（宁缺勿编）'


def test_executor_dispatches_to_mcp_with_audit_and_truncates(mcp_env):
    tools_mcp.ensure_mcp_tools()
    result = tools_mod.ToolExecutor.run('GetFundsBackTest', {'fund_codes': ['110011'], 'junk_key': 1})
    assert result['status'] == 'error', 'schema 外参数必须被既有校验硬拒绝（防编造机制不因 MCP 桥失效）'
    assert '未知参数' in result['msg']

    ok = tools_mod.ToolExecutor.run('GetFundsBackTest', {'fund_codes': ['110011']})
    assert ok['status'] == 'success'
    calls = mcp_env
    assert calls[-1]['capability'] == 'GetFundsBackTest', 'capability 不传 = mcp_call_logs 审计静默丢失'
    assert calls[-1]['scope'] == DataScope.PLATFORM_PUBLIC
    assert '[结果已截断' in ok['data'], '超长结果必须截断并标注（叙事轮上下文保护）'


def test_mcp_domain_question_includes_loaded_tools(mcp_env):
    tools_mcp.ensure_mcp_tools()
    picked = [t['name'] for t in tool_budget.select_tools('帮我回测一下这个组合')]
    assert 'GetFundsBackTest' in picked
    # 与 MCP 无关的窄域提问不装 MCP 工具（线索窄而准）
    picked_fund = [t['name'] for t in tool_budget.select_tools('帮我看下 000001 的净值')]
    assert 'GetFundsBackTest' not in picked_fund


def test_token_missing_tool_skipped_with_warning(mcp_env, monkeypatch):
    from app.services.mcp.errors import McpTokenMissing

    def raise_missing(provider, scope):
        raise McpTokenMissing('未设置环境变量 QIEMAN_API_KEY', provider=provider)

    monkeypatch.setattr(tools_mcp, 'resolve_token', raise_missing)
    metas = tools_mcp.ensure_mcp_tools()
    assert metas == [], 'Token 不可用的工具不上工具面（避免模型调了必报错），但不静默——log warning 留痕'
