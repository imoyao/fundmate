# -*- coding: utf-8 -*-
"""Agent 工具入参服务端规范化（#3801 / #3803）的行为钉子。

覆盖：ETF 代码/名称 → 跟踪指数显式代码；指数名唯一命中 → 带代码问句；
多候选/无命中保持原样并在 note（→ trace）留痕；未证实后缀（CNI）不改写；
返回一致性校验（名称/代码未出现时判失败）；以及 ToolExecutor 端到端接线。

#3803 追加：个股「所属行业指数」→ 申万一级行业指数（`801730.SI`）；
口径不一致 / 标的认不出 / 行业无从确定时**阻断**（不把模糊名称发给上游）。
"""

import pytest

from app.domains.funds.models import ChannelLink
from app.domains.indices.models import IndexCatalog
from app.domains.securities.models import Security, SecurityIndustryMap
from app.services.ai_recognizer import tool_arg_normalizer
from app.services.ai_recognizer import tools as tools_mod
from app.services.ai_recognizer.tool_arg_normalizer import blocked_message, check_result, normalize
from app.services.ai_recognizer.tools import ToolExecutor


@pytest.fixture()
def seeded(db):
    """名录 + 关联：光伏产业 931151.CSI（关联 ETF 515790），电力设备双候选，国证A指 CNI。"""
    db.add_all(
        [
            IndexCatalog(index_code='931151', name='光伏产业', exchange='CSI', source='csindex', publisher='CSI'),
            IndexCatalog(index_code='931932', name='电力设备', exchange='CSI', source='csindex', publisher='CSI'),
            IndexCatalog(index_code='980148', name='电力设备', exchange='CNI', source='cni', publisher='CNI'),
            IndexCatalog(index_code='399317', name='国证A指', exchange='CNI', source='cni', publisher='CNI'),
            IndexCatalog(index_code='000300', name='沪深300', exchange='SH', source='sina'),
            ChannelLink(
                link_type='index_etf',
                from_symbol='931151',
                to_symbol='515790',
                from_name='光伏产业',
                to_name='华泰柏瑞中证光伏产业ETF',
                match_type='name_longest_core',
            ),
        ]
    )
    db.commit()
    return db


# ── 归一化：ETF 代码 / 名称 → 跟踪指数显式代码 ─────────────────────────────


def test_etf_code_in_question_rewrites_to_tracking_index_code(seeded):
    params, note = normalize('get_index_fundamentals', {'question': '515790 的估值水平'})
    assert params['question'] == '光伏产业（931151.CSI） 的估值水平'
    assert note['status'] == 'rewritten'
    assert note['code'] == '931151.CSI'
    assert note['name'] == '光伏产业'
    assert '515790' in note['before'] and '931151.CSI' in note['after']


def test_etf_full_name_in_question_rewrites_to_tracking_index_code(seeded):
    params, note = normalize('get_index_basicinfo', {'question': '华泰柏瑞中证光伏产业ETF跟踪什么指数'})
    assert '931151.CSI' in params['question']
    assert '华泰柏瑞中证光伏产业ETF' not in params['question']
    assert note['status'] == 'rewritten'
    assert note['code'] == '931151.CSI'


def test_kline_windcode_accepts_etf_code_and_bare_index_code(seeded):
    params, note = normalize('get_index_kline', {'windcode': '515790'})
    assert params == {'windcode': '931151.CSI'}
    assert note['status'] == 'rewritten'

    params2, note2 = normalize('get_index_kline', {'windcode': '931151'})
    assert params2 == {'windcode': '931151.CSI'}
    assert note2['status'] == 'rewritten'


# ── 归一化：指数名唯一命中 → 带代码问句；多候选/无命中/non-CSI 后缀保持原样 ──


def test_unique_index_name_rewrites_question_to_explicit_code(seeded):
    params, note = normalize('get_index_technicals', {'question': '光伏产业指数最近一年涨跌幅'})
    assert params['question'] == '光伏产业（931151.CSI）最近一年涨跌幅'
    assert note['status'] == 'rewritten'
    assert note['code'] == '931151.CSI'


def test_ambiguous_index_name_keeps_params_and_records_candidates(seeded):
    raw = {'question': '电力设备指数的估值'}
    params, note = normalize('get_index_fundamentals', raw)
    assert params == raw
    assert params is not raw or params == raw
    assert note['status'] == 'ambiguous'
    assert len(note['candidates']) == 2
    assert any('931932' in c for c in note['candidates'])
    assert any('980148' in c for c in note['candidates'])


