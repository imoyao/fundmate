# -*- coding: utf-8 -*-
"""组合（子组合）工具回归网：``list_portfolios`` + 带组合维度的 ``get_portfolio_performance``。

口径前提（改动前先读 ``tools_portfolio`` 模块头）：
- 组合成员 = 持仓（``portfolio_position_conditions``，显式指派优先、账户默认组合继承）；
- 收益引擎 = ``calculate_portfolio_xirr_by_id``（组合详情页同源），本层只转接；
- 可见性**只判本组合触碰到的账户**，不因家庭里有无关私有账户就禁用组合分析。

本文件不触网：工具全是只读本地库 + 纯计算。
"""

from datetime import date

from app.domains.portfolios.models import Portfolio
from app.services.ai_recognizer.tools import TOOLS_METADATA, ToolExecutor
from app.services.performance.calculators import calculate_portfolio_xirr_by_id


def _portfolio(db, name='稳稳的幸福', family_id=1, is_deleted=False):
    row = Portfolio(family_id=family_id, name=name, is_deleted=is_deleted)
    db.add(row)
    db.commit()
    return row


def _seeded_position(db, make_position, make_transaction, *, portfolio_id=None, account_name='测试账户'):
    """一笔买入 + 当前市值；返回持仓行（工具与直算用同一份数据）。

    ``db.commit()`` 不可省：工具走**独立会话**（``tool_session``），只 flush 的流水
    在另一个连接里看不见——那会让「工具算出的组合收益」比直算少一笔买入，测试反而
    变成在验证错误数据（2026-12-20 实测踩到，同 ``test_tools.py`` 的注释）。
    """
    pos = make_position(
        symbol='110011',
        name='测试基金',
        market='CN',
        asset_type='bond',  # bond 走 current_price 兜底，不依赖基金净值表（同 test_tools.py）
        account_name=account_name,
        quantity=100,
        avg_price=1.0,
        current_price=1.1,
        currency='CNY',
        confirm_date=date(2024, 1, 1),
        portfolio_id=portfolio_id,
    )
    make_transaction(position_id=pos.id, ledger_id=pos.ledger_id, txn_type='buy', quantity=100, price=1.0)
    db.commit()  # make_transaction 只 flush；工具用独立会话，必须提交才可见
    return pos


# ── list_portfolios ──────────────────────────────────────────────────────────
def test_list_portfolios_only_live_family_and_sorted(db):
    """只列本家庭、未删除；按 id 升序（顺序稳定，模型据此念给用户）。"""
    keep2 = _portfolio(db, '霸下脚踏实地')
    keep1 = _portfolio(db, '嘲风仰望星空')
    _portfolio(db, '已删组合', is_deleted=True)
    _portfolio(db, '别家的组合', family_id=2)

    r = ToolExecutor.run('list_portfolios', {})
    assert r['status'] == 'success', r.get('msg')
    data = r['data']
    assert data['count'] == 2
    # 按 id 升序（不是字典序）：顺序稳定才便于模型按「第几个」与用户对齐
    assert [i['portfolio_id'] for i in data['items']] == sorted([keep1.id, keep2.id])
    assert [i['name'] for i in data['items']] == [keep2.name, keep1.name]
    # 名称是唯一可用入口：出参必须给 name 与 id
    assert all(i.get('name') and i.get('portfolio_id') for i in data['items'])


def test_list_portfolios_empty_has_hint(db):
    r = ToolExecutor.run('list_portfolios', {})
    assert r['status'] == 'success'
    assert r['data']['items'] == []
    assert '还没有' in r['data']['hint']


# ── 组合口径 XIRR ────────────────────────────────────────────────────────────
def test_scoped_by_id_matches_portfolio_engine(db, make_position, make_transaction):
    """指定组合时与 ``calculate_portfolio_xirr_by_id`` 逐值一致（本层不重写算账）。"""
    p = _portfolio(db)
    _seeded_position(db, make_position, make_transaction, portfolio_id=p.id)

    expected = calculate_portfolio_xirr_by_id(db, p.id, family_id=1)

    r = ToolExecutor.run('get_portfolio_performance', {'portfolio_id': p.id})
    assert r['status'] == 'success', r.get('msg')
    data = r['data']
    assert data['scope'] == 'portfolio'
    assert data['portfolio'] == {'portfolio_id': p.id, 'name': p.name}
    assert data['xirr'] == expected['xirr']
    assert data['current_value'] == expected['current_value']
    assert data['total_return'] == expected['total_return']


