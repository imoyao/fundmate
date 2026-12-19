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
    monkeypatch.setattr(tools_mcp, 'resolve_token', lambda provider, scope, user_id=None: 'fake-token')
    monkeypatch.setattr(tools_mcp, '_transport_for', lambda provider, token, user_id=None: FakeTransport())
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
    """平台 Token 不可用 **且** 用户不可自己连的 provider ⇒ 不上工具面。

    判据是「有没有可能拿到凭据」（``tools_mcp_support.credential_possible``）：用户可连接的服务
    （且慢 / 万得 / 同花顺）即使平台没配也要上工具面——用户连了就能用；
    只有用户连不了、平台也没配的 provider 才是「调了必报错」，此时才隐藏。
    """
    from app.services.mcp.errors import McpTokenMissing

    def raise_missing(provider, scope, user_id=None):
        raise McpTokenMissing('未设置环境变量 QIEMAN_API_KEY', provider=provider)

    monkeypatch.setattr(tools_mcp, 'resolve_token', raise_missing)
    monkeypatch.setattr(tools_mcp, 'credential_possible', lambda provider: False)
    metas = tools_mcp.ensure_mcp_tools()
    assert metas == [], 'Token 不可用的工具不上工具面（避免模型调了必报错），但不静默——log warning 留痕'


# ── B2（万得直连域接桥 + 白名单扩容）────────────────────────────────────


def test_whitelist_names_do_not_collide_with_builtin():
    """表面名与自有工具撞名 = 执行器映射被覆盖（B2 实测踩过）。

    碰撞的两条（get_fund_performance / get_fund_holdings）必须用 wind_ 前缀表面名
    + upstream 字段翻译回上游真名。新增白名单条目撞名 → 红。
    """
    builtin = {m['name'] for m in tools_mod.TOOLS_METADATA}
    for name, spec in tools_mcp.MCP_TOOLS.items():
        assert name not in builtin, f'白名单表面名 {name} 与自有工具撞名，执行器映射会被覆盖'
        if spec.upstream:
            assert spec.upstream != name, f'{name} 声明了 upstream 却与表面名相同，翻译形同虚设'


def test_wind_entries_provider_and_scope():
    """万得条目全部指向直连三域、公开市场 scope；聚合网关域（wind）不接（无上游 schema）。"""
    wind_keys = [n for n, s in tools_mcp.MCP_TOOLS.items() if s.provider.startswith('wind')]
    assert wind_keys, '万得直连域条目缺失'
    for name in wind_keys:
        spec = tools_mcp.MCP_TOOLS[name]
        assert spec.provider in ('wind_stock', 'wind_fund', 'wind_index'), name
        assert spec.scope == DataScope.PUBLIC_MARKET, name
    assert all(s.provider != 'wind' for s in tools_mcp.MCP_TOOLS.values()), '聚合网关域不得接桥'


def test_renamed_tool_matches_sampled_row_by_upstream_name(mcp_env, monkeypatch):
    """采样表存上游真名（tools/list 原文）：表面名 ≠ 真名时必须按 upstream 匹配。

    B2 冒烟实测：按表面名匹配会让 wind_ 前缀的两条工具静默不装载（38/40 假象）。
    """
    schema = json.dumps({'type': 'object', 'properties': {'question': {'type': 'string'}}, 'required': ['question']})
    rows = [
        type(
            'Row',
            (),
            {'provider': 'wind_fund', 'tool_name': 'get_fund_performance', 'description': 'x', 'input_schema': schema},
        )(),
    ]
    monkeypatch.setattr(tools_mcp, '_read_sampled_rows', lambda names: rows)
    metas = tools_mcp.ensure_mcp_tools()
    assert [m['name'] for m in metas] == ['wind_get_fund_performance'], '表面名装载、按上游真名匹配采样行'


def test_executor_translates_upstream_name(mcp_env, monkeypatch):
    """表面名 ≠ 上游真名时，派发与审计都用上游真名（tools/call 才能命中）。"""
    schema = json.dumps({'type': 'object', 'properties': {'question': {'type': 'string'}}, 'required': ['question']})
    rows = [
        type(
            'Row',
            (),
            {
                'provider': 'wind_fund',
                'tool_name': 'get_fund_performance',  # 采样表存上游真名（见 test_renamed_tool_*）
                'description': 'x',
                'input_schema': schema,
            },
        )(),
    ]
    monkeypatch.setattr(tools_mcp, '_read_sampled_rows', lambda names: rows)
    tools_mcp.ensure_mcp_tools()
    result = tools_mod.ToolExecutor.run('wind_get_fund_performance', {'question': '110011 近一年业绩'})
    assert result['status'] == 'success'
    assert mcp_env[-1]['tool'] == 'get_fund_performance', '派发必须翻译回上游真名'
    assert mcp_env[-1]['capability'] == 'get_fund_performance', '审计 capability 用上游真名'


def test_index_fundamentals_summary_requires_explicit_index_code():
    """指数估值工具的白名单说明必须要求显式指数代码。

    2026-12-19 真机：question 写「隆基绿能所属行业指数（光伏产业指数）」被 Wind 上游
    误解析成工业指数 882003.WI；实测同一工具带 931151.CSI 才能命中光伏产业。
    """
    summary = tools_mcp.MCP_TOOLS['get_index_fundamentals'].summary
    assert '指数代码' in summary
    assert '931151.CSI' in summary