def test_no_match_keeps_params_and_records_status(seeded):
    raw = {'question': '帮我看看某只股票的估值'}
    params, note = normalize('get_index_fundamentals', raw)
    assert params == raw
    assert note['status'] == 'no_match'


def test_short_name_under_min_length_is_not_matched(seeded):
    # 「电子」之类短名容易在问句里误命中，名录匹配要求 >= 3 字
    seeded.add(IndexCatalog(index_code='399999', name='电子', exchange='SZ', source='sina'))
    seeded.commit()
    raw = {'question': '电子行业的估值如何'}
    params, note = normalize('get_index_fundamentals', raw)
    assert params == raw
    assert note['status'] == 'no_match'


def test_unconfirmed_suffix_cni_is_not_rewritten(seeded):
    raw = {'question': '国证A指的估值'}
    params, note = normalize('get_index_fundamentals', raw)
    assert params == raw
    assert note['status'] == 'unconfirmed_suffix'
    assert note['code'] == '399317'


def test_question_already_with_wind_code_is_left_alone(seeded):
    raw = {'question': '931151.CSI 的估值'}
    params, note = normalize('get_index_fundamentals', raw)
    assert params == raw
    assert note['status'] == 'already_code'
    assert note['code'] == '931151.CSI'


def test_non_target_tool_and_empty_params_pass_through(seeded):
    params, note = normalize('get_assets_overview', {})
    assert params == {} and note is None
    params2, note2 = normalize('get_index_fundamentals', {'question': ''})
    assert params2 == {'question': ''} and note2 is None


# ── 返回一致性校验 ──────────────────────────────────────────────────────────


def test_check_result_passes_when_name_or_code_present():
    note = {'status': 'rewritten', 'code': '931151.CSI', 'name': '光伏产业'}
    assert check_result('get_index_fundamentals', note, {'name': '光伏产业', 'pe': 20}) is None
    assert check_result('get_index_fundamentals', note, '931151.CSI PE=20') is None
    assert check_result('get_index_fundamentals', note, '代码 931151 估值') is None


def test_check_result_flags_mismatch_when_other_index_returned():
    note = {'status': 'rewritten', 'code': '931151.CSI', 'name': '光伏产业'}
    err = check_result('get_index_fundamentals', note, {'name': '工业', 'windcode': '882003.WI', 'pe': 15})
    assert err is not None
    assert '931151.CSI' in err
    assert check_result('get_index_kline', note, '882003.WI') is None  # 代码工具不做问句返回校验
    assert check_result('get_index_fundamentals', {'status': 'no_match'}, 'anything') is None


# ── ToolExecutor 端到端：改写发给下游、返回不对应时判失败 ──────────────────


@pytest.fixture()
def fake_index_tool(monkeypatch):
    calls = []
    reply = {'data': '光伏产业 931151.CSI 估值 PE=20'}

    def fake_func(params):
        calls.append(dict(params))
        return reply['data']

    meta = {
        'name': 'get_index_fundamentals',
        'description': '指数估值',
        'parameters': {
            'type': 'object',
            'properties': {'question': {'type': 'string', 'description': '必带指数代码'}},
            'required': ['question'],
        },
    }
    monkeypatch.setattr(tools_mod, 'TOOLS_METADATA', [*tools_mod.TOOLS_METADATA, meta])
    monkeypatch.setitem(tools_mod._FUNCTION_MAP, 'get_index_fundamentals', fake_func)
    return calls, reply


def test_executor_rewrites_before_calling_tool_and_attaches_trace_note(seeded, fake_index_tool):
    calls, _ = fake_index_tool
    out = ToolExecutor.run('get_index_fundamentals', {'question': '光伏产业指数估值'})
    assert out['status'] == 'success'
    assert calls == [{'question': '光伏产业（931151.CSI）估值'}], '发往下游的入参必须是改写后的问句'
    assert out['_arg_norm']['status'] == 'rewritten'
    assert out['_arg_norm']['code'] == '931151.CSI'
    assert out['_arg_norm']['before'] == '光伏产业指数估值'
    assert '931151.CSI' in out['_arg_norm']['after']


def test_executor_fails_and_retries_when_returned_index_mismatches(seeded, fake_index_tool):
    calls, reply = fake_index_tool
    reply['data'] = '工业 882003.WI 估值 PE=15'
    out = ToolExecutor.run('get_index_fundamentals', {'question': '光伏产业指数估值'})
    assert len(calls) == 1, '上游返回校验失败必须判工具失败，交上层重试而非当作正常数据'
    assert out['status'] == 'error'
    assert out['err_kind'] == 'invalid'
    assert '指数返回校验未通过' in out['msg']
    assert out['_arg_norm']['status'] == 'rewritten'
    assert out['_arg_norm']['result_check'] == 'mismatch'


