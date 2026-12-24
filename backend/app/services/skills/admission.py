# -*- coding: utf-8 -*-
"""Skill 准入闸：manifest 校验 + 内容扫描 + 运行时/文件约束 + SOURCE 检查。

纯本地、只读、无网络（报告 §4.6 / §12.1）。任何一项失败即整包拒收，
由注册表降级为「跳过并记日志」，不拖垮启动。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from app.services.skills.guard import check_package_files, check_runtime, scan_content
from app.services.skills.loader import SkillLoadError, load_body
from app.services.skills.manifest import SkillManifest, SkillManifestError, parse_manifest, validate_manifest


@dataclass(frozen=True)
class AdmissionResult:
    ok: bool
    manifest: SkillManifest | None = None
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


def admit(package_dir: Path, registered_tools: Iterable[str] | None = None) -> AdmissionResult:
    """对一个 Skill 包做准入检查（不抛异常，结果用 ``ok``/``errors`` 表达）。"""
    root = Path(package_dir)
    skill_md = root / 'SKILL.md'
    if not skill_md.is_file():
        return AdmissionResult(ok=False, errors=('缺少 SKILL.md',))
    try:
        manifest = parse_manifest(skill_md)
    except SkillManifestError as exc:
        return AdmissionResult(ok=False, errors=(str(exc),))

    errors: list[str] = []
    warnings: list[str] = []
    if manifest.name != root.name:
        errors.append(f'name 与目录名不一致: {manifest.name} != {root.name}')
    errors.extend(validate_manifest(manifest, registered_tools))
    errors.extend(check_runtime(manifest))
    errors.extend(check_package_files(root))

    source_md = root / 'SOURCE.md'
    if not source_md.is_file():
        errors.append('缺少 SOURCE.md（需登记 repo/commit/license/改写说明）')
    else:
        source_text = source_md.read_text(encoding='utf-8').lower()
        if 'license' not in source_text and '许可' not in source_text:
            warnings.append('SOURCE.md 未写明 license/许可')

    try:
        loaded = load_body(manifest, root)
    except SkillLoadError as exc:
        errors.append(str(exc))
    else:
        errors.extend(scan_content(loaded.body).errors)

    return AdmissionResult(ok=not errors, manifest=manifest, errors=tuple(errors), warnings=tuple(warnings))