def test_scoped_by_name(db, make_position, make_transaction):
    """按名称（用户自然语言的叫法）也能落到同一口径。"""
    p = _portfolio(db)
    _seeded_position(db, make_position, make_transaction, portfolio_id=p.id)

    r = ToolExecutor.run('get_portfolio_performance', {'portfolio': '稳稳的幸福'})
    assert r['status'] == 'success', r.get('msg')
    assert r['data']['scope'] == 'portfolio'
    assert r['data']['portfolio']['portfolio_id'] == p.id


def test_scoped_name_unique_substring(db, make_position, make_transaction):
    """名称可用唯一子串（用户说「稳稳」也认）；多候选时**不猜**。"""
    p = _portfolio(db, '稳稳的幸福')
    _seeded_position(db, make_position, make_transaction, portfolio_id=p.id)

    ok = ToolExecutor.run('get_portfolio_performance', {'portfolio': '稳稳'})
    assert ok['status'] == 'success'
    assert ok['data']['portfolio']['portfolio_id'] == p.id

    _portfolio(db, '稳稳的成长')
    ambiguous = ToolExecutor.run('get_portfolio_performance', {'portfolio': '稳稳'})
    assert ambiguous['status'] == 'success'  # 不抛错（抛错会触发工具重试白花钱）
    assert ambiguous['data']['available'] is False
    assert ambiguous['data']['unavailable_reason'] == 'portfolio_ambiguous'
    assert {c['name'] for c in ambiguous['data']['candidates']} >= {'稳稳的幸福', '稳稳的成长'}


def test_unknown_portfolio_returns_candidates_not_error(db):
    p = _portfolio(db, '嘲风仰望星空')
    r = ToolExecutor.run('get_portfolio_performance', {'portfolio': '不存在的组合'})
    assert r['status'] == 'success'
    data = r['data']
    assert data['available'] is False
    assert data['unavailable_reason'] == 'portfolio_not_found'
    assert data['candidates'] == [{'portfolio_id': p.id, 'name': p.name}]
    assert data['hint']


# ── 未指定组合：全账户口径 + 组合清单（让模型能问「哪个组合」）─────────────────
def test_family_scope_lists_available_portfolios(db, make_position, make_transaction):
    p = _portfolio(db, '微盘小狮子')
    _seeded_position(db, make_position, make_transaction)

    r = ToolExecutor.run('get_portfolio_performance', {})
    assert r['status'] == 'success', r.get('msg')
    data = r['data']
    assert data['scope'] == 'family'
    assert data['portfolio'] is None
    assert data['available_portfolios'] == [{'portfolio_id': p.id, 'name': p.name}]
    assert '组合' in data['hint']


# ── 可见性：只判本组合触碰的账户 ─────────────────────────────────────────────
def test_hidden_account_inside_portfolio_blocks(db, make_position, make_transaction):
    p = _portfolio(db)
    pos = _seeded_position(db, make_position, make_transaction, portfolio_id=p.id)

    r = ToolExecutor.run(
        'get_portfolio_performance',
        {'portfolio_id': p.id},
        server_ctx={'visible_ledger_ids': [pos.ledger_id + 10000]},
    )
    assert r['status'] == 'success'
    assert r['data']['available'] is False
    assert r['data']['unavailable_reason'] == 'partial_visibility'


def test_unrelated_hidden_account_does_not_block(db, make_position, make_transaction):
    """家庭里另有看不见的账户、但不在本组合里 ⇒ 照常出数（不误伤）。"""
    p = _portfolio(db)
    pos = _seeded_position(db, make_position, make_transaction, portfolio_id=p.id)

    r = ToolExecutor.run(
        'get_portfolio_performance',
        {'portfolio_id': p.id},
        server_ctx={'visible_ledger_ids': [pos.ledger_id]},
    )
    assert r['status'] == 'success'
    assert r['data'].get('available') is not False
    assert r['data']['scope'] == 'portfolio'


# ── 注册一致性（能力全景 / 预筛集合相等的输入） ──────────────────────────────
def test_tools_registered_once_with_portfolio_params():
    names = [m['name'] for m in TOOLS_METADATA]
    assert names.count('list_portfolios') == 1
    assert names.count('get_portfolio_performance') == 1

    meta = next(m for m in TOOLS_METADATA if m['name'] == 'get_portfolio_performance')
    props = meta['parameters']['properties']
    assert 'portfolio' in props and 'portfolio_id' in props
    assert props['portfolio_id']['type'] == 'integer'
    # 组合维度不是必填：旧调用（全账户口径）必须继续可用
    assert not (set(meta['parameters'].get('required') or ()) & {'portfolio', 'portfolio_id'})
