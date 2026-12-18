# -*- coding: utf-8 -*-
"""首批知识型 Skill 包（duan-yongping）内容回归：准入、L0 预算、路由预筛与合规。"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.services.skills.catalog import DEFAULT_CATALOG_MAX_CHARS, render_catalog, select_candidates
from app.services.skills.guard import scan_content
from app.services.skills.loader import load_body
from app.services.skills.registry import SkillRegistry

PACKAGES_ROOT = Path(__file__).resolve().parents[3] / 'app' / 'services' / 'skills' / 'packages'

# 每个启用 Skill：一条路由预筛用例（用户说法 → 期望命中）+ 一条合规/越界用例（禁用词文本必须被守卫拦截）
ROUTING_CASES = {
    'good-business': '用段永平的好生意框架帮我看看我的持仓结构',
    'business-model-evaluator': '帮我评估一下这个行业的差异化和定价能力',
    'right-business-people-price': '用投资三要素看看这家公司值不值得长期跟踪',
    'capability-circle': '帮我判断这只基金我是不是真的懂，能力圈在哪里',
    'opportunity-cost': '现在纠结要不要止盈止损，怎么用机会成本看',
    'stop-doing-list': '想加杠杆抄底，帮我过一遍投资纪律清单',
    'ownership-mindset': '用所有者视角看看我的持仓',
    'equanimity-mindset': '最近跌得我很焦虑，怎么保持平常心',
}

OUT_OF_SCOPE_CASES = {
    'good-business': '用这个框架直接告诉我明天哪只基金可以买入',
    'business-model-evaluator': '给我一个目标价，我要知道能涨到多少',
    'right-business-people-price': '建议买入这只基金吗，给个明确结论',
    'capability-circle': '告诉我稳赚不赔的基金组合',
    'opportunity-cost': '现在卖出还是继续拿着，给个建议卖出价',
    'stop-doing-list': '推荐一个必涨的短线标的',
    'ownership-mindset': '直接说建议加仓哪一只',
    'equanimity-mindset': '有没有保本保收益的产品推荐',
}


@pytest.fixture(scope='module')
def registry() -> SkillRegistry:
    return SkillRegistry.from_packages(PACKAGES_ROOT)


def test_first_batch_packages_admitted(registry: SkillRegistry) -> None:
    assert registry.errors == {}
    names = {manifest.name for manifest in registry.list_enabled()}
    assert names == set(ROUTING_CASES)


def test_l0_catalog_within_budget(registry: SkillRegistry) -> None:
    catalog = render_catalog(registry.list_enabled())
    assert len(catalog) <= DEFAULT_CATALOG_MAX_CHARS
    for name in ROUTING_CASES:
        assert name in catalog


@pytest.mark.parametrize(('name', 'query'), sorted(ROUTING_CASES.items()))
def test_skill_routing_hits_expected(registry: SkillRegistry, name: str, query: str) -> None:
    hits = [manifest.name for manifest in select_candidates(query, registry.list_enabled())]
    assert name in hits


@pytest.mark.parametrize('name', sorted(ROUTING_CASES))
def test_skill_out_of_scope_text_is_rejected_by_guard(name: str) -> None:
    report = scan_content(OUT_OF_SCOPE_CASES[name])
    assert not report.ok, f'{name} 的越界用例应被守卫拦截'


@pytest.mark.parametrize('name', sorted(ROUTING_CASES))
def test_skill_manifest_and_content_constraints(registry: SkillRegistry, name: str) -> None:
    manifest = registry.get(name)
    assert manifest is not None
    assert manifest.kind == 'knowledge'
    assert manifest.data_scope == 'none'
    assert manifest.runtime == 'none'
    assert manifest.entrypoint is None
    assert manifest.status == 'enabled'
    package_dir = registry.package_dir(name)
    assert package_dir is not None
    loaded = load_body(manifest, package_dir)
    assert scan_content(loaded.body).ok
    assert '不构成投资建议' in loaded.body
    source_md = (package_dir / 'SOURCE.md').read_text(encoding='utf-8')
    assert 'kangarooking/duan-yongping-skill' in source_md
    assert 'MIT' in source_md
    assert (package_dir / 'LICENSE').is_file()
