# -*- coding: utf-8 -*-
"""能力目录聚合的单测（#3742）。

守卫三条：
1. 工具 key 都在 TOOLS_METADATA、Skill key 都在 Registry——「展示名 = 真实可调用名」；
2. arg_mode 从 schema 派生（零参数 none / 标的 inline）、triggers 非空；
3. 分组、is_new、摘要计数正确；清单确定性（两次构建逐字相同）。
"""

from app.services.ai_recognizer import capability_catalog as cc
from app.services.ai_recognizer.skills_bridge import get_registry
from app.services.ai_recognizer.tool_visibility import declared_non_public, is_catalog_visible
from app.services.ai_recognizer.tools import TOOLS_METADATA


def test_every_tool_key_is_registered():
    """清单里的工具 key 必须能在 TOOLS_METADATA 找到（防「展示做不到的能力」）。

    可见性分层后，目录 = 注册表 − 非 public 工具；差集必须恰好是 declarations 里
    的非 public 工具（agent_only + internal 都仍注册表，只是不进目录）。不允许
    「展示了做不到的」也不允许「漏展示 public」。可见性声明长在各工具 spec 上，
    由 declared_non_public() 自动派生，无中央名单可漂移。
    """
    registered = {m['name'] for m in TOOLS_METADATA}
    caps = cc.build_capability_catalog()
    tool_keys = {c['key'] for c in caps if c['source'] == 'tool'}
    assert tool_keys <= registered  # 目录里的都能真实调用
    hidden = registered - tool_keys
    expected_hidden = {name for name in declared_non_public() if name in registered}
    assert hidden == expected_hidden, f'目录隐藏集合与可见性声明不符：{hidden ^ expected_hidden}'
    assert all(not is_catalog_visible(n) for n in hidden)


def test_every_skill_key_is_enabled():
    """清单里的 Skill key 必须都在启用的 Registry 里。"""
    enabled = {m.name for m in get_registry().list_enabled()}
    caps = cc.build_capability_catalog()
    skill_keys = {c['key'] for c in caps if c['source'] == 'skill'}
    assert skill_keys == enabled


def test_required_fields_present_and_triggers_nonempty():
    caps = cc.build_capability_catalog()
    required = {
        'key',
        'label',
        'hint',
        'group',
        'arg_mode',
        'arg_schema',
        'sample_ask',
        'triggers',
        'source',
        'boundary',
        'is_new',
        'icon_key',
        'requires_flag',
    }
    for cap in caps:
        assert required <= set(cap), f'{cap["key"]} 缺字段 {required - set(cap)}'
        assert cap['triggers'], f'{cap["key"]} 无触发词'
        assert cap['label'], f'{cap["key"]} 无标签'
        assert cap['group'] in cc.GROUP_LABELS, f'{cap["key"]} 分组非法'


def test_arg_mode_derived_from_schema():
    caps = {c['key']: c for c in cc.build_capability_catalog()}
    # 账户总览无必填参数 → none
    assert caps['get_assets_overview']['arg_mode'] == 'none'
    assert caps['get_assets_overview']['arg_schema'] == {}
    # 基金档案需 fund_code → inline，参数槽位是 fund（名称或代码都收）
    assert caps['get_fund_profile']['arg_mode'] == 'inline'
    assert caps['get_fund_profile']['arg_schema'] == {
        'params': [
            {'name': 'fund_code', 'kind': 'fund', 'required': True, 'description': '6 位基金代码，如 "110011"'},
        ],
        'symbol': 'fund_code',
    }
    # Skill 是分析框架 → none
    assert caps['good-business']['arg_mode'] == 'none'
    assert caps['good-business']['requires_flag'] == 'SKILLS_ENABLED'