def test_market_cues_hit_mcp_domain():
    """B2 行情族线索：个股/指数/估值类提问命中 mcp 域（协鑫集成 vs 行业类归因入口）。"""
    for question in (
        '协鑫集成基本面怎么样',
        '光伏产业指数估值分位多少',
        '002506 近三月日K',
        '它和行业指数的涨跌幅差多少',
    ):
        assert 'mcp' in tool_budget.matched_domains(question), question
    # 与行情无关的提问不误命中（线索窄而准）
    assert 'mcp' not in tool_budget.matched_domains('帮我看看这个月的餐饮预算')


# ── 用户 Token 优先（#1679）────────────────────────────────────────────────


def _mcp_env_with_tzzb(monkeypatch, calls):
    """给一条同花顺白名单采样行 + 可控的 resolve_token（记下 user_id）。"""
    import json as _json

    schema = _json.dumps(
        {'type': 'object', 'properties': {'scope': {'type': 'string'}}, 'required': ['scope']},
        ensure_ascii=False,
    )
    row = type(
        'Row',
        (),
        {
            'provider': 'tzzb',
            'tool_name': 'queryStockPosition',
            'description': '查股票持仓',
            'input_schema': schema,
        },
    )()
    monkeypatch.setattr(tools_mcp, '_read_sampled_rows', lambda names: [row])
    monkeypatch.setattr(tools_mcp, '_surface', None)
    monkeypatch.setattr(tools_mcp, '_surface_at', 0.0)

    def fake_resolve(provider, scope, user_id=None):
        calls.append({'provider': provider, 'scope': scope, 'user_id': user_id})
        return f'token-of-{user_id}' if user_id is not None else 'platform-token'

    monkeypatch.setattr(tools_mcp, 'resolve_token', fake_resolve)
    monkeypatch.setattr(
        tools_mcp, '_transport_for', lambda provider, token, user_id=None: _RecordingTransport(token, calls)
    )


class _RecordingTransport:
    def __init__(self, token, calls):
        self._token = token
        self._calls = calls

    def call_tool(self, tool, arguments, *, token, capability=None, scope=None):
        self._calls.append({'tool': tool, 'arguments': arguments, 'token': token, 'capability': capability})
        return 'ok'


@pytest.fixture()
def clean_surface():
    yield
    tools_mod.TOOLS_METADATA[:] = [m for m in tools_mod.TOOLS_METADATA if m['name'] not in tools_mcp.MCP_TOOLS]
    for name in tools_mcp.MCP_TOOLS:
        tools_mod._FUNCTION_MAP.pop(name, None)
    tools_mcp._surface = []
    tools_mcp._surface_at = time.monotonic()


def test_executor_uses_user_token_when_user_id_injected(monkeypatch, clean_surface):
    """有 user_id（服务端权威注入）⇒ 用户的 Token，不是平台的（#1679 的核心）。"""
    calls = []
    _mcp_env_with_tzzb(monkeypatch, calls)
    tools_mcp.ensure_mcp_tools()

    result = tools_mod.ToolExecutor.run('queryStockPosition', {'scope': 'fund'}, server_ctx={'user_id': 7})

    assert result['status'] == 'success'
    resolve = next(c for c in calls if 'scope' in c and 'provider' in c)
    assert resolve['user_id'] == 7
    call = next(c for c in calls if 'tool' in c)
    assert call['token'] == 'token-of-7', '必须是用户自己的 Token'


def test_executor_strips_internal_ctx_from_upstream_arguments(monkeypatch, clean_surface):
    """内部上下文键（user_id）**不进上游入参**：它是我们的授权结果，不是上游参数。"""
    calls = []
    _mcp_env_with_tzzb(monkeypatch, calls)
    tools_mcp.ensure_mcp_tools()

    tools_mod.ToolExecutor.run('queryStockPosition', {'scope': 'fund'}, server_ctx={'user_id': 7})

    call = next(c for c in calls if 'tool' in c)
    assert call['arguments'] == {'scope': 'fund'}, call['arguments']


def test_executor_returns_guidance_when_user_not_connected(monkeypatch, clean_surface):
    """用户没连 ⇒ 成功信封给引导（「去哪连」），不把整轮打成 error。"""
    import json as _json

    from app.services.mcp.errors import McpUserTokenMissing

    calls = []
    _mcp_env_with_tzzb(monkeypatch, calls)

    asked = []

    def raise_missing(provider, scope, user_id=None):
        asked.append({'provider': provider, 'user_id': user_id})
        raise McpUserTokenMissing('用户尚未连接该服务', provider=provider)

    monkeypatch.setattr(tools_mcp, 'resolve_token', raise_missing)
    tools_mcp.ensure_mcp_tools()

    result = tools_mod.ToolExecutor.run('queryStockPosition', {'scope': 'fund'}, server_ctx={'user_id': 7})

    assert result['status'] == 'success'
    payload = _json.loads(result['data'])
    assert payload['success'] is False
    assert '数据连接' in payload['guidance'], payload['guidance']
    assert asked and asked[0]['user_id'] == 7, '取凭据这一步必须带上 user_id（用户 Token 优先）'
    assert not any('tool' in c for c in calls), '未连接时不该打上游'


def test_executor_falls_back_to_platform_token_without_user(monkeypatch, clean_surface):
    """无 user_id（后台路径 / 老调用点）⇒ 平台 Token，行为与改动前一致。"""
    calls = []
    _mcp_env_with_tzzb(monkeypatch, calls)
    tools_mcp.ensure_mcp_tools()

    tools_mod.ToolExecutor.run('queryStockPosition', {'scope': 'fund'})

    call = next(c for c in calls if 'tool' in c)
    assert call['token'] == 'platform-token'
