# -*- coding: utf-8 -*-
"""Skill 桥接层单测（#3731）：L0 注入 / use_skill 校验 / L1 包装 / plan skill 步骤 / trace。

不触网；Skill 包用 tmp_path 现造（不进仓库 packages/，首批内容由 #3732 落）。
"""

import pytest
import yaml

from app.domains.agent.models import AgentSession, AgentTrace
from app.services.ai_recognizer import (
    agent_loop,
    continuity,
    narrative_runner,
    plan_executor,
    prompt_time,
    skills_bridge,
    time_scope,
    tool_budget,
)
from app.services.ai_recognizer import llm as llm_mod
from app.services.ai_recognizer.tools import ToolExecutor
from app.services.skills import SkillRegistry


def _write_package(root, name, **overrides):
    """在 tmp 根目录造一个合法 Skill 包（knowledge 类型，runtime=none）。"""
    body = overrides.pop('body', '按检查清单逐项核对，只给分析视角，不给买卖结论。')
    meta = {
        'name': name,
        'version': '1.0.0',
        'description': '测试用分析框架',
        'kind': 'knowledge',
        'risk_tier': 'low',
        'triggers': ['框架'],
        'invocation': 'both',
        'requires_tools': [],
        'composes': [],
        'data_scope': 'none',
        'body_max_tokens': 2500,
        'runtime': 'none',
        'status': 'enabled',
        'availability': 'builtin',
        'publisher': 'fundmate',
        'source': {'repo': 'test/repo'},
    }
    meta.update(overrides)
    pkg = root / name
    pkg.mkdir(parents=True, exist_ok=True)
    text = '---\n' + yaml.safe_dump(meta, allow_unicode=True, sort_keys=False) + '---\n\n' + body
    (pkg / 'SKILL.md').write_text(text, encoding='utf-8')
    (pkg / 'SOURCE.md').write_text(
        '# 来源\n\n- repo: test/repo\n- commit: abc123\n- license: MIT\n- 改写说明: 测试夹具\n',
        encoding='utf-8',
    )
    return pkg


@pytest.fixture(autouse=True)
def _reset_skill_cache():
    skills_bridge.reset_cache()
    yield
    skills_bridge.reset_cache()


@pytest.fixture
def skill_env(monkeypatch, tmp_path):
    skills_bridge.reset_cache()
    root = tmp_path / 'packages'
    root.mkdir()
    monkeypatch.setattr(skills_bridge, 'PACKAGES_ROOT', root)
    monkeypatch.setenv('SKILLS_ENABLED', '1')
    yield root
    skills_bridge.reset_cache()


# ── L0 目录块：关闭零变化 / 注入位置 / 缓存 / 超预算降级 ──
def test_catalog_block_empty_when_disabled(skill_env, monkeypatch):
    _write_package(skill_env, 'good-business')
    monkeypatch.setenv('SKILLS_ENABLED', '0')
    assert skills_bridge.build_skill_catalog_block() == ''


def test_decision_prompt_byte_identical_when_disabled(skill_env, monkeypatch):
    """SKILLS_ENABLED=0：决策 prompt 与接入前逐字一致（零行为变化）。"""
    _write_package(skill_env, 'good-business')
    monkeypatch.setenv('SKILLS_ENABLED', '0')
    question = '分析我的收益'
    prompt = agent_loop._decision_system_prompt(question)
    head = (
        agent_loop.AGENT_SYSTEM_PROMPT
        + '\n'
        + agent_loop._L1_DATA_TRUTH
        + '\n'
        + continuity.RULES
        + tool_budget.CAPABILITY_PANORAMA
        + tool_budget.TOOL_LIST_HEADER
    )
    expected = (
        head
        + tool_budget.tool_catalog(question)
        + plan_executor.PLAN_INSTRUCTION
        + time_scope.period_table()
        + prompt_time.today_line()
    )
    assert prompt == expected
    assert '可用 Skill' not in prompt


def test_catalog_block_sits_after_tool_list_and_before_plan(skill_env):
    _write_package(skill_env, 'good-business')
    prompt = agent_loop._decision_system_prompt('分析我的收益')
    assert '可用 Skill' in prompt and 'good-business' in prompt
    assert prompt.index('可用工具清单') < prompt.index('可用 Skill') < prompt.index('多子问编排')
    # 「时间区间表」在 PLAN_INSTRUCTION 里被提前引用过，故用 rindex 定位真正的表头
    assert prompt.index('可用 Skill') < prompt.rindex('时间区间表') < prompt.index('今天是')