def test_free_text_required_param_gets_text_mode():
    """必填的是自由文本（question/query）时不能再要求输基金代码（2026-12-20 实测的旧形态）。"""
    caps = {c['key']: c for c in cc.build_capability_catalog()}
    for key, param in (('query_macro_indicator', 'question'), ('ttfund_search', 'query')):
        cap = caps[key]
        assert cap['arg_mode'] == 'text', key
        assert cap['arg_schema']['symbol'] == param
        assert [p['kind'] for p in cap['arg_schema']['params']] == ['text']


def test_new_flags_cover_new_capabilities():
    caps = {c['key']: c for c in cc.build_capability_catalog()}
    assert caps['get_manager_tenure_returns']['is_new'] is True
    assert caps['get_fund_style']['is_new'] is True
    assert caps['good-business']['is_new'] is True
    assert caps['get_assets_overview']['is_new'] is False


def test_group_of_fund_tool_and_skill():
    caps = {c['key']: c for c in cc.build_capability_catalog()}
    assert caps['get_fund_profile']['group'] == cc.GROUP_FUND
    assert caps['get_assets_overview']['group'] == cc.GROUP_ACCOUNT
    assert caps['good-business']['group'] == cc.GROUP_ANALYSIS


def test_summary_counts_match():
    caps = cc.build_capability_catalog()
    summary = cc.catalog_summary(caps)
    assert summary['count'] == len(caps)
    assert sum(summary['by_group'].values()) == len(caps)


def test_catalog_is_deterministic():
    assert cc.build_capability_catalog() == cc.build_capability_catalog()


def test_first_sentence_truncation():
    assert cc._first_sentence('判断一门生意的自查清单：模式与护城河。') == '判断一门生意的自查清单'
    assert cc._first_sentence('') == ''
    assert len(cc._first_sentence('很长' * 100)) <= cc._HINT_MAX_CHARS + 1


def test_skill_label_uses_first_trigger_not_long_description():
    """Skill 短标签取 triggers[0]，不是整句 description（卡片标题要短）。"""
    caps = {c['key']: c for c in cc.build_capability_catalog()}
    assert caps['good-business']['label'] == '好生意'
    assert caps['capability-circle']['label'] == '能力圈'
    assert caps['good-business']['hint']  # 长句仍在 hint 里


def test_connector_label_has_no_duplicate_source_suffix():
    """连接器 label 不再带重复的（天天基金）后缀（来源已分节渲染）。"""
    caps = {c['key']: c for c in cc.build_capability_catalog()}
    for cap in caps.values():
        assert '（天天基金）' not in cap['label']
        assert '（MCP/' not in cap['label']


def test_hint_has_no_markdown_bold():
    """hint 不泄漏 markdown **强调符**（展示层是纯文本）。"""
    for cap in cc.build_capability_catalog():
        assert '**' not in cap['hint'], cap['key']


def test_exclude_skills_when_disabled():
    """SKILLS_ENABLED 关闭时剔除 Skill：关闭的框架不能展示成可点空入口。"""
    with_skills = cc.build_capability_catalog(include_skills=True)
    without = cc.build_capability_catalog(include_skills=False)
    assert any(c['source'] == 'skill' for c in with_skills)
    assert not any(c['source'] == 'skill' for c in without)
    assert all(c['source'] == 'tool' for c in without)
    # 工具条目不受影响
    assert {c['key'] for c in with_skills if c['source'] == 'tool'} == {c['key'] for c in without}


# ── 需连接字段（#1679）──────────────────────────────────────────────────────
def test_platform_credential_capabilities_never_require_connection():
    """平台自带 Token 的能力**不**挂 requires_connection（挂了会诱导用户去连不用连的服务）。"""
    caps = {c['key']: c for c in cc.build_capability_catalog()}
    for key in ('get_assets_overview', 'get_fund_profile', 'good-business'):
        assert caps[key]['requires_connection'] is None, key
        assert caps[key]['connected'] is True, key