def test_executor_normalizes_etf_code_windcode_for_kline(seeded, monkeypatch):
    calls = []

    def fake_kline(params):
        calls.append(dict(params))
        return 'kline-ok'

    meta = {
        'name': 'get_index_kline',
        'description': '指数日K',
        'parameters': {
            'type': 'object',
            'properties': {'windcode': {'type': 'string'}},
            'required': ['windcode'],
        },
    }
    monkeypatch.setattr(tools_mod, 'TOOLS_METADATA', [*tools_mod.TOOLS_METADATA, meta])
    monkeypatch.setitem(tools_mod._FUNCTION_MAP, 'get_index_kline', fake_kline)
    out = ToolExecutor.run('get_index_kline', {'windcode': '515790'})
    assert out['status'] == 'success'
    assert calls == [{'windcode': '931151.CSI'}]
    assert out['_arg_norm']['status'] == 'rewritten'


def test_executor_keeps_original_params_and_note_for_ambiguous(seeded, fake_index_tool):
    calls, reply = fake_index_tool
    reply['data'] = '电力设备 931932.CSI'
    out = ToolExecutor.run('get_index_fundamentals', {'question': '电力设备指数估值'})
    assert out['status'] == 'success'
    assert calls == [{'question': '电力设备指数估值'}], '多候选不得改写'
    assert out['_arg_norm']['status'] == 'ambiguous'


def test_trace_params_include_arg_norm_flat_fields():
    """trace 落库前把 note 展平为标量键（_redact_params 只保留标量）。"""
    from app.services.ai_recognizer.plan_executor import _arg_norm_trace_params

    note = {
        'tool': 'get_index_fundamentals',
        'status': 'rewritten',
        'code': '931151.CSI',
        'name': '光伏产业',
        'before': '光伏产业指数估值',
        'after': '光伏产业（931151.CSI）估值',
        'result_check': 'mismatch',
    }
    merged = _arg_norm_trace_params({'question': '光伏产业指数估值'}, note)
    assert merged['arg_norm_result_check'] == 'mismatch'
    assert merged['question'] == '光伏产业指数估值'
    assert merged['arg_norm_status'] == 'rewritten'
    assert merged['arg_norm_code'] == '931151.CSI'
    assert merged['arg_norm_before'] == '光伏产业指数估值'
    assert '931151.CSI' in merged['arg_norm_after']

    amb = _arg_norm_trace_params({}, {'status': 'ambiguous', 'candidates': ['931932 电力设备', '980148 电力设备']})
    assert amb['arg_norm_status'] == 'ambiguous'
    assert '931932 电力设备' in amb['arg_norm_candidates']

    blocked = _arg_norm_trace_params({}, {'status': 'blocked', 'reason': 'caliber_mismatch'})
    assert blocked['arg_norm_status'] == 'blocked'
    assert blocked['arg_norm_reason'] == 'caliber_mismatch', '阻断原因必须随 trace 落库，否则复盘只能看到「失败了」'


class _Row:
    def __init__(self, kwargs):
        self.__dict__.update(kwargs)


def _collect_rows():
    rows = []

    def writer(_session, **kwargs):
        rows.append(_Row(kwargs))

    return rows, writer


def test_write_traces_merges_arg_norm_for_single_tool_success_and_error():
    from app.services.ai_recognizer import plan_executor

    note = {'status': 'ambiguous', 'candidates': ['931932 电力设备', '980148 电力设备']}
    for status, result in (
        ('result', {'status': 'success', 'data': {}, '_arg_norm': note}),
        ('error', {'status': 'error', 'msg': 'x', '_arg_norm': note}),
    ):
        rows, writer = _collect_rows()
        plan_executor.write_traces(
            writer,
            object(),
            result,
            tool_name='get_index_fundamentals',
            tool_params={'question': '电力设备指数估值'},
            latency_ms=1,
            tokens=2,
            guard_hits=[],
            status=status,
        )
        assert len(rows) == 1
        assert rows[0].tool_params['question'] == '电力设备指数估值'
        assert rows[0].tool_params['arg_norm_status'] == 'ambiguous'
        assert '931932 电力设备' in rows[0].tool_params['arg_norm_candidates']


