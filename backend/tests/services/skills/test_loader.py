# -*- coding: utf-8 -*-
"""Skill 渐进披露加载：L1 正文预算与 L2 引用白名单。"""

import pytest

from app.services.skills.loader import SkillLoadError, estimate_tokens, load_body, load_reference
from app.services.skills.manifest import SkillManifest


def _manifest(**overrides):
    base = dict(
        name='good-business',
        version='1.0.0',
        description='检查清单',
        kind='knowledge',
        body_max_tokens=50,
    )
    base.update(overrides)
    return SkillManifest(**base)


def _package(tmp_path, body='逐项核对事实，不构成投资建议。'):
    package = tmp_path / 'good-business'
    package.mkdir()
    (package / 'SKILL.md').write_text(
        '---\nname: good-business\nversion: "1.0.0"\ndescription: 检查清单\nkind: knowledge\n---\n\n' + body + '\n',
        encoding='utf-8',
    )
    return package


def test_load_body_strips_frontmatter_and_counts(tmp_path):
    loaded = load_body(_manifest(), _package(tmp_path))
    assert loaded.body == '逐项核对事实，不构成投资建议。'
    assert loaded.body_chars == len(loaded.body)
    assert loaded.body_tokens == estimate_tokens(loaded.body)


def test_load_body_rejects_over_budget(tmp_path):
    package = _package(tmp_path, body='很长' * 200)
    with pytest.raises(SkillLoadError, match='body_max_tokens'):
        load_body(_manifest(body_max_tokens=50), package)


def test_load_reference_reads_and_truncates(tmp_path):
    package = _package(tmp_path)
    ref_dir = package / 'references'
    ref_dir.mkdir()
    (ref_dir / 'notes.md').write_text('A' * 100, encoding='utf-8')
    manifest = _manifest()
    assert load_reference(manifest, package, 'notes.md', max_chars=20) == 'A' * 20 + '\n…（已截断）'


@pytest.mark.parametrize('rel_path', ['../SKILL.md', '/etc/passwd', 'sub/../../SKILL.md', ''])
def test_load_reference_rejects_escape_and_empty(tmp_path, rel_path):
    package = _package(tmp_path)
    with pytest.raises(SkillLoadError):
        load_reference(_manifest(), package, rel_path)


def test_load_reference_rejects_missing(tmp_path):
    package = _package(tmp_path)
    with pytest.raises(SkillLoadError, match='不存在'):
        load_reference(_manifest(), package, 'missing.md')
