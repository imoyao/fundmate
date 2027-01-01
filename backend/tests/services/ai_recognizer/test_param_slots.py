# -*- coding: utf-8 -*-
"""槽位分类（``param_slots``）：参数是什么东西、能不能替用户解析。

这里的断言都是**分类**结论，不碰数据库：解析本身在 ``test_target_resolver``。
"""

import pytest

from app.services.ai_recognizer import param_slots as ps


def test_known_slots_map_to_kinds():
    assert ps.slot_kind('fund_code') == ps.KIND_FUND
    assert ps.slot_kind('fundCode') == ps.KIND_FUND
    assert ps.slot_kind('fundCodeList') == ps.KIND_FUND
    assert ps.slot_kind('managerName') == ps.KIND_MANAGER
    assert ps.slot_kind('code') == ps.KIND_ADVISOR
    assert ps.slot_kind('fundKey') == ps.KIND_OPAQUE


def test_unknown_param_is_not_rewritten():
    """未登记的参数必须原样放过——「不改写」比「猜一个」安全。"""
    assert ps.slot_kind('some_new_param') is None
    assert ps.normalize('x', {'some_new_param': '未知值'}) == ({'some_new_param': '未知值'}, None)


def test_free_text_and_non_target_are_disjoint():
    assert 'question' in ps.FREE_TEXT_PARAMS
    assert 'fund_code' not in ps.FREE_TEXT_PARAMS
    assert 'family_id' in ps.NON_TARGET_PARAMS
    assert not (ps.FREE_TEXT_PARAMS & ps.PARAM_SLOTS.keys()), '自由文本参数不应同时是标的槽位'


def test_canonical_forms():
    assert ps.is_canonical(ps.KIND_FUND, '110011')
    assert not ps.is_canonical(ps.KIND_FUND, '易方达蓝筹')
    assert not ps.is_canonical(ps.KIND_FUND, '11001')
    assert ps.is_canonical(ps.KIND_INDEX, '931151.CSI')
    assert ps.is_canonical(ps.KIND_ADVISOR, 'ZH032680')
    assert ps.is_canonical(ps.KIND_MANAGER, 'MGR_12345')
    assert ps.is_canonical(ps.KIND_MANAGER, 'mgr_12345')
    assert ps.is_canonical(ps.KIND_MANAGER, '470da3d12666')
    assert not ps.is_canonical(ps.KIND_MANAGER, '张坤')


def test_canonical_value_does_not_touch_note():
    """规范代码一律不产生 note：否则每个工具的返回信封都会多出 ``_arg_norm`` 键。"""
    params = {'fund_code': '110011', 'fund_codes': ['110011', '005827']}
    assert ps.normalize('get_fund_profile', params) == (params, None)


def test_manager_and_opaque_pass_through():
    params = {'manager_name': '张坤', 'fundKey': '110011'}
    out, note = ps.normalize('ttfund_manager', params)
    assert out == params, '经理姓名/上游内部 id 不得被改写成别的代码'
    statuses = {item['param']: item['status'] for item in note['slots']}
    assert statuses == {'manager_name': ps.STATUS_PASSTHROUGH, 'fundKey': ps.STATUS_PASSTHROUGH}
    assert any(item.get('hint') for item in note['slots'] if item['param'] == 'fundKey')


def test_missing_message_points_at_resolve_target():
    assert 'resolve_target' in ps.missing_message('fund_code')
    assert 'fund_code' in ps.missing_message('fund_code')
    # #3831：组合代码参数缺参时也要给出 resolve_target(kind="advisor") 的下一步
    assert 'resolve_target' in ps.missing_message('code')
    assert 'kind="advisor"' in ps.missing_message('code')
    # 非标的参数保持朴素文案（别把 resolve_target 当成万能解释）
    assert 'resolve_target' not in ps.missing_message('family_id')


def test_advisor_is_resolvable_kind():
    assert ps.KIND_ADVISOR in ps.RESOLVABLE_KINDS


def test_non_dict_params_are_left_alone():
    assert ps.normalize('x', None) == (None, None)
    assert ps.normalize('x', ['a']) == (['a'], None)


@pytest.mark.parametrize('value', ['', '   ', None, 123])
def test_empty_values_are_ignored(value):
    assert ps.normalize('x', {'fund_code': value}) == ({'fund_code': value}, None)
