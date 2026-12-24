# -*- coding: utf-8 -*-
"""经理详情页 FOF 画像接入（B 阶段）判据。

覆盖四件事：
1. **年化动态分母**：分母 = 收益数组年数，注入"多一年"fixture 必须让结果改变
   （写死分母的实现会转红）；
2. **缓存命中零 MCP**：二次访问已落库快照，绝不再打取数 seam；
3. **变更检测 + 降级**：上游 hupdatetime 未变只更 fetched_at、不改 payload；
   MCP 失败用旧快照兜底、无旧快照返回 None（不造数）；
4. **provider / 凭据接线**：seefundgo 已注册、系统 token 映射存在、scope=PLATFORM_PUBLIC。
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta

from app.core.time_utils import now_shanghai
from app.domains.funds.models import ManagerProfileCache
from app.services.manager import manager_profile_on_demand as on_demand
from app.services.manager.manager_profile_fof import (
    EMPTY_FOF,
    build_fof_profile,
    geometric_annualized,
    number,
)


def _sections_text(annual=None, profile=None, turnover=None):
    """构造 sfg_manager 的 items 文本（与真机返回同形）。"""
    items = []
    if profile is not None:
        items.append({'label': '经理画像', 'ok': True, 'data': profile})
    if annual is not None:
        items.append({'label': '分年度业绩', 'ok': True, 'data': annual})
    if turnover is not None:
        items.append({'label': '换手率', 'ok': True, 'data': turnover})
    return json.dumps({'items': items, '_source': '数据来源：见基行事MCP（fundfof.com）'}, ensure_ascii=False)


PROFILE = {
    'experience_time': 5.99,
    'net_value': 25863980505.25,
    'fund_num_actual': 10,
    'back_ground': '董辰，男，上海理工大学金融学硕士。',
    'hupdatetime': '2026-07-23T08:00:34',
}
ANNUAL = [
    {'year': 2020, 'annual_yield': 0.019786, 'max_drawdown': -0.0628, 'return_rate': 0.0476},
    {'year': 2021, 'annual_yield': 0.20155, 'max_drawdown': -0.0601, 'return_rate': 0.2097},
    {'year': 2022, 'annual_yield': 0.009679, 'max_drawdown': -0.1021, 'return_rate': 0.0100},
]


# ── 1. 纯函数 ──


def test_number_rejects_bool_and_nonfinite():
    assert number(True) is None
    assert number('0.1') is None
    assert number(float('nan')) is None
    assert number(0) == 0.0  # 0 是合法值，不是缺失


def test_geometric_annualized_dynamic_denominator():
    """分母是数组年数：加一年后结果必须变（写死 n 的实现转红）。"""
    two = geometric_annualized([{'annual_yield': 0.10}, {'annual_yield': 0.20}])
    three = geometric_annualized([{'annual_yield': 0.10}, {'annual_yield': 0.20}, {'annual_yield': 0.15}])
    assert two is not None and three is not None
    assert two != three
    # 手工核对：几何均值
    assert abs(two - ((1.1 * 1.2) ** 0.5 - 1)) < 1e-6


def test_geometric_annualized_rejects_bad_input():
    assert geometric_annualized([]) is None
    assert geometric_annualized([{'annual_yield': -1.5}]) is None
    assert geometric_annualized([{'annual_yield': None}]) is None


def test_parse_sections_all_blocks():
    text = _sections_text(
        profile=PROFILE, annual=ANNUAL, turnover=[{'report_date': '2026-06-30', 'turnover_rate': 1.5}]
    )
    p = on_demand._parse_sections(text)
    assert p is not None
    assert p['profile']['experience_time'] == 5.99
    assert len(p['annual']) == 3
    assert p['upstream_updated_at'] == PROFILE['hupdatetime']


# ── 2. 缓存命中零 MCP ──


def test_ensure_profile_cache_hit_never_calls_mcp(monkeypatch, db):
    on_demand.reset_state()
    payload = on_demand._parse_sections(_sections_text(profile=PROFILE, annual=ANNUAL))
    # 把 as_of 钉到今天，模拟刚拉过的新鲜快照（否则 2022 数据会被判 stale）。
    payload['as_of'] = {
        'profile': now_shanghai().date().isoformat(),
        'annual': now_shanghai().date().isoformat(),
    }
    db.add(
        ManagerProfileCache(
            mgr_code='abc123',
            payload_json=payload,
            fetched_at=now_shanghai(),
            upstream_updated_at=PROFILE['hupdatetime'],
            source='seefundgo',
            status='ok',
        )
    )
    db.commit()

    def fail(*a, **k):
        raise AssertionError('缓存命中时绝不能打 MCP')

    monkeypatch.setattr(on_demand, '_fetch_from_mcp', fail)
    got = on_demand.ensure_profile(db, 'abc123', '董辰', '华泰柏瑞')
    assert got == payload


# ── 3. 变更检测 + 降级 ──


def test_upsert_unchanged_upstream_only_touches_fetched_at(db):
    payload = on_demand._parse_sections(_sections_text(profile=PROFILE, annual=ANNUAL))
    # SQLite 取回的 DateTime 是 naive，测试也用 naive 构造避免 aware/naive 比较报错。
    old_time = datetime.now() - timedelta(days=10)
    db.add(
        ManagerProfileCache(
            mgr_code='uq1',
            payload_json=payload,
            fetched_at=old_time,
            upstream_updated_at=PROFILE['hupdatetime'],
            source='seefundgo',
            status='ok',
        )
    )
    db.commit()

    on_demand._upsert(db, 'uq1', payload)  # hupdatetime 未变
    row = db.query(ManagerProfileCache).filter(ManagerProfileCache.mgr_code == 'uq1').first()
    assert row.payload_json == payload  # payload 未重写
    assert row.fetched_at > old_time  # 只更抓取时刻


def test_ensure_profile_fallback_to_old_on_failure(monkeypatch, db):
    on_demand.reset_state()
    payload = on_demand._parse_sections(_sections_text(profile=PROFILE, annual=ANNUAL))
    db.add(
        ManagerProfileCache(
            mgr_code='fb1',
            payload_json=payload,
            fetched_at=now_shanghai() - timedelta(days=40),
            upstream_updated_at=PROFILE['hupdatetime'],
            source='seefundgo',
            status='ok',
        )
    )
    db.commit()
    monkeypatch.setattr(on_demand, '_fetch_from_mcp', lambda *a, **k: None)
    got = on_demand.ensure_profile(db, 'fb1', '董辰', '华泰柏瑞')
    assert got == payload  # 过期 + 拉取失败 → 旧快照兜底，不空


def test_ensure_profile_no_cache_no_data_returns_none(monkeypatch, db):
    on_demand.reset_state()
    monkeypatch.setattr(on_demand, '_fetch_from_mcp', lambda *a, **k: None)
    got = on_demand.ensure_profile(db, 'nc1', '不存在', '某公司')
    assert got is None  # 无旧快照 + 拉取失败 → None，不造数


# ── 4. 出参装配 ──


def test_build_fof_profile_maps_fields(monkeypatch, db):
    payload = on_demand._parse_sections(_sections_text(profile=PROFILE, annual=ANNUAL))
    monkeypatch.setattr(on_demand, 'ensure_profile', lambda *a, **k: payload)
    out = build_fof_profile(db, 'x', '董辰', None)
    assert out['fof_experience_years'] == 5.99
    assert out['fof_scale_yi'] == 258.64
    assert out['fof_fund_count'] == 10
    assert out['fof_bio'] == PROFILE['back_ground']
    assert len(out['fof_annual']) == 3
    assert out['fof_tenure_annualized'] is not None


def test_build_fof_profile_empty_when_no_data(monkeypatch, db):
    monkeypatch.setattr(on_demand, 'ensure_profile', lambda *a, **k: None)
    assert build_fof_profile(db, 'x', '董辰', None) == EMPTY_FOF


# ── 5. provider / 凭据接线 ──


def test_seefundgo_registered_and_public_scope():
    from app.services.mcp.credentials import DataScope, token_env_name
    from app.services.mcp.registry import get_provider, provider_names

    assert 'seefundgo' in provider_names()
    p = get_provider('seefundgo')
    assert p.tool_for('manager_profile') == 'sfg_manager'
    assert p.scope_of('manager_profile') == DataScope.PLATFORM_PUBLIC
    assert token_env_name('seefundgo') == 'FUNDFOF_MCP_TOKEN'
