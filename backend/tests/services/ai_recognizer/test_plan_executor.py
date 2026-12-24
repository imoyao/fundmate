# -*- coding: utf-8 -*-
"""P&E 最小编排单测（owner 裁定 D101）。

四条判据：
1. 无 plan 时逐键等价改造前的单工具路径（既有 47 条评估用例行为不变）；
2. 有 plan 时按序执行，参数引用占位由代码侧换成真实数值，决策轮模型看不到；
3. 非法 plan（未知工具 / 超步数 / 前向引用 / 路径不存在 / 中途失败）显式报错，
   不静默退化成「只答第一问」；
4. 每步落一条成功 execute_tool trace，序列能被 D3 的 evaluate_plan 判绿。
"""

import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services.ai_recognizer import agent_loop, plan_executor
from app.services.ai_recognizer.tools import TOOLS_METADATA

BACKEND_DIR = Path(__file__).resolve().parents[3]  # backend/tests/services/ai_recognizer/
_EVAL_SCRIPT = BACKEND_DIR / 'scripts' / 'agent_eval.py'

T1, T2, T3 = 'list_position_pnl', 'get_fund_nav', 'get_portfolio_performance'


def _tool_exists(name):
    return any(m['name'] == name for m in TOOLS_METADATA)


@pytest.fixture(scope='module')
def eval_module():
    if str(BACKEND_DIR) not in sys.path:
        sys.path.insert(0, str(BACKEND_DIR))
    spec = importlib.util.spec_from_file_location('agent_eval_for_plan_executor', _EVAL_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _out(data=None, status='success'):
    return {'status': status, 'data': data if data is not None else {'v': 1}}


def _collect_writer():
    rows = []

    def writer(session, **kwargs):
        rows.append(SimpleNamespace(**kwargs))

    return rows, writer


# ── 判据 1：单工具路径逐键等价 ────────────────────────────────────────────
def test_single_tool_returns_runner_result_unchanged():
    calls = []

    def runner(name, params, server_ctx=None):
        calls.append((name, params, server_ctx))
        return _out({'items': [{'symbol': 'A'}]})

    action = {'action': 'execute_tool', 'tool_name': T1, 'tool_params': {'days': 30}}
    result = plan_executor.execute(action, {'family_id': 1, 'days': 30}, {'family_id': 9}, runner)
    assert result == _out({'items': [{'symbol': 'A'}]})
    assert calls == [(T1, {'family_id': 1, 'days': 30}, {'family_id': 9})]
    assert '_plan' not in result, '单工具路径不得附加任何内部键'


def test_single_tool_prompt_helpers_are_byte_identical_to_before():
    result = _out({'v': 1})
    desc = next(m['description'] for m in TOOLS_METADATA if m['name'] == T1)
    assert plan_executor.describe(result, T1) == desc
    assert plan_executor.source_line(result, T1, '{"v": 1}') == (f'基于以下分析数据（来自工具 {T1}）：{{"v": 1}}\n')


def test_single_tool_writes_exactly_one_trace_with_same_args():
    rows, writer = _collect_writer()
    plan_executor.write_traces(
        writer,
        object(),
        _out(),
        tool_name=T1,
        tool_params={'days': 30},
        latency_ms=12,
        tokens=34,
        guard_hits=['r1'],
    )
    assert len(rows) == 1
    r = rows[0]
    assert (r.intent, r.status, r.tool_name) == ('execute_tool', 'result', T1)
    assert r.tool_params == {'days': 30}
    assert (r.latency_ms, r.tokens, r.guard_hits) == (12, 34, ['r1'])


def test_decision_system_prompt_exposes_plan_instruction():
    sys_prompt = agent_loop._decision_system_prompt()
    assert 'plan' in sys_prompt and '$from_step' in sys_prompt
    assert '不要凭空猜测任何数值' in sys_prompt
    # 时间口径按步声明：少这句，模型会把 period 只写在首步，后续步静默落到「全期」
    assert '按步各自声明' in sys_prompt and '不会替你传递时间窗' in sys_prompt
    # #3829：中文标签被当工具名、引用路径凭印象猜，曾让解析成功的内码喂不进下一步
    assert '注册名' in sys_prompt and '不要当工具名提交' in sys_prompt
    assert '引用 path 必须按被引用工具实际返回的字段写' in sys_prompt


# ── 判据 2：多步执行与代码侧参数注入 ──────────────────────────────────────
def _two_step_plan():
    return [
        {'tool': T1, 'tool_params': {}},
        {
            'tool': T2,
            'tool_params': {'symbol': {'$from_step': 0, 'path': 'items.0.symbol'}},
            'params_from': 0,
        },
    ]


def test_plan_runs_steps_in_order_and_injects_real_value():
    assert _tool_exists(T1) and _tool_exists(T2)
    seen = []

    def runner(name, params, server_ctx=None):
        seen.append((name, dict(params)))
        if name == T1:
            return _out({'items': [{'symbol': '000001', 'pnl': -12.5}]})
        return _out({'nav': 1.23, 'symbol': params.get('symbol')})

    result = plan_executor.execute({'action': 'execute_tool', 'plan': _two_step_plan()}, {}, None, runner)
    assert result['status'] == 'success'
    assert [name for name, _ in seen] == [T1, T2]
    assert seen[1][1]['symbol'] == '000001', '引用占位没有被上一步真实数值替换'
    assert [s['tool'] for s in result['data']['steps']] == [T1, T2]


def test_plan_injects_manager_personal_code_from_resolve_alias():
    """#3829：解析成功的 personalCode 必须能被 plan 第二步引用，不再报「引用路径不可解析」。"""
    assert _tool_exists(T1) and _tool_exists(T2)
    seen = []

    def runner(name, params, server_ctx=None):
        seen.append((name, dict(params)))
        if name == T1:
            return _out(
                {
                    'resolved': '101005205',
                    'personalCode': '101005205',
                    'resolvedPersonalCodes': ['101005205'],
                }
            )
        return _out({'ok': True, 'personalCodes': params.get('personalCodes')})

    plan = [
        {'tool': T1, 'tool_params': {}},
        {
            'tool': T2,
            'tool_params': {'personalCodes': {'$from_step': 0, 'path': 'personalCode'}},
            'params_from': 0,
        },
    ]
    result = plan_executor.execute({'action': 'execute_tool', 'plan': plan}, {}, None, runner)
    assert result['status'] == 'success'
    assert seen[1][1]['personalCodes'] == '101005205', '引用别名 personalCode 未注入第二步'


def test_plan_injects_field_from_json_string_tool_data():
    """工具返回 JSON 字符串（ETF/连接器/MCP 工具的真实形态）时，引用也能注入下一步。"""
    assert _tool_exists(T1) and _tool_exists(T2)
    seen = []

    def runner(name, params, server_ctx=None):
        seen.append((name, dict(params)))
        if name == T1:
            return _out(json.dumps({'resolved': '101005205', 'personalCode': '101005205'}))
        return _out({'ok': True, 'personalCodes': params.get('personalCodes')})

    plan = [
        {'tool': T1, 'tool_params': {}},
        {
            'tool': T2,
            'tool_params': {'personalCodes': {'$from_step': 0, 'path': 'personalCode'}},
            'params_from': 0,
        },
    ]
    result = plan_executor.execute({'action': 'execute_tool', 'plan': plan}, {}, None, runner)
    assert result['status'] == 'success'
    assert seen[1][1]['personalCodes'] == '101005205', 'JSON 字符串返回的字段未被注入第二步'


def test_injected_value_never_lands_in_trace_params():
    def runner(name, params, server_ctx=None):
        if name == T1:
            return _out({'items': [{'symbol': 'SECRET-VALUE'}]})
        return _out({'ok': True})

    result = plan_executor.execute({'action': 'execute_tool', 'plan': _two_step_plan()}, {}, None, runner)
    rows, writer = _collect_writer()
    plan_executor.write_traces(
        writer,
        object(),
        result,
        tool_name=T1,
        tool_params={},
        latency_ms=1,
        tokens=2,
        guard_hits=[],
    )
    serialized = json.dumps([r.tool_params for r in rows], ensure_ascii=False)
    assert 'SECRET-VALUE' not in serialized, '注入值不得写进 trace（只留模型给的结构占位）'


def test_first_step_keeps_collected_params_but_later_steps_do_not():
    seen = []

    def runner(name, params, server_ctx=None):
        seen.append((name, dict(params)))
        return _out({'items': [{'symbol': 'A'}]})

    plan_executor.execute({'action': 'execute_tool', 'plan': _two_step_plan()}, {'days': 90}, None, runner)
    assert seen[0][1].get('days') == 90, '首步应沿用 collected_params（既有工作内存语义）'
    assert 'days' not in seen[1][1], '后续步只认模型给的结构，不继承首步工作参数'


# ── 回归：跨轮工作内存不得让别轮工具报「未知参数」（2026-12-03 生产实测） ──────
def test_collected_params_only_inherit_keys_declared_by_the_tool():
    """上一问的 fund_code 不得并进下一问的工具参数（实测整轮「分析失败」的根因）。"""
    merged = plan_executor.inherit_params(T1, {'family_id': 1, 'fund_code': '023887'}, {'family_id': 1})
    assert merged == {'family_id': 1}


def test_model_supplied_params_are_not_filtered_so_unknown_keys_still_fail_closed():
    """反向保护：模型显式给的未知键必须原样交给校验器报错，不能被这条过滤吞掉。"""
    merged = plan_executor.inherit_params(T1, {}, {'family_id': 999, 'bogus': 1})
    assert merged == {'family_id': 999, 'bogus': 1}


def test_zero_arg_tool_drops_params_from_both_sources():
    assert plan_executor.inherit_params('get_market_temperature', {'fund_code': '023887'}, {}) == {}
    assert plan_executor.inherit_params('get_market_temperature', {}, {'fund_code': '023887'}) == {}


def test_plan_later_step_zero_arg_tool_receives_no_params():
    seen = []

    def runner(name, params, server_ctx=None):
        seen.append((name, dict(params)))
        return _out({'items': [{'symbol': 'A'}]})

    plan = [{'tool': T1}, {'tool': 'get_market_temperature', 'tool_params': {'fund_code': '023887'}}]
    result = plan_executor.execute({'action': 'execute_tool', 'plan': plan}, {}, None, runner)
    assert result['status'] == 'success'
    assert seen[1] == ('get_market_temperature', {})


def test_run_agent_drops_stale_collected_param_for_zero_arg_tool(monkeypatch):
    """端到端钉：上一轮存下 fund_code 后问「市场机会」，零参工具仍须成功执行。"""
    from app.domains.agent.models import AgentSession
    from app.services.ai_recognizer import llm as llm_mod

    seen = []

    def fake_llm(content, system_prompt, **kwargs):
        if kwargs.get('response_format'):
            return json.dumps(
                {'action': 'execute_tool', 'tool_name': 'get_market_temperature', 'tool_params': {}},
                ensure_ascii=False,
            )
        return '【结论】市场温度已核对。\n【明细】暂无。\n【风险提示】暂无。'

    def fake_run(name, params, server_ctx=None):
        seen.append((name, dict(params)))
        return {'status': 'success', 'data': {'composite_temperature': {'value': 42}}}

    monkeypatch.setattr(llm_mod, 'call_llm', fake_llm)
    monkeypatch.setattr(agent_loop.ToolExecutor, 'run', staticmethod(fake_run))
    monkeypatch.setattr(agent_loop, '_write_trace', lambda *a, **k: None)

    session = AgentSession(session_id='pe-zero-arg', user_id=1, state={'collected_params': {'fund_code': '023887'}})
    out = agent_loop.run_agent('现在市场机会怎么样', session)

    assert out['type'] == 'result'
    assert seen == [('get_market_temperature', {})]


def test_multi_step_prompt_helpers_cover_every_step():
    result = {
        'status': 'success',
        '_plan': {'tools': [T1, T2], 'trace_steps': [{'tool': T1, 'params': {}}, {'tool': T2, 'params': {}}]},
    }
    assert T1 in plan_executor.describe(result, T1) and T2 in plan_executor.describe(result, T1)
    line = plan_executor.source_line(result, T1, '{}')
    assert 'steps 数组按执行顺序' in line and '不要遗漏任何一步' in line


# ── 判据 3：非法 plan 显式报错，不静默丢子问 ──────────────────────────────
@pytest.mark.parametrize(
    'plan, needle',
    [
        ([{'tool': 'not_a_real_tool'}], '白名单'),
        ([{'tool': T1}, {'tool': T2}, {'tool': T3}, {'tool': T1}, {'tool': T2}], '最多'),
        ([{'tool': T1}, {'tool': T2, 'params_from': 1}], 'params_from'),
        ([{'tool': T1}, {'tool': T2, 'tool_params': []}], 'tool_params'),
        ('not-a-list', '必须是数组'),
    ],
)
def test_invalid_plan_is_rejected_before_any_tool_runs(plan, needle):
    called = []

    def runner(name, params, server_ctx=None):
        called.append(name)
        return _out()

    result = plan_executor.execute({'action': 'execute_tool', 'plan': plan}, {}, None, runner)
    assert result['status'] == 'error' and needle in result['msg']
    assert not called, '非法 plan 不得先跑一半工具'


def test_forward_ref_in_params_is_rejected():
    def runner(name, params, server_ctx=None):
        return _out({'items': [{'symbol': 'A'}]})

    plan = [{'tool': T1}, {'tool': T2, 'tool_params': {'symbol': {'$from_step': 1, 'path': 'x'}}}]
    result = plan_executor.execute({'action': 'execute_tool', 'plan': plan}, {}, None, runner)
    assert result['status'] == 'error' and '引用步骤越界' in result['msg']


def test_lazily_registered_tool_passes_whitelist(monkeypatch):
    """懒加载工具（MCP / connector）在 import 后才进注册表，校验必须认它。

    2026-12-16 实测 bug：``get_stock_basicinfo`` 由首决策轮的 ensure_mcp_tools
    注册进 TOOLS_METADATA，模型在 prompt 里看得见、plan 选了它，但 _TOOL_NAMES
    是 import 期快照，把它误判「不在白名单」。这里模拟同样的时机差。
    """
    late = 'tool_registered_after_import'
    monkeypatch.setattr(
        plan_executor,
        'TOOLS_METADATA',
        [*TOOLS_METADATA, {'name': late, 'description': 'late', 'parameters': {'properties': {}, 'required': []}}],
    )
    seen = []

    def runner(name, params, server_ctx=None):
        seen.append(name)
        return _out()

    result = plan_executor.execute({'action': 'execute_tool', 'plan': [{'tool': late}]}, {}, None, runner)
    assert result['status'] == 'success', result
    assert seen == [late]


def test_missing_ref_path_is_reported_not_silently_none():
    def runner(name, params, server_ctx=None):
        return _out({'items': [{'symbol': 'A'}]})

    plan = [{'tool': T1}, {'tool': T2, 'tool_params': {'symbol': {'$from_step': 0, 'path': 'rows.9.x'}}}]
    result = plan_executor.execute({'action': 'execute_tool', 'plan': plan}, {}, None, runner)
    assert result['status'] == 'error' and '路径不可解析' in result['msg']


def test_string_template_placeholder_is_rejected_with_actionable_hint():
    """占位写成 {{$from_step:0,path:x}} 这类文本模板时，错误必须点名正确写法。

    2026-11-11 真实数据 eval 实测：模型这么写 → 模板文本被当真实参数传给
    get_fund_nav → 报「symbol 类型不对」→ 模型看不出真因 → 连错两轮、整轮 0 步。
    """
    called = []

    def runner(name, params, server_ctx=None):
        called.append(name)
        return _out({'rows': [{'symbol': '000001'}]})

    plan = [{'tool': T1}, {'tool': T2, 'tool_params': {'symbol': '{{$from_step:0,path:rows.0.symbol}}'}}]
    result = plan_executor.execute({'action': 'execute_tool', 'plan': plan}, {}, None, runner)
    assert result['status'] == 'error'
    assert '第 2 步参数注入失败' in result['msg']
    assert 'JSON 对象' in result['msg'] and '$from_step' in result['msg'], result['msg']
    assert called == [T1], '占位格式错时不得把模板文本当真实参数传给工具'


def test_plain_string_param_without_ref_still_passes_through():
    """反向保护：普通字符串参数不得被这条判据误伤。"""
    seen = []

    def runner(name, params, server_ctx=None):
        seen.append(dict(params))
        return _out({'ok': True})

    plan = [{'tool': T1, 'tool_params': {'keyword': '沪深的净值走势'}}]
    result = plan_executor.execute({'action': 'execute_tool', 'plan': plan}, {}, None, runner)
    assert result['status'] == 'success'
    assert seen == [{'keyword': '沪深的净值走势'}]


def test_plan_instruction_pins_object_placeholder_and_full_example():
    text = plan_executor.PLAN_INSTRUCTION
    assert '"$from_step":0,"path":"rows.0.symbol"' in text
    assert '不要写成字符串' in text, '必须显式禁止把占位写成字符串'
    assert '{{ }}' in text, '必须显式禁止模板包裹形态（实测漂移就出在这）'
    assert '"action":"execute_tool","plan":[' in text, '缺少完整 plan 示例，模型只能凭猜'


def test_step_failure_aborts_plan_with_step_number():
    seen = []

    def runner(name, params, server_ctx=None):
        seen.append(name)
        if name == T1:
            return _out({'items': [{'symbol': 'A'}]})
        return {'status': 'error', 'msg': '上游超时'}

    result = plan_executor.execute({'action': 'execute_tool', 'plan': _two_step_plan()}, {}, None, runner)
    assert result['status'] == 'error' and '第 2 步' in result['msg'] and '上游超时' in result['msg']
    assert seen == [T1, T2]


def test_empty_plan_falls_back_to_single_tool():
    def runner(name, params, server_ctx=None):
        return _out({'ok': True})

    result = plan_executor.execute({'action': 'execute_tool', 'plan': [], 'tool_name': T1}, {}, None, runner)
    assert result == _out({'ok': True})


# ── 判据 4：每步一条 trace，序列能被 D3 evaluate_plan 判绿 ────────────────
def test_traces_form_a_sequence_evaluate_plan_accepts(eval_module):
    def runner(name, params, server_ctx=None):
        return _out({'items': [{'symbol': 'A'}]})

    result = plan_executor.execute({'action': 'execute_tool', 'plan': _two_step_plan()}, {}, None, runner)
    rows, writer = _collect_writer()
    plan_executor.write_traces(
        writer,
        object(),
        result,
        tool_name=T1,
        tool_params={},
        latency_ms=99,
        tokens=7,
        guard_hits=[],
    )
    assert len(rows) == 2
    assert [r.tool_name for r in rows] == [T1, T2]
    assert all(r.intent == 'execute_tool' and r.status == 'result' for r in rows)
    assert rows[0].tokens == 0 and rows[0].latency_ms is None, '统计只记最后一条，不重复计数'
    assert rows[-1].tokens == 7 and rows[-1].latency_ms == 99

    expect = {'status': 'result', 'plan': [{'tool': T1}, {'tool': T2, 'params_from': 0}]}
    ok, why = eval_module.evaluate_plan(rows, expect)
    assert ok, why
    ok2, why2 = eval_module.evaluate_plan(rows, {'status': 'result', 'plan': [{'tool': T2}, {'tool': T1}]})
    assert not ok2, '错序仍须判红，否则序列断言是恒真的'


# ── 集成：run_agent 走 plan，叙事吃全部步骤数据 ───────────────────────────
def test_run_agent_plan_path_feeds_all_steps_into_narrative(monkeypatch):
    from app.domains.agent.models import AgentSession
    from app.services.ai_recognizer import llm as llm_mod

    prompts = {'system': '', 'narrative': ''}
    seen = []

    def fake_llm(content, system_prompt, **kwargs):
        if kwargs.get('response_format'):
            prompts['system'] = system_prompt
            return json.dumps({'action': 'execute_tool', 'plan': _two_step_plan()}, ensure_ascii=False)
        prompts['narrative'] = content[0]['text']
        return '【结论】两只标的已核对。\n【明细】逐条说明。\n【风险提示】暂无。'

    def fake_run(name, params, server_ctx=None):
        seen.append((name, dict(params)))
        if name == T1:
            return {'status': 'success', 'data': {'items': [{'symbol': '000001', 'pnl': -12.5}]}}
        return {'status': 'success', 'data': {'nav': 1.23, 'symbol': params.get('symbol')}}

    traces = []

    def fake_trace(session, **kwargs):
        traces.append(SimpleNamespace(**kwargs))

    monkeypatch.setattr(llm_mod, 'call_llm', fake_llm)
    monkeypatch.setattr(agent_loop.ToolExecutor, 'run', staticmethod(fake_run))
    monkeypatch.setattr(agent_loop, '_write_trace', fake_trace)

    out = agent_loop.run_agent('近 3 个月收益如何？亏最多的那个净值呢？', AgentSession(session_id='pe1', user_id=1))

    assert out['type'] == 'result'
    assert [name for name, _ in seen] == [T1, T2]
    assert seen[1][1]['symbol'] == '000001'
    assert 'plan' in prompts['system'] and '$from_step' in prompts['system']
    assert 'steps 数组按执行顺序' in prompts['narrative']
    assert '000001' in prompts['narrative'] and '1.23' in prompts['narrative']
    assert [t.tool_name for t in traces] == [T1, T2]
    assert len(out['data']['steps']) == 2


# ── 话语级参数（period / 日期）不得跨轮续用（2026-12-04 实测泄漏） ──────────
def test_utterance_window_never_inherits_across_turns():
    """上一轮问「上月」留下的 period，不得在下一轮模型漏填时被静默沿用。

    实测：``inherit_params('get_portfolio_vs_benchmark', {'period': 'last_month'}, {})``
    曾返回 ``{'period': 'last_month'}`` —— 用户问「今年」却拿到上月数字，且不报错。
    """
    tool = 'get_portfolio_vs_benchmark'
    assert _tool_exists(tool)
    for stale in ({'period': 'last_month'}, {'start_date': '2026-11-01'}, {'end_date': '2026-11-30'}):
        assert plan_executor.inherit_params(tool, stale, {}) == {}, f'{stale} 不得跨轮续用'
    # 实体类参数照旧续用：同一句话里的 family_id / benchmark 才是跨轮稳定的
    assert plan_executor.inherit_params(tool, {'family_id': 1, 'benchmark': '000300.SH'}, {}) == {
        'family_id': 1,
        'benchmark': '000300.SH',
    }


def test_remember_params_never_persists_window():
    """写入端也要拦：否则「已收集参数」那行会告诉模型「时间窗已定」，泄漏转到提示层。"""
    kept = plan_executor.remember_params(
        {'fund_code': '023887'},
        {'period': 'this_year', 'start_date': '2026-01-01', 'fund_code': '023887'},
    )
    assert kept == {'fund_code': '023887'}


def test_plan_window_is_not_shared_between_steps():
    """第二步不会自动继承首步的 period：少写就会落到工具缺省（全期），必须可见。"""
    seen = []

    def runner(name, params, server_ctx=None):
        seen.append((name, dict(params)))
        return _out({'items': [{'symbol': 'A'}]})

    plan = [
        {'tool': 'get_portfolio_vs_benchmark', 'tool_params': {'period': 'last_3_months'}},
        {'tool': T1, 'tool_params': {'period': 'last_3_months'}, 'params_from': 0},
        {'tool': T1, 'tool_params': {}},
    ]
    plan_executor.execute({'action': 'execute_tool', 'plan': plan}, {}, None, runner)
    assert seen[2][1] == {}, '末步没写 period 就是没写，服务端不得替模型补'


# ── 失败路径也必须留下逐步参数（否则归因只能靠猜） ─────────────────────────
def test_failed_step_keeps_plan_trace_with_model_params():
    """首步成功、次步失败：trace 必须有**两行**，且各自带模型给的参数。

    2026-12-04 chain-01 的 ``tool=<首步> / params={}`` 就是这里丢了：失败返回不带
    ``_plan``，``agent_loop`` 退回单工具分支，取 plan 动作里恒为空的顶层参数。
    """
    plan = [
        {'tool': 'get_portfolio_vs_benchmark', 'tool_params': {'period': 'last_3_months'}},
        {'tool': T1, 'tool_params': {'period': 'last_3_months'}},
    ]

    def runner(name, params, server_ctx=None):
        if name == T1:
            return {'status': 'error', 'msg': 'boom', 'err_kind': 'DBUSY'}
        return _out({'v': 1})

    result = plan_executor.execute({'action': 'execute_tool', 'plan': plan}, {}, None, runner)
    assert result['status'] == 'error'
    assert result['err_kind'] == 'DBUSY', '失败包装不得吞掉 err_kind'
    steps = result['_plan']['trace_steps']
    assert [s['tool'] for s in steps] == ['get_portfolio_vs_benchmark', T1]
    assert [s['params'] for s in steps] == [
        {'period': 'last_3_months'},
        {'period': 'last_3_months'},
    ]
    assert [s['status'] for s in steps] == ['result', 'error']


def test_write_traces_uses_per_step_status_and_round_status():
    """成功步记 result、失败步记 error；单工具失败的整轮结论仍能落到 status。"""
    plan = [{'tool': 'get_portfolio_vs_benchmark'}, {'tool': T1}]

    def runner(name, params, server_ctx=None):
        return {'status': 'error', 'msg': 'boom'} if name == T1 else _out({'v': 1})

    result = plan_executor.execute({'action': 'execute_tool', 'plan': plan}, {}, None, runner)
    rows, writer = _collect_writer()
    plan_executor.write_traces(
        writer,
        object(),
        result,
        tool_name='get_portfolio_vs_benchmark',
        tool_params={},
        latency_ms=1,
        tokens=2,
        guard_hits=[],
        status='error',
    )
    assert [(r.tool_name, r.status) for r in rows] == [('get_portfolio_vs_benchmark', 'result'), (T1, 'error')]
    assert rows[0].tool_params == {}, '首步模型给的 {} 也要如实记录'
