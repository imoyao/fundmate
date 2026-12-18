# -*- coding: utf-8 -*-
"""Skill 渐进披露加载：L1 正文与 L2 引用。

约束（报告 §4.4 / §12.1）：
- L1 正文按 ``body_max_tokens`` 硬校验，超限拒载而不是静默截断；
- L2 只允许 ``references/`` 下的白名单相对路径，拒绝 ``..`` / 绝对路径；
- 不给模型「读任意文件」的能力，读取由后端完成。
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

from app.services.skills.manifest import SkillManifest, read_frontmatter

DEFAULT_REFERENCE_MAX_CHARS = 20000


class SkillLoadError(ValueError):
    """正文或引用读取失败（缺失、越界、超限）。"""


@dataclass(frozen=True)
class LoadedSkill:
    manifest: SkillManifest
    body: str
    body_chars: int
    body_tokens: int


def estimate_tokens(text: str) -> int:
    """粗略 token 估算（中文按 4 字符 ≈ 1 token 的上界口径，只用于预算闸门）。"""
    if not text:
        return 0
    return math.ceil(len(text) / 4)


def load_body(manifest: SkillManifest, package_dir: Path) -> LoadedSkill:
    """读取并校验 L1 正文（``SKILL.md`` 去 frontmatter）。"""
    path = Path(package_dir) / 'SKILL.md'
    if not path.is_file():
        raise SkillLoadError(f'缺少 SKILL.md: {path}')
    _, body = read_frontmatter(path.read_text(encoding='utf-8'))
    body = body.strip()
    tokens = estimate_tokens(body)
    if tokens > manifest.body_max_tokens:
        raise SkillLoadError(f'正文超出 body_max_tokens（{tokens} > {manifest.body_max_tokens}）')
    return LoadedSkill(manifest=manifest, body=body, body_chars=len(body), body_tokens=tokens)


def load_reference(
    manifest: SkillManifest,
    package_dir: Path,
    rel_path: str,
    *,
    max_chars: int = DEFAULT_REFERENCE_MAX_CHARS,
) -> str:
    """读取 L2 引用（仅限 ``references/`` 目录下的相对路径）。"""
    if not rel_path or not rel_path.strip():
        raise SkillLoadError('引用路径不能为空')
    rel = Path(rel_path)
    if rel.is_absolute() or '..' in rel.parts:
        raise SkillLoadError(f'非法引用路径: {rel_path}')
    references_root = (Path(package_dir) / 'references').resolve()
    target = (references_root / rel).resolve()
    if not target.is_relative_to(references_root):
        raise SkillLoadError(f'引用路径越界: {rel_path}')
    if not target.is_file():
        raise SkillLoadError(f'引用不存在: {rel_path}')
    text = target.read_text(encoding='utf-8')
    if len(text) > max_chars:
        return text[:max_chars] + '\n…（已截断）'
    return text