def test_catalog_block_is_cached_by_fingerprint(skill_env):
    _write_package(skill_env, 'good-business')
    first = skills_bridge.build_skill_catalog_block()
    second = skills_bridge.build_skill_catalog_block()
    assert first == second and first is second
    assert str(skills_bridge.PACKAGES_ROOT.resolve()) in skills_bridge._CATALOG_CACHE


def test_catalog_block_over_budget_degrades_to_empty(skill_env):
    # 11 个包 × 每行 >120 字符 → 总长必超 1200 预算
    for i in range(11):
        _write_package(skill_env, f'skill-{i:02d}', description='框' * 120, triggers=['框架'])
    assert skills_bridge.build_skill_catalog_block() == ''


# ── use_skill 动作校验 ──
def test_validate_rejects_when_disabled(skill_env, monkeypatch):
    _write_package(skill_env, 'good-business')
    monkeypatch.setenv('SKILLS_ENABLED', '0')
    decision = skills_bridge.validate_skill_action({'skill_name': 'good-business'})
    assert not decision.ok and decision.reject_reason == 'skills_disabled'


def test_validate_ok_loads_body(skill_env):
    _write_package(skill_env, 'good-business')
    decision = skills_bridge.validate_skill_action({'skill_name': 'good-business'})
    assert decision.ok and decision.skill is not None
    assert decision.skill.manifest.name == 'good-business'
    assert '检查清单' in decision.skill.body


def test_validate_rejects_unknown_skill(skill_env):
    decision = skills_bridge.validate_skill_action({'skill_name': 'not-exist'})
    assert not decision.ok and decision.reject_reason == 'unknown_skill'


def test_validate_rejects_disabled_skill(skill_env):
    _write_package(skill_env, 'good-business', status='disabled')
    decision = skills_bridge.validate_skill_action({'skill_name': 'good-business'})
    assert not decision.ok and decision.reject_reason == 'skill_disabled'


def test_validate_rejects_user_only_invocation(skill_env):
    _write_package(skill_env, 'good-business', invocation='user')
    decision = skills_bridge.validate_skill_action({'skill_name': 'good-business'})
    assert not decision.ok and decision.reject_reason == 'invocation_not_allowed'


def test_validate_rejects_missing_skill_name(skill_env):
    decision = skills_bridge.validate_skill_action({'skill_name': '  '})
    assert not decision.ok and decision.reject_reason == 'missing_skill_name'


def test_validate_rejects_already_used(skill_env):
    _write_package(skill_env, 'good-business')
    decision = skills_bridge.validate_skill_action({'skill_name': 'good-business'}, already_used=True)
    assert not decision.ok and decision.reject_reason == 'skill_already_used'


def test_validate_rejects_requires_tools_not_registered(skill_env):
    _write_package(skill_env, 'good-business', requires_tools=['tool_not_registered'])
    # 用未做工具子集校验的注册表绕过准入，直击校验器自身的 requires_tools 门禁
    registry = SkillRegistry.from_packages(skill_env, None)
    decision = skills_bridge.validate_skill_action({'skill_name': 'good-business'}, registry)
    assert not decision.ok and decision.reject_reason == 'missing_tools'


def test_compose_skill_prompt_carries_priority_note(skill_env):
    _write_package(skill_env, 'good-business')
    decision = skills_bridge.validate_skill_action({'skill_name': 'good-business'})
    prompt = skills_bridge.compose_skill_prompt(decision.skill)
    assert skills_bridge.PRIORITY_NOTE in prompt
    assert prompt.index(skills_bridge.PRIORITY_NOTE) < prompt.index('检查清单')


def test_record_skill_trace_noop_without_skill():
    assert skills_bridge.record_skill_trace(None) is None
    params = {'period': '90d'}
    assert skills_bridge.record_skill_trace(params) == params


def test_record_skill_trace_fields(skill_env):
    _write_package(skill_env, 'good-business')
    loaded = skills_bridge.validate_skill_action({'skill_name': 'good-business'}).skill
    params = skills_bridge.record_skill_trace({'period': '90d'}, loaded)
    assert params['period'] == '90d'
    assert params['skill_name'] == 'good-business'
    assert params['skill_version'] == '1.0.0'
    assert params['skill_source'] == 'test/repo'
    assert params['body_chars'] > 0
    rejected = skills_bridge.record_skill_trace(None, reject_reason='unknown_skill')
    assert rejected == {'reject_reason': 'unknown_skill'}


def test_parse_use_skill_action():
    out = agent_loop.parse_agent_action('{"action":"use_skill","skill_name":"good-business","reason":"x"}')
    assert out['action'] == 'use_skill' and out['skill_name'] == 'good-business'


# ── run_agent 集成：L1 注入 / 拒绝 / 同轮最多 1 个 / trace ──
def _contract_reply():
    return '【结论】x。\n【明细】y。\n【风险提示】暂无。'