def test_connector_capability_carries_ttfund_card():
    """天天基金（扫码登录连接器）6 个只读工具都标「需连接 ttfund」。"""
    caps = {c['key']: c for c in cc.build_capability_catalog()}
    cap = caps['ttfund_fund_detail']
    assert cap['requires_connection'] == 'ttfund'
    assert cap['connection_name'] == '天天基金'
    assert cap['provider_name'] == '天天基金'
    assert cap['connected'] is False, '无 user_id ⇒ 一律按未连接（不猜已连）'


def test_unconnected_entries_are_listed_not_hidden():
    """未连接**不隐藏条目**：隐藏 = 用户不知道有这能力 = 不会去连。"""
    caps = cc.build_capability_catalog()
    locked = [c for c in caps if c['requires_connection']]
    assert locked, '需连接的能力必须仍在清单里'
    assert all(c['connected'] is False for c in locked)
    assert 'ttfund_fund_detail' in {c['key'] for c in caps}


def test_connected_state_comes_from_user_id(monkeypatch):
    """给了 user_id 才读连接态（只读状态列）；没有连接态时保持 False，不猜。"""
    from unittest import mock

    with mock.patch('app.services.mcp.user_credentials.connected_providers', return_value=frozenset({'ttfund'})):
        caps = {c['key']: c for c in cc.build_capability_catalog(user_id=7)}
    assert caps['ttfund_fund_detail']['connected'] is True
    assert caps['get_assets_overview']['connected'] is True  # 平台凭据恒 True


def test_mcp_whitelist_entries_appear_in_catalog_when_loaded(monkeypatch):
    """**MCP 工具进能力目录**（#1679 缺口）：装载过就出现，且带「需连接」标记。

    MCP 工具是懒加载的（采样表 ∩ 白名单）。本目录显式走同一入口
    ``ensure_mcp_tools()``，于是冷进程也不再少这 42+15 条（本目录的 autouse
    fixture 把工具面钉空，故这里用 monkeypatch 造一条采样行走真装载链路）。
    """
    import json as _json

    from app.services.ai_recognizer import tools as tools_mod
    from app.services.ai_recognizer import tools_mcp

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
    try:
        caps = {c['key']: c for c in cc.build_capability_catalog()}
        assert 'queryStockPosition' in caps, 'MCP 白名单工具必须在能力目录里（不靠「跑过一轮对话」）'
        cap = caps['queryStockPosition']
        assert cap['requires_connection'] == 'tzzb'
        assert cap['connection_name'] == '同花顺投资账本'
        assert cap['provider_name'] == '同花顺投资账本'
        assert cap['group'] == cc.GROUP_EXTERNAL
        # scope 是上游账户内码（NON_TARGET_PARAMS 已分类）：用户填不出来，
        # 能力卡不该为它开输入框——由模型在对话里处理（2026-12-20 槽位化后的行为）。
        assert cap['arg_mode'] == 'none', '非目标必填参数不再当作标的就地填参'
    finally:
        tools_mod.TOOLS_METADATA[:] = [m for m in tools_mod.TOOLS_METADATA if m['name'] not in tools_mcp.MCP_TOOLS]
        for name in tools_mcp.MCP_TOOLS:
            tools_mod._FUNCTION_MAP.pop(name, None)
        tools_mcp._surface = []


def test_provider_name_mapping_and_nulls():
    """provider_name 派生：MCP 分域折叠译中文、连接器有提供商、自有/Skill 为 None。"""
    from app.services.mcp.token_policy import card_name

    assert cc._provider_name('SearchManagerViewpoint') == '且慢'
    assert cc._provider_name('ttfund_fund_detail') == '天天基金'
    # 分域别名折叠到 wind 卡
    assert card_name('wind_stock') == '万得'
    # 自有工具 / Skill 无外部提供商
    assert cc._provider_name('get_assets_overview') is None
    assert cc._provider_name('nonexistent_tool') is None

    caps = {c['key']: c for c in cc.build_capability_catalog()}
    assert caps['get_assets_overview']['provider_name'] is None
    if 'good-business' in caps:
        assert caps['good-business']['provider_name'] is None
