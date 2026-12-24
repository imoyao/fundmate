# -*- coding: utf-8 -*-
"""Skill Manifest：解析与校验（Skill 层准入元数据，单一真源）。

口径见 ``docs/working-notes/agent-skill-integration-and-framework-evaluation-2026-12-17.md``
§4.3 / §12.1。Manifest 只描述「这个 Skill 是什么、需要什么、能不能用」，不负责执行；
执行仍走既有 ToolExecutor / connector。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

import yaml

_NAME_RE = re.compile(r'^[a-z0-9]+(?:-[a-z0-9]+)*$')
_KINDS = ('knowledge', 'tool_backed', 'remote_connector')
_RISK_TIERS = ('low', 'medium', 'high')
_INVOCATIONS = ('model', 'user', 'both')
_DATA_SCOPES = ('none', 'public', 'user_ledger')
_RUNTIMES = ('none', 'sidecar')
_STATUSES = ('draft', 'enabled', 'disabled')
_AVAILABILITIES = ('builtin', 'optional', 'entitled')
_PUBLISHERS = ('fundmate', 'third_party')

DESCRIPTION_MAX_CHARS = 1024
BODY_MAX_TOKENS_LIMIT = 8000


class SkillManifestError(ValueError):
    """Manifest 缺失、frontmatter 非法或必填字段类型不符。"""


@dataclass(frozen=True)
class SkillManifest:
    """一个 Skill 的准入元数据（不包含正文）。"""

    name: str
    version: str
    description: str
    kind: str
    risk_tier: str = 'low'
    triggers: tuple[str, ...] = ()
    invocation: str = 'both'
    requires_tools: tuple[str, ...] = ()
    allowed_tools: tuple[str, ...] = ()
    composes: tuple[str, ...] = ()
    data_scope: str = 'none'
    body_max_tokens: int = 2500
    runtime: str = 'none'
    entrypoint: str | None = None
    status: str = 'enabled'
    availability: str = 'builtin'
    entitlement: str | None = None
    publisher: str = 'fundmate'
    source: dict[str, Any] = field(default_factory=dict)


def read_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    """把 ``---`` 包围的 YAML frontmatter 与正文拆开。"""
    lines = text.splitlines()
    if not lines or lines[0].strip() != '---':
        raise SkillManifestError('缺少 YAML frontmatter（首行必须是 ---）')
    end = None
    for index in range(1, len(lines)):
        if lines[index].strip() == '---':
            end = index
            break
    if end is None:
        raise SkillManifestError('YAML frontmatter 未闭合（缺少结束 ---）')
    raw = '\n'.join(lines[1:end])
    try:
        data = yaml.safe_load(raw) or {}
    except yaml.YAMLError as exc:  # noqa: BLE001 - 统一转成领域异常
        raise SkillManifestError(f'YAML 解析失败: {exc}') from exc
    if not isinstance(data, dict):
        raise SkillManifestError('frontmatter 必须是映射')
    return data, '\n'.join(lines[end + 1 :])


def _str_tuple(value: Any, field_name: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, (list, tuple)):
        raise SkillManifestError(f'{field_name} 必须是列表')
    out = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise SkillManifestError(f'{field_name} 的每一项必须是非空字符串')
        out.append(item.strip())
    return tuple(out)


def _required_str(data: dict[str, Any], key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise SkillManifestError(f'缺少必填字段 {key}（非空字符串）')
    return value.strip()


def parse_manifest(path: Path) -> SkillManifest:
    """解析 ``SKILL.md`` 的 frontmatter 并返回 ``SkillManifest``。

    只做结构与类型解析；语义校验交给 :func:`validate_manifest`。
    """
    path = Path(path)
    if not path.is_file():
        raise SkillManifestError(f'找不到文件: {path}')
    data, _ = read_frontmatter(path.read_text(encoding='utf-8'))
    body_max_tokens = data.get('body_max_tokens', 2500)
    if not isinstance(body_max_tokens, int) or isinstance(body_max_tokens, bool):
        raise SkillManifestError('body_max_tokens 必须是整数')
    source = data.get('source') or {}
    if not isinstance(source, dict):
        raise SkillManifestError('source 必须是映射')
    return SkillManifest(
        name=_required_str(data, 'name'),
        version=_required_str(data, 'version'),
        description=_required_str(data, 'description'),
        kind=_required_str(data, 'kind'),
        risk_tier=str(data.get('risk_tier') or 'low'),
        triggers=_str_tuple(data.get('triggers'), 'triggers'),
        invocation=str(data.get('invocation') or 'both'),
        requires_tools=_str_tuple(data.get('requires_tools'), 'requires_tools'),
        allowed_tools=_str_tuple(data.get('allowed_tools'), 'allowed_tools'),
        composes=_str_tuple(data.get('composes'), 'composes'),
        data_scope=str(data.get('data_scope') or 'none'),
        body_max_tokens=body_max_tokens,
        runtime=str(data.get('runtime') or 'none'),
        entrypoint=data.get('entrypoint'),
        status=str(data.get('status') or 'enabled'),
        availability=str(data.get('availability') or 'builtin'),
        entitlement=data.get('entitlement'),
        publisher=str(data.get('publisher') or 'fundmate'),
        source=source,
    )


def _check_enums(manifest: SkillManifest) -> list[str]:
    checks = (
        ('kind', manifest.kind, _KINDS),
        ('risk_tier', manifest.risk_tier, _RISK_TIERS),
        ('invocation', manifest.invocation, _INVOCATIONS),
        ('data_scope', manifest.data_scope, _DATA_SCOPES),
        ('runtime', manifest.runtime, _RUNTIMES),
        ('status', manifest.status, _STATUSES),
        ('availability', manifest.availability, _AVAILABILITIES),
        ('publisher', manifest.publisher, _PUBLISHERS),
    )
    return [f'{label} 非法: {value!r}' for label, value, allowed in checks if value not in allowed]


def _check_combinations(manifest: SkillManifest) -> list[str]:
    errors: list[str] = []
    if manifest.kind == 'knowledge' and manifest.data_scope != 'none':
        errors.append('knowledge 类型不得声明 data_scope != none')
    if manifest.kind == 'knowledge' and manifest.runtime != 'none':
        errors.append('knowledge 类型不得声明 runtime != none')
    if manifest.runtime == 'none' and manifest.entrypoint:
        errors.append('runtime=none 时不得声明 entrypoint')
    if manifest.runtime != 'none' and not manifest.entrypoint:
        errors.append('runtime != none 时必须声明 entrypoint')
    if manifest.risk_tier == 'high' and manifest.status == 'enabled':
        errors.append('risk_tier=high 默认不得启用（先降风险或改 draft）')
    if manifest.availability == 'entitled' and not manifest.entitlement:
        errors.append('availability=entitled 时必须声明 entitlement')
    return errors


def validate_manifest(manifest: SkillManifest, registered_tools: Iterable[str] | None = None) -> list[str]:
    """返回语义校验错误列表（空列表 = 通过）。"""
    errors = _check_enums(manifest)
    if not _NAME_RE.match(manifest.name):
        errors.append(f'name 必须是小写连字符命名: {manifest.name!r}')
    if len(manifest.description) > DESCRIPTION_MAX_CHARS:
        errors.append(f'description 超过 {DESCRIPTION_MAX_CHARS} 字符')
    if not (0 < manifest.body_max_tokens <= BODY_MAX_TOKENS_LIMIT):
        errors.append(f'body_max_tokens 必须在 1..{BODY_MAX_TOKENS_LIMIT} 之间')
    errors.extend(_check_combinations(manifest))
    if registered_tools is not None:
        missing = sorted(set(manifest.requires_tools) - set(registered_tools))
        if missing:
            errors.append(f'requires_tools 未注册: {", ".join(missing)}')
    errors.extend(_check_declared_only_fields(manifest))
    return errors


def _check_declared_only_fields(manifest: SkillManifest) -> list[str]:
    """``allowed_tools`` / ``composes`` 这两个字段**没有任何运行时消费方**（#1679）。

    「声明了却没人读」= 契约谎报：作者填了以为生效，实际一行都没执行。两条处置里
    选了「显式拒收非空」——不静默放行一个假的约束（那比没这个字段更糟），也不擅自
    删除字段（已落库 / 已有包在用 ``[]`` 占位，删字段是 schema 变更，留给拍板）。
    真正要接线时，在这里把它改成对调用点的校验即可。
    """
    errors: list[str] = []
    if manifest.allowed_tools:
        errors.append('allowed_tools 当前无运行时消费方，非空声明无效（接线前请留空）')
    if manifest.composes:
        errors.append('composes 当前无运行时消费方，非空声明无效（接线前请留空）')
    return errors
