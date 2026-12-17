# -*- coding: utf-8 -*-
"""经理深画像 service 单测（2026-12-17，全部替身，不联网、不烧积分）。

守护四件事：
1. mgr_code → sfg_manager 入参映射（name + inst_name 都必传）；
2. 定期报告观点：**经理原话默认展示、平台 AI 定性标签分离到 platform_view**（合规边界）；
3. 主观 section（观点/报告文本）不进客观 sections；
4. 外部源失败 / 缺机构名 → 降级，不抛异常、不编造。
"""

from app.services.manager import manager_seefundgo as svc


class _FakeDb:
    pass


def _patch_profile(monkeypatch, value):
    monkeypatch.setattr(svc, 'build_manager_profile', lambda db, code, fund_limit=20: value)


def _opinion_payload():
    """一条真实形态的观点：原话字段 + 平台 AI 定性字段混在一起。"""
    return {
        'items': [{
            'opinion': '未来关键在于打破消费低迷，关注人工智能驱动的科技创新。',
            'info_source': '定期报告:半年度报告',
            'publish_date': '2026-06-30',
            'end_date': '2026-06-30',
            'symbol': '009342',
            'style_type': '专业分析型',
            'style_reason': '展现了极强的专业性和分析深度',
            'style_attitude': '真诚沟通型',
            'buy_industry': '电子、通信、人工智能',
            'sell_industry': '房地产、食品饮料',
            'unclear_industry': None,
        }],
        '_source': 'SRC_OPINION',
        '_attribution': {'line': '数据来源：见基行事MCP（fundfof.com）',
                         'disclaimer': '仅供参考，不构成投资建议。'},
    }


def test_maps_name_and_company_to_sfg_manager(monkeypatch):
    """入参是 name + company（机构名），不是 mgr_code。"""
    _patch_profile(monkeypatch, {'name': '张坤', 'company': '易方达', 'company_full_name': '易方达基金管理有限公司'})
    calls = []

    def fake_call(cap, args, *, user_id, question=''):
        calls.append((cap, args, user_id))
        if cap == 'manager':
            return {'ok': True, 'data': {'items': [], '_source': 'SRC'}}
        return {'ok': True, 'data': _opinion_payload()}

    monkeypatch.setattr(svc, 'sfg_call', fake_call)
    out = svc.build_manager_deep_profile(_FakeDb(), 'MGR_abc', 'u1')

    manager_args = [a for c, a, _ in calls if c == 'manager'][0]
    assert manager_args == {'name': '张坤', 'inst_name': '易方达'}
    assert all(u == 'u1' for _, _, u in calls)
    assert out['name'] == '张坤'
    assert out['degraded'] is False
    assert out['attribution'] == 'SRC'


def test_manager_opinion_fixed_params_only(monkeypatch):
    """观点能力只传 params（method/path 由 provider 锁死，不在此层出现）。"""
    _patch_profile(monkeypatch, {'name': '张坤', 'company': '易方达'})
    seen = {}

    def fake_call(cap, args, *, user_id, question=''):
        if cap == 'manager_opinion':
            seen['opinion_args'] = args
        return {'ok': True, 'data': {} if cap == 'manager' else _opinion_payload()}

    monkeypatch.setattr(svc, 'sfg_call', fake_call)
    svc.build_manager_deep_profile(_FakeDb(), 'MGR_abc', 'u1')
    assert seen['opinion_args'] == {'params': {'manager': '张坤', 'inst_name': '易方达'}}


def test_opinion_splits_public_quote_and_platform_labels(monkeypatch):
    """原话进 public（默认展示），AI 定性/行业倾向进 platform_view（折叠）。"""
    _patch_profile(monkeypatch, {'name': '张坤', 'company': '易方达'})
    monkeypatch.setattr(svc, 'sfg_call', lambda cap, a, **k: {
        'ok': True,
        'data': _opinion_payload() if cap == 'manager_opinion' else {'items': []},
    })
    out = svc.build_manager_deep_profile(_FakeDb(), 'MGR_x', 'u1')

    assert len(out['opinions']) == 1
    op = out['opinions'][0]
    assert op['public']['opinion'].startswith('未来关键在于')
    assert op['public']['info_source'] == '定期报告:半年度报告'
    assert op['public']['symbol'] == '009342'
    # 平台标签全在折叠区，且不含原话字段
    assert 'style_attitude' in op['platform_view']
    assert 'buy_industry' in op['platform_view']
    assert 'opinion' not in op['platform_view']
    # 空值字段（unclear_industry=None）不塞进折叠区
    assert 'unclear_industry' not in op['platform_view']
    assert out['opinion_attribution'] == 'SRC_OPINION'
    assert out['opinion_disclaimer'] == '仅供参考，不构成投资建议。'


