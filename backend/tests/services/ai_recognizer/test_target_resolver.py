# -*- coding: utf-8 -*-
"""标的解析层（``target_resolver``）：名称/拼音/代码互认 + 两跳 + 上下文消歧。

种数据一律写 **market 库**（``market`` 夹具），原因见 ``test_fund_tools`` 顶部说明：
工具与解析层读的是 market 引擎，写进 app 库会「绿着测不到东西」。
"""

import pytest

from app.core import db_factory
from app.domains.funds.models import AdvisorPortfolio, Fund, FundManager, Manager
from app.services.ai_recognizer.target_resolver import resolve_slot

A_CODE = '110011'
A_NAME = '易方达蓝筹精选混合A'
C_CODE = '005827'
C_NAME = '易方达蓝筹精选混合C'
OTHER_CODE = '000001'
OTHER_NAME = '华夏成长混合'


@pytest.fixture
def market(app):
    """market 域会话（与解析层同一引擎），用例结束自动关闭。"""
    with db_factory.market_session_factory()() as session:
        yield session


def _seed_fund(session, code, name):
    fund = Fund(fund_code=code, name=name)
    session.add(fund)
    session.commit()
    return fund


def _seed_manager(session, name='张坤', mgr_code='470da3d12666'):
    mgr = Manager(mgr_code=mgr_code, name=name)
    session.add(mgr)
    session.commit()
    return mgr


def test_code_is_exact_and_costs_no_guess(market):
    _seed_fund(market, A_CODE, A_NAME)
    res = resolve_slot('fund', A_CODE, db=market)
    assert res.status == 'exact'
    assert res.via == 'code'
    assert [c['code'] for c in res.candidates] == [A_CODE]


def test_unique_name_resolves(market):
    _seed_fund(market, A_CODE, A_NAME)
    res = resolve_slot('fund', A_NAME, db=market)
    assert res.status == 'unique'
    assert res.via == 'name'
    assert res.candidates[0]['code'] == A_CODE


def test_share_class_ambiguity_is_never_guessed(market):
    """A/C 份额：费率与净值不同，多候选必须交回调用方选。"""
    _seed_fund(market, A_CODE, A_NAME)
    _seed_fund(market, C_CODE, C_NAME)
    res = resolve_slot('fund', '易方达蓝筹精选', db=market)
    assert res.status == 'ambiguous'
    assert {c['code'] for c in res.candidates} == {A_CODE, C_CODE}


def test_held_position_breaks_the_tie(market):
    """上下文唯一命中才升为 unique（持仓里只有 C 类 → 就是它）。"""
    _seed_fund(market, A_CODE, A_NAME)
    _seed_fund(market, C_CODE, C_NAME)
    res = resolve_slot('fund', '易方达蓝筹精选', db=market, ctx={'held_symbols': {C_CODE}})
    assert res.status == 'unique'
    assert res.via == 'held'
    assert res.candidates[0]['code'] == C_CODE


def test_manager_name_two_hop_to_funds(market):
    """用户说人名、工具要基金代码：这是本地此前完全没有的入口。"""
    fund = _seed_fund(market, A_CODE, A_NAME)
    mgr = _seed_manager(market)
    market.add(FundManager(fund_id=fund.id, mgr_id=mgr.id))
    market.commit()

    res = resolve_slot('fund', '张坤', db=market)
    assert res.status == 'unique'
    assert res.via == 'manager'
    assert res.candidates[0]['code'] == A_CODE


def test_manager_slot_from_fund_code(market):
    fund = _seed_fund(market, A_CODE, A_NAME)
    mgr = _seed_manager(market)
    market.add(FundManager(fund_id=fund.id, mgr_id=mgr.id))
    market.commit()

    res = resolve_slot('manager', A_CODE, db=market)
    assert res.status == 'unique'
    assert res.via == 'fund'
    assert res.candidates[0]['code'] == mgr.mgr_code


def test_unknown_name_is_none_not_an_exception(market):
    _seed_fund(market, A_CODE, A_NAME)
    res = resolve_slot('fund', '这只基金本地没有', db=market)
    assert res.status == 'none'
    assert res.candidates == []


def test_blank_query_and_unknown_kind(market):
    assert resolve_slot('fund', '   ', db=market).status == 'none'
    assert resolve_slot('opaque', 'whatever', db=market).status == 'none'


def _seed_advisor(session, code, name, platform='QIEMAN'):
    row = AdvisorPortfolio(code=code, name=name, platform=platform)
    session.add(row)
    session.commit()
    return row


def test_advisor_code_is_exact(market):
    _seed_advisor(market, 'ZH012926', '远足')
    res = resolve_slot('advisor', 'ZH012926', db=market)
    assert res.status == 'exact'
    assert res.via == 'code'
    assert res.candidates[0]['code'] == 'ZH012926'
    assert res.candidates[0]['kind'] == 'advisor'


def test_advisor_name_resolves_to_unique_code(market):
    """#3831 验收：「远足」能自动定位到组合代码，不再反问用户要 ZH 编码。"""
    _seed_advisor(market, 'ZH012926', '远足')
    res = resolve_slot('advisor', '远足', db=market)
    assert res.status == 'unique'
    assert res.via == 'name'
    assert res.candidates[0]['code'] == 'ZH012926'
    assert res.candidates[0]['note'] == 'QIEMAN'


def test_advisor_ambiguous_name_is_never_guessed(market):
    """同名/近名组合多候选时交回调用方选，不取第一个。"""
    _seed_advisor(market, 'ZH000001', '稳健成长A')
    _seed_advisor(market, 'ZH000002', '稳健成长B')
    res = resolve_slot('advisor', '稳健成长', db=market)
    assert res.status == 'ambiguous'
    assert {c['code'] for c in res.candidates} == {'ZH000001', 'ZH000002'}


def test_advisor_unknown_name_is_none(market):
    """资产/名录里没有这个名字时如实返回 none，不虚构候选。"""
    _seed_advisor(market, 'ZH012926', '远足')
    res = resolve_slot('advisor', '资产里没有的组合', db=market)
    assert res.status == 'none'
    assert res.candidates == []
