# -*- coding: utf-8 -*-
"""常驻工具 ``resolve_target``（``tools_resolve``）：元数据 + 执行器。

#3831 验收：用户只给名称（含投顾组合「远足」）时，模型可调用本工具拿到规范代码；
多候选回 candidates 让用户选；本地查不到时如实说明「没有这个名字」，不反问代码。
"""

import pytest

from app.core import db_factory
from app.domains.funds.models import AdvisorPortfolio, Fund
from app.services.ai_recognizer.tools_resolve import _tool_resolve_target, install_resolve_tools


@pytest.fixture
def market(app):
    with db_factory.market_session_factory()() as session:
        yield session


def _metadata():
    out = []
    install_resolve_tools(lambda _name, _fn: None, out)
    return out


def test_kind_enum_includes_advisor():
    meta = _metadata()
    assert len(meta) == 1
    enum = meta[0]['parameters']['properties']['kind']['enum']
    assert 'advisor' in enum
    assert set(enum) == {'fund', 'advisor', 'manager', 'index', 'stock'}


def test_resolve_target_finds_fund_by_name(market):
    market.add(Fund(fund_code='110011', name='易方达蓝筹精选混合A'))
    market.commit()
    res = _tool_resolve_target({'query': '易方达蓝筹精选混合A'})
    assert res['status'] == 'unique'
    assert [c['code'] for c in res['candidates']] == ['110011']


def test_resolve_target_finds_advisor_by_name_without_kind(market):
    """未指定 kind 时按探测顺序也能命中「远足」→ ZH012926。"""
    market.add(AdvisorPortfolio(code='ZH012926', name='远足', platform='QIEMAN'))
    market.commit()
    res = _tool_resolve_target({'query': '远足'})
    assert res['status'] == 'unique'
    assert res['kind'] == 'advisor'
    assert res['candidates'][0]['code'] == 'ZH012926'


def test_resolve_target_advisor_ambiguous_returns_candidates(market):
    market.add(AdvisorPortfolio(code='ZH000001', name='稳健成长A', platform='QIEMAN'))
    market.add(AdvisorPortfolio(code='ZH000002', name='稳健成长B', platform='QIEMAN'))
    market.commit()
    res = _tool_resolve_target({'query': '稳健成长', 'kind': 'advisor'})
    assert res['status'] == 'ambiguous'
    assert {c['code'] for c in res['candidates']} == {'ZH000001', 'ZH000002'}
    assert '让用户选择' in res['hint']


def test_resolve_target_unknown_name_says_no_such_name(market):
    res = _tool_resolve_target({'query': '资产里查无此名'})
    assert res['status'] == 'none'
    assert res['candidates'] == []
    assert '没有这个名字' in res['hint']