def test_opinion_skips_row_without_quote(monkeypatch):
    """无经理原话的行不展示——避免只剩平台标签的空壳。"""
    _patch_profile(monkeypatch, {'name': '张三', 'company': '某某基金'})
    payload = {'items': [{'style_type': '专业分析型', 'style_attitude': '真诚沟通型'}]}

    def fake_call(cap, a, **k):
        return {'ok': True, 'data': payload if cap == 'manager_opinion' else {'items': []}}

    monkeypatch.setattr(svc, 'sfg_call', fake_call)
    out = svc.build_manager_deep_profile(_FakeDb(), 'MGR_x', 'u1')
    assert out['opinions'] == []


def test_opinion_failure_degrades_alone(monkeypatch):
    """观点源失败只清空观点区，不拖累客观画像（degraded 仍 False）。"""
    _patch_profile(monkeypatch, {'name': '张三', 'company': '某某基金'})

    def fake_call(cap, a, **k):
        if cap == 'manager_opinion':
            return {'ok': False, 'error': '积分不足'}
        return {'ok': True, 'data': {'items': [{'label': '经理画像', 'ok': True, 'data': {}}]}}

    monkeypatch.setattr(svc, 'sfg_call', fake_call)
    out = svc.build_manager_deep_profile(_FakeDb(), 'MGR_x', 'u1')
    assert out['degraded'] is False
    assert len(out['sections']) == 1
    assert out['opinions'] == []


def test_filters_subjective_sections_compliance(monkeypatch):
    """客观 sections 只保留白名单；经理观点/报告文本不得混入。"""
    _patch_profile(monkeypatch, {'name': '张三', 'company': '某某基金'})
    monkeypatch.setattr(svc, 'sfg_call', lambda *a, **k: {
        'ok': True,
        'data': {'items': [
            {'label': '经理画像', 'ok': True, 'data': {'psn_name': '张三'}},
            {'label': '分年度业绩', 'ok': True, 'data': [{'year': 2024}]},
            {'label': '经理观点', 'ok': True, 'data': {'view': '看好科技'}},
            {'label': '报告文本', 'ok': True, 'data': {'text': '...'}},
            {'label': '经理画像', 'ok': False, 'data': None},
        ]},
    })
    out = svc.build_manager_deep_profile(_FakeDb(), 'MGR_x', 'u1')
    labels = [s['label'] for s in out['sections']]
    assert labels == ['经理画像', '分年度业绩']
    assert all('观点' not in l and '报告' not in l for l in labels)


def test_degrades_when_company_missing(monkeypatch):
    """缺机构名降级（sfg_manager 两个参数都必传，不猜）。"""
    _patch_profile(monkeypatch, {'name': '张三', 'company': None, 'company_full_name': None})
    called = []
    monkeypatch.setattr(svc, 'sfg_call', lambda *a, **k: called.append(1) or {'ok': True, 'data': {}})
    out = svc.build_manager_deep_profile(_FakeDb(), 'MGR_x', 'u1')
    assert out['degraded'] is True
    assert not called  # 没配齐参数就不打上游（不烧积分）


def test_degrades_on_upstream_failure(monkeypatch):
    """主源失败转 degraded，不抛异常。"""
    _patch_profile(monkeypatch, {'name': '张三', 'company': '某某基金'})
    monkeypatch.setattr(svc, 'sfg_call', lambda *a, **k: {'ok': False, 'error': '积分不足'})
    out = svc.build_manager_deep_profile(_FakeDb(), 'MGR_x', 'u1')
    assert out['degraded'] is True
    assert out['sections'] == []


def test_returns_none_for_unknown_manager(monkeypatch):
    _patch_profile(monkeypatch, None)
    assert svc.build_manager_deep_profile(_FakeDb(), 'MGR_none', 'u1') is None
