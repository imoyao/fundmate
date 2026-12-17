# -*- coding: utf-8 -*-
"""Skill 层（框架无关的旁路能力层）。

对外入口：manifest 解析/校验、准入闸、渐进披露加载、L0 目录与注册表。
本包不执行任何第三方脚本，也不直接访问数据库；数据仍由 ToolExecutor 提供。
"""

from app.services.skills.admission import AdmissionResult, admit
from app.services.skills.catalog import CatalogBudgetError, render_catalog, select_candidates
from app.services.skills.guard import GuardReport, check_package_files, check_runtime, scan_content
from app.services.skills.loader import LoadedSkill, SkillLoadError, estimate_tokens, load_body, load_reference
from app.services.skills.manifest import (
    SkillManifest,
    SkillManifestError,
    parse_manifest,
    read_frontmatter,
    validate_manifest,
)
from app.services.skills.registry import SkillRegistry

__all__ = [
    'AdmissionResult',
    'CatalogBudgetError',
    'GuardReport',
    'LoadedSkill',
    'SkillLoadError',
    'SkillManifest',
    'SkillManifestError',
    'SkillRegistry',
    'admit',
    'check_package_files',
    'check_runtime',
    'estimate_tokens',
    'load_body',
    'load_reference',
    'parse_manifest',
    'read_frontmatter',
    'render_catalog',
    'scan_content',
    'select_candidates',
    'validate_manifest',
]