def test_run_agent_use_skill_injects_l1_and_records_trace(db, skill_env, monkeypatch):
    _write_package(skill_env, 'good-business')
    replies = iter(
        [
            '{"action":"use_skill","skill_name":"good-business","reason":"按好生意框架分析"}',
            '{"action":"execute_tool","tool_name":"get_assets_overview","tool_params":{}}',
        ]
    )
    seen = {'decision': [], 'narrative': []}

    def fake(content, system_prompt, **kwargs):
        if kwargs.get('response_format'):
            seen['decision'].append((content[0]['text'], system_prompt))
            return next(replies)
        seen['narrative'].append(content[0]['text'])
        return _contract_reply()

    monkeypatch.setattr(llm_mod, 'call_llm', fake)
    sess = AgentSession(session_id='skill_ok', user_id=1)
    db.add(sess)
    db.flush()
    out = agent_loop.run_agent('用段永平的好生意框架看看我的持仓', sess)
    assert out['type'] == 'result'

    assert len(seen['decision']) == 2
    first_content, first_system = seen['decision'][0]
    assert '可用 Skill' in first_system and 'good-business' in first_system
    assert skills_bridge.PRIORITY_NOTE not in first_content
    second_content, _ = seen['decision'][1]
    assert skills_bridge.PRIORITY_NOTE in second_content and '检查清单' in second_content
    assert skills_bridge.PRIORITY_NOTE in seen['narrative'][0]

    db.flush()
    trace = db.query(AgentTrace).filter_by(session_id='skill_ok').one()
    assert trace.tool_name == 'get_assets_overview'
    assert trace.tool_params['skill_name'] == 'good-business'
    assert trace.tool_params['skill_version'] == '1.0.0'
    assert trace.tool_params['body_chars'] > 0


def test_run_agent_unknown_skill_rejected_without_executing_tool(skill_env, monkeypatch):
    replies = iter(
        [
            '{"action":"use_skill","skill_name":"ghost-skill","reason":"x"}',
            '{"action":"ask_clarification","missing_params":["fund_code"],"content":"想分析哪只基金？"}',
        ]
    )
    seen = []

    def fake(content, system_prompt, **kwargs):
        if kwargs.get('response_format'):
            seen.append(content[0]['text'])
            return next(replies)
        return _contract_reply()

    def boom(*args, **kwargs):
        raise AssertionError('未知 Skill 被拒后不得执行任何工具')

    monkeypatch.setattr(llm_mod, 'call_llm', fake)
    monkeypatch.setattr(ToolExecutor, 'run', staticmethod(boom))
    out = agent_loop.run_agent('用某个框架分析', AgentSession(session_id='skill_unknown', user_id=1))
    assert out['type'] == 'clarify'
    assert '未知 Skill' in seen[1]


def test_run_agent_skills_disabled_rejects_use_skill(skill_env, monkeypatch):
    _write_package(skill_env, 'good-business')
    monkeypatch.setenv('SKILLS_ENABLED', '0')
    replies = iter(
        [
            '{"action":"use_skill","skill_name":"good-business","reason":"x"}',
            '{"action":"ask_clarification","missing_params":["fund_code"],"content":"想分析哪只基金？"}',
        ]
    )
    seen = []

    def fake(content, system_prompt, **kwargs):
        if kwargs.get('response_format'):
            seen.append((content[0]['text'], system_prompt))
            return next(replies)
        return _contract_reply()

    monkeypatch.setattr(llm_mod, 'call_llm', fake)
    out = agent_loop.run_agent('用某个框架分析', AgentSession(session_id='skill_off', user_id=1))
    assert out['type'] == 'clarify'
    assert '可用 Skill' not in seen[0][1]
    assert '未开启' in seen[1][0]


def test_run_agent_second_use_skill_rejected_and_falls_back_to_clarify(skill_env, monkeypatch):
    _write_package(skill_env, 'good-business')
    replies = iter(
        [
            '{"action":"use_skill","skill_name":"good-business","reason":"x"}',
            '{"action":"use_skill","skill_name":"good-business","reason":"again"}',
            '{"action":"use_skill","skill_name":"good-business","reason":"still"}',
        ]
    )
    seen = []

    def fake(content, system_prompt, **kwargs):
        if kwargs.get('response_format'):
            seen.append(content[0]['text'])
            return next(replies)
        return _contract_reply()

    def boom(*args, **kwargs):
        raise AssertionError('连续 use_skill 不得执行工具')

    monkeypatch.setattr(llm_mod, 'call_llm', fake)
    monkeypatch.setattr(ToolExecutor, 'run', staticmethod(boom))
    out = agent_loop.run_agent('用某个框架分析', AgentSession(session_id='skill_twice', user_id=1))
    assert out['type'] == 'clarify'
    assert len(seen) == 3
    assert '已经加载过 1 个 Skill' in seen[2]


