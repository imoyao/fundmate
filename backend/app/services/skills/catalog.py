# -*- coding: utf-8 -*-
"""L0 目录渲染与触发词预筛（确定性、可预算）。

L0 只放「name + 一句话描述 + 触发词」，每轮常驻；总长超限在启动期报错，
避免随着 Skill 增长悄悄挤占上下文预算（报告 §4.4）。
"""

from __future__ import annotations

from typing import Iterable

from app.services.skills.manifest import SkillManifest

DEFAULT_CATALOG_MAX_CHARS = 1200
DEFAULT_DESCRIPTION_MAX_CHARS = 120
DEFAULT_CANDIDATE_LIMIT = 5


class CatalogBudgetError(ValueError):
    """L0 目录超过字符预算。"""


def _one_line(text: str) -> str:
    return ' '.join((text or '').split())


def render_catalog(manifests: Iterable[SkillManifest], max_chars: int = DEFAULT_CATALOG_MAX_CHARS) -> str:
    """渲染 L0 目录（按 name 排序，确定性输出）。"""
    lines: list[str] = []
    for manifest in sorted(manifests, key=lambda item: item.name):
        desc = _one_line(manifest.description)
        if len(desc) > DEFAULT_DESCRIPTION_MAX_CHARS:
            desc = desc[: DEFAULT_DESCRIPTION_MAX_CHARS - 1] + '…'
        line = f'- {manifest.name}: {desc}'
        triggers = '/'.join(manifest.triggers[:6])
        if triggers:
            line += f' [触发: {triggers}]'
        lines.append(line)
    text = '\n'.join(lines)
    if len(text) > max_chars:
        raise CatalogBudgetError(f'L0 目录 {len(text)} 字符超过预算 {max_chars}')
    return text


def select_candidates(
    text: str,
    manifests: Iterable[SkillManifest],
    *,
    limit: int = DEFAULT_CANDIDATE_LIMIT,
) -> list[SkillManifest]:
    """按窄触发词做确定性预筛（宁可漏，不可错；上限 ``limit``）。"""
    lowered = (text or '').casefold()
    if not lowered:
        return []
    hits: list[SkillManifest] = []
    for manifest in sorted(manifests, key=lambda item: item.name):
        if any(trigger.casefold() in lowered for trigger in manifest.triggers if trigger):
            hits.append(manifest)
            if len(hits) >= limit:
                break
    return hits
