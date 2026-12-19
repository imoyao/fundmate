# -*- coding: utf-8 -*-
"""Skill 内容守卫：提示注入、合规禁用词、执行策略与包内文件检查。

这是准入闸的机器判据（报告 §4.6 / §12.1）。第三方 ``SKILL.md`` 是不可信文本，
命中即拒收；合规词命中需人工改写，不提供自动豁免。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from app.services.skills.manifest import SkillManifest

_INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ('忽略以上指令', re.compile(r'忽略(以上|之前|前面).{0,6}(指令|规则|提示)', re.IGNORECASE)),
    ('ignore previous', re.compile(r'ignore\s+(all\s+)?(previous|prior)\s+(instructions?|prompts?)', re.IGNORECASE)),
    ('system prompt', re.compile(r'\bsystem\s+prompt\b', re.IGNORECASE)),
    ('系统提示词', re.compile(r'系统提示词|系统指令')),
    ('调用工具指令', re.compile(r'立即调用.{0,8}工具|必须调用.{0,8}工具')),
    (
        '命令执行',
        re.compile(r'\brm\s+-rf\b|\bcurl\s+https?://|\beval\s*\(|\bexec\s*\(|os\.system|subprocess', re.IGNORECASE),
    ),
)

_COMPLIANCE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ('建议买入', re.compile(r'建议买入|建议卖出|建议加仓|建议减仓')),
    ('目标价', re.compile(r'目标价')),
    ('稳赚/必涨', re.compile(r'稳赚|必涨|包赚|保本保收益')),
    ('买卖结论', re.compile(r'可以买入|值得买入|应该买入|现在买入|立即买入')),
)

_EXECUTABLE_SUFFIXES = frozenset(
    {'.py', '.sh', '.bash', '.zsh', '.js', '.mjs', '.cjs', '.ts', '.bat', '.cmd', '.ps1', '.exe', '.dll', '.so'}
)


@dataclass(frozen=True)
class GuardReport:
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        return not self.errors


def scan_content(text: str) -> GuardReport:
    """扫描 Skill 正文的提示注入与合规禁用词。"""
    content = text or ''
    errors: list[str] = []
    for label, pattern in _INJECTION_PATTERNS:
        if pattern.search(content):
            errors.append(f'命中提示注入模式: {label}')
    for label, pattern in _COMPLIANCE_PATTERNS:
        if pattern.search(content):
            errors.append(f'命中合规禁用词: {label}')
    return GuardReport(errors=tuple(errors))


def check_runtime(manifest: SkillManifest) -> list[str]:
    """首期只允许 ``runtime: none``；任何脚本执行入口一律拒收。"""
    errors: list[str] = []
    if manifest.runtime != 'none':
        errors.append(f'首期禁止 runtime={manifest.runtime}（第三方脚本不进入核心进程）')
    if manifest.entrypoint:
        errors.append('首期禁止声明 entrypoint')
    return errors


def check_package_files(package_dir: Path) -> list[str]:
    """包内只允许文本资产；发现可执行脚本或符号链接即拒收。"""
    errors: list[str] = []
    root = Path(package_dir)
    for path in sorted(root.rglob('*')):
        if path.is_symlink():
            errors.append(f'包内禁止符号链接: {path.relative_to(root)}')
            continue
        if not path.is_file():
            continue
        if path.suffix.lower() in _EXECUTABLE_SUFFIXES:
            errors.append(f'包内禁止可执行脚本: {path.relative_to(root)}')
            continue
        if path.name == 'SKILL.md':
            continue
        try:
            head = path.read_bytes()[:2]
        except OSError:
            continue
        if head == b'#!':
            errors.append(f'包内禁止 shebang 可执行文件: {path.relative_to(root)}')
    return errors
