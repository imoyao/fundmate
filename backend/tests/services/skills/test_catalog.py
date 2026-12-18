# -*- coding: utf-8 -*-
"""L0 目录渲染与触发词预筛。"""

import pytest

from app.services.skills.catalog import CatalogBudgetError, render_catalog, select_candidates
from app.services.skills.manifest import SkillManifest


def _m(name, description='检查清单', triggers=()):
    return SkillManifest(
        name=name,
        version='1.0.0',
        description=description,
        kind='knowledge',
        triggers=tuple(triggers),
    )


def test_render_catalog_is_sorted_and_deterministic():
    a = _m('zeta-skill', triggers=('护城河',))
    b = _m('alpha-skill')
    out = render_catalog([a, b])
    assert out.splitlines() == [
        '- alpha-skill: 检查清单',
        '- zeta-skill: 检查清单 [触发: 护城河]',
    ]


def test_render_catalog_raises_over_budget():
    manifests = [_m(f'skill-{i}', description='很长的描述' * 30) for i in range(5)]
    with pytest.raises(CatalogBudgetError):
        render_catalog(manifests, max_chars=100)


def test_select_candidates_matches_triggers_and_respects_limit():
    manifests = [
        _m('a', triggers=('护城河',)),
        _m('b', triggers=('商业模式',)),
        _m('c', triggers=('分红',)),
    ]
    hits = select_candidates('帮我看看护城河和商业模式，顺便看分红', manifests, limit=2)
    assert [m.name for m in hits] == ['a', 'b']
    assert select_candidates('', manifests) == []
