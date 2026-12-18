# -*- coding: utf-8 -*-
"""回答溯源（D175）纯函数回归：只报查过的工具与工具出参里的基金代码。"""

from app.services.ai_recognizer.agent_provenance import collect_provenance


def test_single_tool_fallback_keeps_tool_name_and_code():
    """单工具没有 _plan 时也要有来源，且代码只从明确的 code 键取。"""
    result = {
        'status': 'success',
        'data': {'code': '005827', 'name': '易方达蓝筹精选混合', 'nav': 1.3811},
    }
    got = collect_provenance(result, 'get_fund_profile')
    assert got['tool_calls'] == [
        {'name': 'get_fund_profile', 'params': {}, 'status': 'result'}
    ]
    assert got['related_funds'] == ['005827']


def test_plan_steps_are_redacted_and_fund_codes_deduped():
    """多步 plan 每步各一条；敏感参数打码，重复基金代码只给一次。"""
    result = {
        'data': {
            'steps': [
                {'tool': 'get_fund_profile', 'data': {'code': '005827'}},
                {'tool': 'get_fund_performance', 'data': {'items': [{'symbol': '005827'}]}},
            ]
        },
        '_plan': {
            'tools': ['get_fund_profile', 'get_fund_performance'],
            'trace_steps': [
                {'tool': 'get_fund_profile', 'params': {'code': '005827', 'token': 'abc'},
                 'status': 'result'},
                {'tool': 'get_fund_performance', 'params': {'code': '005827'},
                 'status': 'result'},
            ],
        },
    }
    got = collect_provenance(result, None)
    assert [c['name'] for c in got['tool_calls']] == [
        'get_fund_profile', 'get_fund_performance'
    ]
    assert got['tool_calls'][0]['params']['token'] == '***'
    assert got['related_funds'] == ['005827']


def test_narrative_style_numbers_are_not_treated_as_funds():
    """金额/日期等非 code 键里的 6 位数字不得变成详情跳转入口。"""
    result = {'data': {'amount': '005827', 'date': '202612', 'rows': [{'value': 123456}]}}
    assert collect_provenance(result, 'list_positions')['related_funds'] == []


def test_malformed_inputs_degrade_to_empty():
    """溯源是旁路：形态异常一律空，绝不打断一轮回答。"""
    assert collect_provenance(None) == {'tool_calls': [], 'related_funds': []}
    assert collect_provenance({'data': None}, None) == {
        'tool_calls': [], 'related_funds': []
    }
    assert collect_provenance({'data': {'code': 5827}}, None)['related_funds'] == []