def test_write_traces_merges_arg_norm_per_plan_step():
    from app.services.ai_recognizer import plan_executor

    note = {'status': 'rewritten', 'code': '931151.CSI', 'name': '光伏产业'}
    result = {
        'status': 'success',
        '_plan': {
            'tools': ['get_index_fundamentals', 'get_assets_overview'],
            'trace_steps': [
                {
                    'tool': 'get_index_fundamentals',
                    'params': {'question': '光伏产业估值'},
                    'status': 'result',
                    '_arg_norm': note,
                },
                {'tool': 'get_assets_overview', 'params': {}, 'status': 'result'},
            ],
        },
    }
    rows, writer = _collect_rows()
    plan_executor.write_traces(
        writer,
        object(),
        result,
        tool_name='get_index_fundamentals',
        tool_params={},
        latency_ms=1,
        tokens=2,
        guard_hits=[],
    )
    assert len(rows) == 2
    assert rows[0].tool_params['arg_norm_status'] == 'rewritten'
    assert rows[0].tool_params['arg_norm_code'] == '931151.CSI'
    assert rows[1].tool_params == {}, '未改写的步骤不凭空多出 arg_norm 键'


def test_plan_executor_carries_arg_norm_from_runner_into_trace_step():
    from app.services.ai_recognizer import plan_executor
    from app.services.ai_recognizer import tools as tools_mod

    tool = next(m['name'] for m in tools_mod.TOOLS_METADATA if m['name'] == 'get_assets_overview')
    plan = [{'tool': tool, 'tool_params': {}}, {'tool': tool, 'tool_params': {}}]
    note = {'status': 'ambiguous', 'candidates': ['a 1', 'b 2']}

    def runner(name, params, server_ctx=None):
        return {'status': 'success', 'data': {}, '_arg_norm': note}

    result = plan_executor.execute({'action': 'execute_tool', 'plan': plan}, {}, None, runner)
    rows, writer = _collect_rows()
    plan_executor.write_traces(
        writer,
        object(),
        result,
        tool_name=tool,
        tool_params={},
        latency_ms=1,
        tokens=2,
        guard_hits=[],
    )
    assert all(r.tool_params['arg_norm_status'] == 'ambiguous' for r in rows)


