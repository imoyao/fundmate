# -*- coding: utf-8 -*-
"""执行前槽位规范化（``ToolExecutor.run`` → ``param_slots``）的接线断言。

为什么走 ``ToolExecutor.run`` 而不是直接调 ``param_slots.normalize``：
真正的风险不在分类函数，而在「它有没有被接进唯一的执行入口」——
#1891 的教训是组件层全绿、宿主没接线。
"""

import pytest

from app.core import db_factory
from app.domains.funds.models import AdvisorPortfolio, Fund
from app.services.ai_recognizer import tools as tools_mod
from app.services.ai_recognizer.tools import ToolExecutor

A_CODE = '110011'
A_NAME = '易方达蓝筹精选混合A'
C_CODE = '005827'
C_NAME = '易方达蓝筹精选混合C'


@pytest.fixture
def market(app):
    with db_factory.market_session_factory()() as session:
        yield session


def _seed(session, code, name):
    session.add(Fund(fund_code=code, name=name))
    session.commit()


def _install(monkeypatch, name, properties, required, calls):
    """注册一个探针工具：把收到的参数记进 calls，元数据按需声明。"""

    def probe(params):
        calls.append(dict(params))
        return {'ok': True, 'params': dict(params)}

    metadata = {
        'name': name,
        'description': '测试探针工具',
        'parameters': {'type': 'object', 'properties': properties, 'required': list(required)},
    }
    tools_mod.register_tool(name, probe)
    monkeypatch.setattr(tools_mod, 'TOOLS_METADATA', tools_mod.TOOLS_METADATA + [metadata])
    return name


@pytest.fixture(autouse=True)
def _cleanup_registry():
    """用例结束把探针工具从执行映射里摘掉（TOOLS_METADATA 由 monkeypatch 还原）。"""
    yield
    for name in ('probe_fund_tool', 'probe_opaque_tool', 'probe_text_tool', 'probe_advisor_tool'):
        tools_mod._FUNCTION_MAP.pop(name, None)


def test_name_is_resolved_before_upstream_call(monkeypatch, market):
    _seed(market, A_CODE, A_NAME)
    calls = []
    name = _install(monkeypatch, 'probe_fund_tool', {'fund_code': {'type': 'string'}}, ['fund_code'], calls)

    result = ToolExecutor.run(name, {'fund_code': A_NAME})

    assert result['status'] == 'success'
    assert calls == [{'fund_code': A_CODE}], '上游必须收到代码，不是名称'
    slot = result['_arg_norm']['slots'][0]
    assert slot['status'] == 'resolved' and slot['to'] == A_CODE


def test_ambiguous_name_returns_candidates_and_never_calls_upstream(monkeypatch, market):
    _seed(market, A_CODE, A_NAME)
    _seed(market, C_CODE, C_NAME)
    calls = []
    name = _install(monkeypatch, 'probe_fund_tool', {'fund_code': {'type': 'string'}}, ['fund_code'], calls)

    result = ToolExecutor.run(name, {'fund_code': '易方达蓝筹精选'})

    assert calls == [], '多候选时不得调用上游（否则等于替用户猜了一只）'
    assert result['status'] == 'needs_choice'
    assert result['err_kind'] == 'needs_choice'
    assert {c['code'] for c in result['candidates']} == {A_CODE, C_CODE}


def test_unknown_name_passes_through(monkeypatch, market):
    """本地查不到就放行：上游可能本来就收名称，阻断会把能跑的调用变红。"""
    calls = []
    name = _install(monkeypatch, 'probe_fund_tool', {'fund_code': {'type': 'string'}}, ['fund_code'], calls)

    result = ToolExecutor.run(name, {'fund_code': '本地没有的基金'})

    assert result['status'] == 'success'
    assert calls == [{'fund_code': '本地没有的基金'}]
    assert result['_arg_norm']['slots'][0]['status'] == 'unresolved'


def test_opaque_param_is_never_rewritten(monkeypatch, market):
    calls = []
    name = _install(monkeypatch, 'probe_opaque_tool', {'fundKey': {'type': 'string'}}, ['fundKey'], calls)

    result = ToolExecutor.run(name, {'fundKey': '110011'})

    assert result['status'] == 'success'
    assert calls == [{'fundKey': '110011'}]
    assert result['_arg_norm']['slots'][0]['status'] == 'passthrough'


def test_free_text_param_is_untouched(monkeypatch):
    calls = []
    name = _install(monkeypatch, 'probe_text_tool', {'question': {'type': 'string'}}, ['question'], calls)

    result = ToolExecutor.run(name, {'question': '近一年 CPI 同比'})

    assert result['status'] == 'success'
    assert calls == [{'question': '近一年 CPI 同比'}]
    assert '_arg_norm' not in result, '自由文本参数不该产生规范化留痕'


def test_advisor_name_is_resolved_before_upstream_call(monkeypatch, market):
    """#3831：「远足」→ ZH012926，上游调仓工具收到组合代码而非名称。"""
    market.add(AdvisorPortfolio(code='ZH012926', name='远足', platform='QIEMAN'))
    market.commit()
    calls = []
    name = _install(monkeypatch, 'probe_advisor_tool', {'code': {'type': 'string'}}, ['code'], calls)

    result = ToolExecutor.run(name, {'code': '远足'})

    assert result['status'] == 'success'
    assert calls == [{'code': 'ZH012926'}], '上游必须收到组合代码，不是名称'
    slot = result['_arg_norm']['slots'][0]
    assert slot['status'] == 'resolved' and slot['to'] == 'ZH012926'


def test_advisor_ambiguous_name_never_calls_upstream(monkeypatch, market):
    """投顾组合多候选同样不猜、不调上游。"""
    market.add(AdvisorPortfolio(code='ZH000001', name='稳健成长A', platform='QIEMAN'))
    market.add(AdvisorPortfolio(code='ZH000002', name='稳健成长B', platform='QIEMAN'))
    market.commit()
    calls = []
    name = _install(monkeypatch, 'probe_advisor_tool', {'code': {'type': 'string'}}, ['code'], calls)

    result = ToolExecutor.run(name, {'code': '稳健成长'})

    assert calls == []
    assert result['status'] == 'needs_choice'
    assert {c['code'] for c in result['candidates']} == {'ZH000001', 'ZH000002'}


def test_missing_required_param_points_at_resolve_target(monkeypatch, market):
    calls = []
    name = _install(monkeypatch, 'probe_fund_tool', {'fund_code': {'type': 'string'}}, ['fund_code'], calls)

    result = ToolExecutor.run(name, {})

    assert result['status'] == 'error'
    assert 'resolve_target' in result['msg']
    assert calls == []