# ── plan_executor skill 步骤 ──
T1 = 'get_assets_overview'


def _runner(name, params, server_ctx=None):
    return {'status': 'success', 'data': {'rows': [{'symbol': 'A'}]}}


def test_plan_skill_step_loads_without_data_reference(skill_env):
    _write_package(skill_env, 'good-business')
    plan = [
        {'type': 'skill', 'skill_name': 'good-business'},
        {'tool': T1, 'tool_params': {}},
    ]
    result = plan_executor.execute({'action': 'execute_tool', 'plan': plan}, {}, None, _runner)
    assert result['status'] == 'success', result
    assert result['_plan']['tools'] == [T1]
    assert result['_skills'][0]['skill_name'] == 'good-business'
    assert len(result['data']['steps']) == 1
    # skill 命中信息并入最后一条 tool trace 参数
    last_step = result['_plan']['trace_steps'][-1]
    assert last_step['params']['skill_name'] == 'good-business'


def test_plan_skill_step_rejected_when_skills_disabled(skill_env, monkeypatch):
    _write_package(skill_env, 'good-business')
    monkeypatch.setenv('SKILLS_ENABLED', '0')
    plan = [{'type': 'skill', 'skill_name': 'good-business'}, {'tool': T1}]
    result = plan_executor.execute({'action': 'execute_tool', 'plan': plan}, {}, None, _runner)
    assert result['status'] == 'error' and 'skill 不可用' in result['msg']


def test_plan_params_from_cannot_reference_skill_step(skill_env):
    _write_package(skill_env, 'good-business')
    plan = [
        {'type': 'skill', 'skill_name': 'good-business'},
        {'tool': T1, 'params_from': 0},
    ]
    result = plan_executor.execute({'action': 'execute_tool', 'plan': plan}, {}, None, _runner)
    assert result['status'] == 'error' and '不得引用 skill 步骤' in result['msg']


def test_plan_from_step_placeholder_cannot_reference_skill_step(skill_env):
    _write_package(skill_env, 'good-business')
    plan = [
        {'type': 'skill', 'skill_name': 'good-business'},
        {'tool': T1, 'tool_params': {'symbol': {'$from_step': 0, 'path': 'rows.0.symbol'}}},
    ]
    result = plan_executor.execute({'action': 'execute_tool', 'plan': plan}, {}, None, _runner)
    assert result['status'] == 'error' and 'skill 步骤不产出数据引用' in result['msg']


def test_plan_allows_at_most_one_skill_step(skill_env):
    _write_package(skill_env, 'good-business')
    plan = [
        {'type': 'skill', 'skill_name': 'good-business'},
        {'type': 'skill', 'skill_name': 'good-business'},
        {'tool': T1},
    ]
    result = plan_executor.execute({'action': 'execute_tool', 'plan': plan}, {}, None, _runner)
    assert result['status'] == 'error' and '最多 1 个 skill' in result['msg']


def test_plan_skill_step_counts_toward_max_steps(skill_env):
    _write_package(skill_env, 'good-business')
    plan = [{'type': 'skill', 'skill_name': 'good-business'}] + [{'tool': T1}] * 4
    result = plan_executor.execute({'action': 'execute_tool', 'plan': plan}, {}, None, _runner)
    assert result['status'] == 'error' and '最多 4 步' in result['msg']


def test_plan_skill_step_rejects_tool_field(skill_env):
    _write_package(skill_env, 'good-business')
    plan = [{'type': 'skill', 'skill_name': 'good-business', 'tool': T1}]
    result = plan_executor.execute({'action': 'execute_tool', 'plan': plan}, {}, None, _runner)
    assert result['status'] == 'error' and '不得声明 tool' in result['msg']


# ── 叙事 prompt 的 Skill 上下文 ──
def test_narrative_prompt_omits_skill_context_by_default():
    prompt = narrative_runner.build_prompt(
        user_input='q', tool_name=T1, result={'data': {}}, data_json='{}', thinking_param=None
    )
    assert skills_bridge.PRIORITY_NOTE not in prompt


def test_narrative_prompt_includes_skill_context():
    prompt = narrative_runner.build_prompt(
        user_input='q',
        tool_name=T1,
        result={'data': {}},
        data_json='{}',
        thinking_param=None,
        skill_context=skills_bridge.PRIORITY_NOTE + '\n【Skill：good-business v1.0.0】\n正文',
    )
    assert skills_bridge.PRIORITY_NOTE in prompt and 'good-business' in prompt
