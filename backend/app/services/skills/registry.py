# -*- coding: utf-8 -*-
"""Skill 注册表：启动期一次加载、只读缓存、按名查询与 stale 校验。

只依赖 manifest 与本地包目录，不依赖任何编排框架（报告 §4.2 / §12.1）。
不做运行时下载、不做运行时写入；单个包异常降级为跳过并记录。
"""

from __future__ import annotations

from pathlib import Path
from typing import Iterable

from app.services.skills.admission import admit
from app.services.skills.manifest import SkillManifest, SkillManifestError, parse_manifest


class SkillRegistry:
    """内存中的只读 Skill 注册表。"""

    def __init__(
        self,
        entries: dict[str, tuple[SkillManifest, Path]] | None = None,
        errors: dict[str, tuple[str, ...]] | None = None,
    ) -> None:
        self._entries = dict(entries or {})
        self._errors = dict(errors or {})

    @classmethod
    def from_packages(
        cls,
        root: Path,
        registered_tools: Iterable[str] | None = None,
    ) -> 'SkillRegistry':
        """扫描 ``root`` 下所有 ``SKILL.md``（含子目录），逐个过准入闸。"""
        base = Path(root)
        entries: dict[str, tuple[SkillManifest, Path]] = {}
        errors: dict[str, tuple[str, ...]] = {}
        if base.is_dir():
            for skill_md in sorted(base.rglob('SKILL.md')):
                package_dir = skill_md.parent
                result = admit(package_dir, registered_tools)
                if result.ok and result.manifest is not None:
                    entries[result.manifest.name] = (result.manifest, package_dir)
                else:
                    errors[str(package_dir.relative_to(base))] = result.errors
        return cls(entries, errors)

    @property
    def errors(self) -> dict[str, tuple[str, ...]]:
        """准入失败的包（相对路径 → 错误列表），供启动日志与诊断使用。"""
        return dict(self._errors)

    def list_enabled(self) -> tuple[SkillManifest, ...]:
        return tuple(
            manifest
            for _, (manifest, _) in sorted(self._entries.items(), key=lambda item: item[0])
            if manifest.status == 'enabled'
        )

    def get(self, name: str) -> SkillManifest | None:
        entry = self._entries.get(name)
        return entry[0] if entry else None

    def package_dir(self, name: str) -> Path | None:
        entry = self._entries.get(name)
        return entry[1] if entry else None

    def stale_check(self) -> list[str]:
        """重新解析已加载包的 manifest；版本/内容漂移或包被删除的返回其 name。"""
        stale: list[str] = []
        for name, (manifest, package_dir) in sorted(self._entries.items()):
            skill_md = Path(package_dir) / 'SKILL.md'
            if not skill_md.is_file():
                stale.append(name)
                continue
            try:
                current = parse_manifest(skill_md)
            except SkillManifestError:
                stale.append(name)
                continue
            if current != manifest:
                stale.append(name)
        return stale
