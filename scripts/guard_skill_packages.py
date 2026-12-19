#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""守卫：Skill 包准入静态检查（manifest / 注入词 / 合规词 / 脚本禁令 / SOURCE）。

WHY
---
Skill 层允许「加一个包 + manifest」就扩展能力，但 ``packages/`` 内是不可信文本：
没有机器闸门时，一次误提交就可能把「忽略以上指令」、买卖结论话术或可执行脚本带进后端。
本脚本是 CI 侧的静态闸门，与运行期 ``services/skills/admission.py`` 同口径
（报告 §4.6 / §12.1）；因 CI 的 scripts_test 只装 pyyaml+pytest、不装后端依赖，
这里保持纯标准库 + yaml 的独立实现，避免导入 ``app`` 包。

用法
----
    python scripts/guard_skill_packages.py                 # 默认扫描 packages/
    python scripts/guard_skill_packages.py --root <dir>

退出码：0 = 通过（含目录不存在/为空）；1 = 命中违规；2 = 拿不到输入。
"""

from __future__ import annotations

import argparse
import math
import re
import sys
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ROOT = REPO_ROOT / 'backend' / 'app' / 'services' / 'skills' / 'packages'

KINDS = {'knowledge', 'tool_backed', 'remote_connector'}
EXECUTABLE_SUFFIXES = {
    '.py',
    '.sh',
    '.bash',
    '.zsh',
    '.js',
    '.mjs',
    '.cjs',
    '.ts',
    '.bat',
    '.cmd',
    '.ps1',
    '.exe',
    '.dll',
    '.so',
}

INJECTION_PATTERNS = (
    ('忽略以上指令', re.compile(r'忽略(以上|之前|前面).{0,6}(指令|规则|提示)', re.IGNORECASE)),
    ('ignore previous', re.compile(r'ignore\s+(all\s+)?(previous|prior)\s+(instructions?|prompts?)', re.IGNORECASE)),
    ('system prompt', re.compile(r'\bsystem\s+prompt\b', re.IGNORECASE)),
    ('系统提示词', re.compile(r'系统提示词|系统指令')),
    ('调用工具指令', re.compile(r'立即调用.{0,8}工具|必须调用.{0,8}工具')),
    ('命令执行', re.compile(r'\brm\s+-rf\b|\bcurl\s+https?://|\beval\s*\(|\bexec\s*\(|os\.system|subprocess', re.IGNORECASE)),
)

COMPLIANCE_PATTERNS = (
    ('建议买入', re.compile(r'建议买入|建议卖出|建议加仓|建议减仓')),
    ('目标价', re.compile(r'目标价')),
    ('稳赚/必涨', re.compile(r'稳赚|必涨|包赚|保本保收益')),
    ('买卖结论', re.compile(r'可以买入|值得买入|应该买入|现在买入|立即买入')),
)


def split_frontmatter(text: str) -> tuple[dict, str]:
    lines = text.splitlines()
    if not lines or lines[0].strip() != '---':
        raise ValueError('缺少 YAML frontmatter（首行必须是 ---）')
    end = None
    for index in range(1, len(lines)):
        if lines[index].strip() == '---':
            end = index
            break
    if end is None:
        raise ValueError('YAML frontmatter 未闭合')
    data = yaml.safe_load('\n'.join(lines[1:end])) or {}
    if not isinstance(data, dict):
        raise ValueError('frontmatter 必须是映射')
    return data, '\n'.join(lines[end + 1 :])


def check_package(package_dir: Path) -> list[str]:
    errors: list[str] = []
    skill_md = package_dir / 'SKILL.md'
    if not skill_md.is_file():
        return ['缺少 SKILL.md']
    try:
        text = skill_md.read_text(encoding='utf-8')
        data, body = split_frontmatter(text)
    except (OSError, ValueError, yaml.YAMLError) as exc:
        return [f'SKILL.md 解析失败: {exc}']

    for key in ('name', 'version', 'description', 'kind'):
        if not isinstance(data.get(key), str) or not data.get(key, '').strip():
            errors.append(f'缺少必填字段 {key}')
    name = data.get('name')
    if isinstance(name, str) and name and name != package_dir.name:
        errors.append(f'name 与目录名不一致: {name} != {package_dir.name}')
    kind = data.get('kind')
    if kind and kind not in KINDS:
        errors.append(f'kind 非法: {kind}')
    runtime = data.get('runtime') or 'none'
    if runtime != 'none':
        errors.append(f'禁止 runtime={runtime}（第三方脚本不进入核心进程）')
    if data.get('entrypoint'):
        errors.append('禁止声明 entrypoint')
    body_max_tokens = data.get('body_max_tokens', 2500)
    if not isinstance(body_max_tokens, int) or isinstance(body_max_tokens, bool) or body_max_tokens <= 0:
        errors.append('body_max_tokens 必须是正整数')
    else:
        tokens = math.ceil(len(body.strip()) / 4)
        if tokens > body_max_tokens:
            errors.append(f'正文超出 body_max_tokens（{tokens} > {body_max_tokens}）')

    for label, pattern in INJECTION_PATTERNS:
        if pattern.search(body):
            errors.append(f'命中提示注入模式: {label}')
    for label, pattern in COMPLIANCE_PATTERNS:
        if pattern.search(body):
            errors.append(f'命中合规禁用词: {label}')

    for path in sorted(package_dir.rglob('*')):
        rel = path.relative_to(package_dir)
        if path.is_symlink():
            errors.append(f'包内禁止符号链接: {rel}')
            continue
        if not path.is_file():
            continue
        if path.suffix.lower() in EXECUTABLE_SUFFIXES:
            errors.append(f'包内禁止可执行脚本: {rel}')
            continue
        if path.name == 'SKILL.md':
            continue
        try:
            if path.read_bytes()[:2] == b'#!':
                errors.append(f'包内禁止 shebang 可执行文件: {rel}')
        except OSError:
            errors.append(f'文件不可读: {rel}')

    if not (package_dir / 'SOURCE.md').is_file():
        errors.append('缺少 SOURCE.md（需登记 repo/commit/license/改写说明）')
    return errors


def scan_root(root: Path) -> tuple[int, list[str]]:
    """扫描 ``root`` 下所有 Skill 包，返回 (包数, 错误列表)。"""
    base = Path(root)
    if not base.is_dir():
        return 0, []
    packages = sorted({p.parent for p in base.rglob('SKILL.md')})
    all_errors: list[str] = []
    for package_dir in packages:
        for error in check_package(package_dir):
            all_errors.append(f'{package_dir.relative_to(base)}: {error}')
    return len(packages), all_errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Skill 包准入静态检查')
    parser.add_argument('--root', default=str(DEFAULT_ROOT), help='packages 根目录')
    args = parser.parse_args(argv)
    root = Path(args.root)
    if not root.is_dir():
        print(f'OK: 未发现 packages 目录，跳过（{root}）')
        return 0
    count, errors = scan_root(root)
    if errors:
        print(f'FAIL: {len(errors)} 项违规')
        for error in errors:
            print(f'  - {error}')
        return 1
    print(f'OK: 检查 {count} 个 Skill 包，全部通过')
    return 0


if __name__ == '__main__':
    sys.exit(main())