def test_normalize_swallows_internal_errors_and_returns_original(monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError('db down')

    monkeypatch.setattr(tool_arg_normalizer, '_collect_matches', boom)
    raw = {'question': '光伏产业指数估值'}
    params, note = normalize('get_index_fundamentals', raw)
    assert params == raw
    assert note is None


# ── #3803：个股所属行业 → 申万一级行业指数 ─────────────────────────────────

INDUSTRY_STOCK = '990101'
INDUSTRY_STOCK_NAME = '测试绿能'
CSRC_ONLY_STOCK = '990102'


@pytest.fixture()
def seeded_industry(db):
    """个股 sw1 映射（990101 → 801730）+ 一只只有证监会门类的（990102）+ 主题指数光伏产业。"""
    db.add_all(
        [
            Security(symbol=f'SH{INDUSTRY_STOCK}', name=INDUSTRY_STOCK_NAME, market='CN_A', type='stock'),
            Security(symbol=f'SH{CSRC_ONLY_STOCK}', name='只证监公司', market='CN_A', type='stock'),
            SecurityIndustryMap(
                symbol=INDUSTRY_STOCK,
                scheme='sw1',
                industry_code='801730',
                industry_name='电力设备',
                source='swsresearch',
            ),
            SecurityIndustryMap(
                symbol=CSRC_ONLY_STOCK, scheme='csrc', industry_code='C', industry_name='制造业', source='wind'
            ),
            IndexCatalog(index_code='931151', name='光伏产业', exchange='CSI', source='csindex', publisher='CSI'),
        ]
    )
    db.commit()
    return db


def test_owner_industry_by_name_rewrites_to_sw1_industry_index(seeded_industry):
    params, note = normalize('get_index_fundamentals', {'question': f'{INDUSTRY_STOCK_NAME}所属行业指数的估值'})
    assert params['question'] == '电气设备（801730.SI）行业指数的估值'
    assert note['status'] == 'rewritten'
    assert note['basis'] == 'industry_index'
    assert note['code'] == '801730.SI'
    assert note['symbol'] == INDUSTRY_STOCK
    assert blocked_message(note) is None


def test_owner_industry_by_code_rewrites_to_sw1_industry_index(seeded_industry):
    params, note = normalize('get_index_fundamentals', {'question': f'{INDUSTRY_STOCK}的所属行业指数'})
    assert params['question'] == '电气设备（801730.SI）行业指数'
    assert note['status'] == 'rewritten'
    assert note['code'] == '801730.SI'


def test_owner_industry_with_parenthesized_code_strips_the_whole_group(seeded_industry):
    """`（601012）` 这类括号要整组去掉：只删一半会留下孤零零的「（」，上游更难解析。"""
    params, note = normalize(
        'get_index_fundamentals', {'question': f'{INDUSTRY_STOCK_NAME}（{INDUSTRY_STOCK}）所属行业指数的估值'}
    )
    assert params['question'] == '电气设备（801730.SI）行业指数的估值'
    assert note['status'] == 'rewritten'


def test_owner_industry_with_theme_index_name_blocks_on_caliber_mismatch(seeded_industry):
    """实测原问句：主题指数与「所属行业」是两种口径，必须拦在调用上游之前。"""
    raw = {'question': f'{INDUSTRY_STOCK_NAME}所属行业指数（光伏产业指数）的估值'}
    params, note = normalize('get_index_fundamentals', raw)
    assert params == raw, '口径不一致时不得改写、也不得放行'
    assert note['status'] == 'blocked'
    assert note['reason'] == 'caliber_mismatch'
    message = blocked_message(note)
    assert '两种口径' in message
    assert '801730.SI' in message, '阻断文案要给出可用的显式代码，模型才能直接重试'


def test_owner_industry_without_recognizable_stock_blocks(seeded_industry):
    raw = {'question': '某家不存在的公司所属行业指数'}
    params, note = normalize('get_index_fundamentals', raw)
    assert params == raw
    assert note['status'] == 'blocked'
    assert note['reason'] == 'stock_unresolved'


def test_owner_industry_without_sw1_mapping_blocks(seeded_industry):
    raw = {'question': f'{CSRC_ONLY_STOCK}所属行业指数'}
    params, note = normalize('get_index_fundamentals', raw)
    assert params == raw
    assert note['status'] == 'blocked'
    assert note['reason'] == 'no_industry_mapping'


def test_stock_code_colliding_with_index_code_is_not_a_caliber_conflict(seeded_industry):
    """`000001` 平安银行 vs 上证指数这类号码撞车：问句指的是这只证券，不算口径冲突。"""
    seeded_industry.add(IndexCatalog(index_code=INDUSTRY_STOCK, name='测试指数', exchange='SH', source='sina'))
    seeded_industry.commit()
    params, note = normalize('get_index_fundamentals', {'question': f'{INDUSTRY_STOCK}所属行业指数'})
    assert note['status'] == 'rewritten'
    assert params['question'] == '电气设备（801730.SI）行业指数'


def test_plain_industry_index_question_keeps_previous_behaviour(seeded_industry):
    """裸「行业指数」（不带「所属 / 所在」）仍走原名录匹配，不被本通道接管。"""
    params, note = normalize('get_index_fundamentals', {'question': '光伏产业指数估值'})
    assert params['question'] == '光伏产业（931151.CSI）估值'
    assert note['status'] == 'rewritten'
    assert 'basis' not in note


def test_executor_blocks_before_calling_upstream(seeded_industry, fake_index_tool):
    calls, _ = fake_index_tool
    out = ToolExecutor.run('get_index_fundamentals', {'question': f'{INDUSTRY_STOCK_NAME}所属行业指数（光伏产业指数）'})
    assert calls == [], '阻断必须发生在调用上游之前'
    assert out['status'] == 'error'
    assert out['err_kind'] == 'invalid', '参数类失败：模型应改参数或追问，而不是原样重试'
    assert out['_arg_norm']['status'] == 'blocked'
    assert out['_arg_norm']['reason'] == 'caliber_mismatch'


def test_executor_rewrites_owner_industry_then_validates_return(seeded_industry, fake_index_tool):
    calls, reply = fake_index_tool
    reply['data'] = '电力设备(申万) 801730.SI 估值 PE=22.17'
    out = ToolExecutor.run('get_index_fundamentals', {'question': f'{INDUSTRY_STOCK_NAME}所属行业指数估值'})
    assert calls == [{'question': '电气设备（801730.SI）行业指数估值'}]
    assert out['status'] == 'success'
    assert out['_arg_norm']['code'] == '801730.SI'
    assert 'result_check' not in out['_arg_norm'], '代码命中即通过返回校验（上游名称写法不同不算错）'


def test_executor_flags_mismatch_when_upstream_returns_other_index(seeded_industry, fake_index_tool):
    calls, reply = fake_index_tool
    reply['data'] = '工业 882003.WI 估值 PE=15'  # 正是 issue 里那次误解析的形态
    out = ToolExecutor.run('get_index_fundamentals', {'question': f'{INDUSTRY_STOCK_NAME}所属行业指数估值'})
    assert len(calls) == 1
    assert out['status'] == 'error'
    assert '指数返回校验未通过' in out['msg']
    assert out['_arg_norm']['result_check'] == 'mismatch'
