# -*- coding: utf-8 -*-
"""Skill manifest 解析与校验。"""

import pytest

from app.services.skills.manifest import (
    SkillManifest,
    SkillManifestError,
    parse_manifest,
    validate_manifest,
)


def _write_skill(tmp_path, name='good-business', extra=''):
    package = tmp_path / name
    package.mkdir()
    (package / 'SKILL.md').write_text(
        '---\n'
        f'name: {name}\n'
        'version: "1.0.0"\n'
        'description: 判断企业竞争优势的检查清单\n'
        'kind: knowledge\n'
        'triggers: ["护城河", "商业模式"]\n'
        f'{extra}'
        '---\n\n正文：逐项核对事实，不构成投资建议。\n',
        encoding='utf-8',
    )
    return package


def test_parse_manifest_returns_typed_fields(tmp_path):
    manifest = parse_manifest(_write_skill(tmp_path) / 'SKILL.md')
    assert manifest.name == 'good-business'
    assert manifest.kind == 'knowledge'
    assert manifest.triggers == ('护城河', '商业模式')
    assert manifest.runtime == 'none'
    assert manifest.availability == 'builtin'
    assert validate_manifest(manifest, registered_tools=()) == []


def test_parse_manifest_rejects_missing_frontmatter(tmp_path):
    path = tmp_path / 'SKILL.md'
    path.write_text('没有 frontmatter 的正文', encoding='utf-8')
    with pytest.raises(SkillManifestError):
        parse_manifest(path)


def test_parse_manifest_rejects_missing_required_field(tmp_path):
    package = tmp_path / 'bad'
    package.mkdir()
    (package / 'SKILL.md').write_text('---\nname: bad\n---\n正文\n', encoding='utf-8')
    with pytest.raises(SkillManifestError):
        parse_manifest(package / 'SKILL.md')


def _manifest(**overrides):
    base = dict(
        name='good-business',
        version='1.0.0',
        description='检查清单',
        kind='knowledge',
    )
    base.update(overrides)
    return SkillManifest(**base)


def test_validate_manifest_rejects_bad_name_and_kind():
    errors = validate_manifest(_manifest(name='Bad_Name', kind='prompt'))
    assert any('name' in e for e in errors)
    assert any('kind' in e for e in errors)


def test_knowledge_must_not_declare_runtime_or_scope():
    errors = validate_manifest(_manifest(runtime='sidecar', entrypoint='run.py', data_scope='user_ledger'))
    assert any('data_scope' in e for e in errors)
    assert any('runtime' in e for e in errors)


def test_requires_tools_must_be_registered():
    manifest = _manifest(kind='tool_backed', requires_tools=('get_fund_style',))
    assert validate_manifest(manifest, registered_tools=('get_fund_style',)) == []
    errors = validate_manifest(manifest, registered_tools=())
    assert any('requires_tools' in e for e in errors)


def test_entitled_requires_entitlement_key():
    errors = validate_manifest(_manifest(availability='entitled'))
    assert any('entitlement' in e for e in errors)


def test_high_risk_cannot_be_enabled():
    errors = validate_manifest(_manifest(risk_tier='high', status='enabled'))
    assert any('risk_tier=high' in e for e in errors)
