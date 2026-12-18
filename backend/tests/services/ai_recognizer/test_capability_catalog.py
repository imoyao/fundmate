# -*- coding: utf-8 -*-
"""能力目录聚合的单测（#3742）。

守卫三条：
1. 工具 key 都在 TOOLS_METADATA、Skill key 都在 Registry——「展示名 = 真实可调用名」；
2. arg_mode 从 schema 派生（零参数 none / 标的 inline）、triggers 非空；
3. 分组、is_new、摘要计数正确；清单确定性（两次构建逐字相同）。
"""

from app.services.ai_recognizer import capability_catalog as cc
from app.services.ai_recognizer.skills_bridge import get_registry
from app.services.ai_recognizer.tools import TOOLS_METADATA


def test_every_tool_key_is_registered():
    """清单里的工具 key 必须能在 TOOLS_METADATA 找到（防「展示做不到的能力」）。"""
    registered = {m['name'] for m in TOOLS_METADATA}
    caps = cc.build_capability_catalog()
    tool_keys = {c['key'] for c in caps if c['source'] == 'tool'}
    assert tool_keys == registered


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
    # 基金档案需 fund_code → inline，且 symbol 标注为 fund_code
    assert caps['get_fund_profile']['arg_mode'] == 'inline'
    assert caps['get_fund_profile']['arg_schema'] == {'symbol': 'fund_code'}
    # Skill 是分析框架 → none
    assert caps['good-business']['arg_mode'] == 'none'
    assert caps['good-business']['requires_flag'] == 'SKILLS_ENABLED'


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
