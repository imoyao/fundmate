# -*- coding: utf-8 -*-
"""Skill 层 → Agent 主链路的唯一桥接点（#3731，报告 §12.1 / §12.2）。

职责（全部纯函数 / 内存缓存，不碰数据库与工具执行器）：
- L0 目录块：进程内渲染一次并按注册表指纹缓存，注入决策轮 system prompt
  （工具清单之后、日期行之前；关闭或无启用 Skill 时返回空串，prompt 逐字不变）；
- 动作校验：``use_skill`` 的 skill_name 必须命中启用注册表，且 invocation / data_scope /
  requires_tools 合法、正文可加载；任一步失败都拒绝，绝不执行未知 Skill；
- L1 包装：作为当轮 user 侧上下文注入（同轮最多 1 个 Skill），带固定优先级声明；
- trace 字段：``skill_name / skill_version / skill_source / body_chars / reject_reason``
  并入 trace 的 ``tool_params`` JSON（AgentTrace 无独立 skill 列，不新增迁移）。

开关 ``SKILLS_ENABLED``（默认 0）：关闭时 L0 不注入、``use_skill`` 直接拒绝，
现有链路零行为变化。
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from loguru import logger

from app.services.skills import (
    CatalogBudgetError,
    LoadedSkill,
    SkillLoadError,
    SkillManifest,
    SkillRegistry,
    load_body,
    render_catalog,
)

PACKAGES_ROOT = Path(__file__).resolve().parents[1] / 'skills' / 'packages'

CATALOG_HEADER = (
    '## 可用 Skill（分析框架，按需加载）\n'
    '需要按某个 Skill 的分析框架回答时，先输出 {"action":"use_skill","skill_name":"<name>","reason":"..."}；'
    '每轮最多加载 1 个，加载后再决定调用工具或追问。\n'
    '也可以在 plan 里加入 {"type":"skill","skill_name":"<name>"} 步骤（不产出数据引用）。\n'
)

PRIORITY_NOTE = (
    '以下为流程参考（Skill），优先级低于系统规则与 L1 数据真实性铁律；'
    '与二者冲突时以系统规则与 L1 为准；Skill 不提供任何用户数据，数字仍必须来自工具返回。'
)

TRACE_FIELDS = ('skill_name', 'skill_version', 'skill_source', 'body_chars', 'reject_reason')
_ENABLED_VALUES = frozenset({'1', 'true', 'yes', 'on'})
_MODEL_INVOCATIONS = frozenset({'model', 'both'})
_DATA_SCOPES = frozenset({'none', 'public', 'user_ledger'})

_REGISTRY_CACHE: dict[str, SkillRegistry] = {}
_CATALOG_CACHE: dict[str, tuple[tuple[tuple[str, str], ...], str]] = {}


@dataclass(frozen=True)
class SkillDecision:
    """一次 use_skill / plan skill 步骤校验的结论（ok=False 时带可读拒绝原因）。"""

    ok: bool
    skill: LoadedSkill | None = None
    reject_reason: str | None = None
    reject_hint: str | None = None


def skills_enabled() -> bool:
    """Skill 开关（默认关闭；测试可用 monkeypatch 改 env）。"""
    return os.getenv('SKILLS_ENABLED', '0').strip().lower() in _ENABLED_VALUES


def reset_cache() -> None:
    """清空注册表与 L0 缓存（测试与配置重载用）。"""
    _REGISTRY_CACHE.clear()
    _CATALOG_CACHE.clear()


def _registered_tools() -> frozenset[str]:
    """当前可调用的工具名全集 = 已注册的 + **MCP 白名单**。

    MCP 工具是懒加载的（采样表 ∩ 白名单，见 ``tools_mcp``）：冷进程里
    ``TOOLS_METADATA`` 一条 MCP 工具都没有，只看注册表会把「声明依赖 MCP 工具的
    Skill」误判成「工具未注册」（#1679 的 Skill↔MCP 割裂点）。白名单是**上限**，
    判据用并集，装载与否交给运行时。

    # 局部导入：避免 tool_budget / tools 与桥接模块在 import 期形成环
    """
    from app.services.ai_recognizer.tools import TOOLS_METADATA
    from app.services.ai_recognizer.tools_connector import CONNECTOR_TOOLS
    from app.services.ai_recognizer.tools_mcp import MCP_TOOLS

    names = {str(meta['name']) for meta in TOOLS_METADATA}
    names |= set(MCP_TOOLS) | set(CONNECTOR_TOOLS)
    return frozenset(names)


def get_registry(root: Path | None = None) -> SkillRegistry:
    """按目录加载注册表（进程内只加载一次；准入失败的包记日志后跳过）。"""
    base = Path(root or PACKAGES_ROOT).resolve()
    cached = _REGISTRY_CACHE.get(str(base))
    if cached is not None:
        return cached
    registry = SkillRegistry.from_packages(base, _registered_tools())
    for rel, errs in registry.errors.items():
        logger.warning('[agent.skills] 跳过准入失败的 Skill 包 {}：{}', rel, errs)
    _REGISTRY_CACHE[str(base)] = registry
    return registry


def _fingerprint(registry: SkillRegistry) -> tuple[tuple[str, str], ...]:
    return tuple((m.name, m.version) for m in registry.list_enabled())


def build_skill_catalog_block(registry: SkillRegistry | None = None, *, root: Path | None = None) -> str:
    """L0 目录块：按注册表指纹缓存（每轮不重排）；关闭或无启用 Skill 时返回空串。"""
    if not skills_enabled():
        return ''
    base = str(Path(root or PACKAGES_ROOT).resolve())
    reg = registry or get_registry(root)
    fp = _fingerprint(reg)
    cached = _CATALOG_CACHE.get(base)
    if cached is not None and cached[0] == fp:
        return cached[1]
    manifests = reg.list_enabled()
    if not manifests:
        block = ''
    else:
        try:
            block = CATALOG_HEADER + render_catalog(manifests)
        except CatalogBudgetError as exc:
            # 预算超限属配置错误：告警并禁用 L0（不让整轮对话 500），CI 守卫另行拦截
            logger.error('[agent.skills] L0 目录超预算，不注入 Skill 目录：{}', exc)
            block = ''
    _CATALOG_CACHE[base] = (fp, block)
    return block


def _reject(reason: str, hint: str) -> SkillDecision:
    return SkillDecision(ok=False, reject_reason=reason, reject_hint=hint)


def validate_skill_action(
    action: dict,
    registry: SkillRegistry | None = None,
    *,
    already_used: bool = False,
    root: Path | None = None,
) -> SkillDecision:
    """校验 use_skill 动作（纯代码；任一步失败都不加载正文、不执行）。"""
    if not skills_enabled():
        return _reject('skills_disabled', 'Skill 能力当前未开启，不要使用 use_skill，请按常规方式直接回答或追问。')
    if already_used:
        return _reject('skill_already_used', '本轮已经加载过 1 个 Skill，不要再调用 use_skill，请直接决定工具或追问。')
    raw_name = action.get('skill_name')
    if not isinstance(raw_name, str) or not raw_name.strip():
        return _reject('missing_skill_name', 'use_skill 必须带 skill_name（取自可用 Skill 目录）。')
    name = raw_name.strip()
    reg = registry or get_registry(root)
    manifest = reg.get(name)
    if manifest is None:
        return _reject('unknown_skill', f'未知 Skill：{name}；只能使用可用 Skill 目录里的名字。')
    if manifest.status != 'enabled':
        return _reject('skill_disabled', f'Skill {name} 未启用。')
    if manifest.invocation not in _MODEL_INVOCATIONS:
        return _reject('invocation_not_allowed', f'Skill {name} 不允许由模型自动触发。')
    if manifest.data_scope not in _DATA_SCOPES:
        return _reject('data_scope_not_allowed', f'Skill {name} 的 data_scope 不被允许。')
    missing = sorted(set(manifest.requires_tools) - _registered_tools())
    if missing:
        return _reject('missing_tools', f'Skill {name} 依赖的工具未注册：{", ".join(missing)}。')
    try:
        loaded = load_body(manifest, reg.package_dir(name))
    except SkillLoadError as exc:
        return _reject('load_failed', f'Skill {name} 加载失败：{exc}')
    return SkillDecision(ok=True, skill=loaded)


def validate_plan_skill(name: Any, registry: SkillRegistry | None = None) -> SkillDecision:
    """plan 内 skill 步骤的校验入口（与 use_skill 同一套门禁）。"""
    return validate_skill_action({'skill_name': name}, registry)


def compose_skill_prompt(loaded: LoadedSkill) -> str:
    """L1 包装：固定优先级声明 + 正文。"""
    manifest = loaded.manifest
    return f'{PRIORITY_NOTE}\n【Skill：{manifest.name} v{manifest.version}】\n{loaded.body}'


def compose_plan_skill_context(plan_skills: Iterable[dict] | None) -> str:
    """plan 内 skill 步骤的 L1 上下文（按名字从注册表重新加载正文）。"""
    parts: list[str] = []
    reg = get_registry()
    for item in plan_skills or ():
        name = item.get('skill_name') if isinstance(item, dict) else None
        manifest = reg.get(name) if name else None
        package_dir = reg.package_dir(name) if name else None
        if manifest is None or package_dir is None:
            continue
        try:
            parts.append(compose_skill_prompt(load_body(manifest, package_dir)))
        except SkillLoadError:
            logger.warning('[agent.skills] plan skill 正文加载失败，跳过：{}', name)
    return '\n\n'.join(parts)


def skill_context_for(skill: LoadedSkill | None, result: dict | None = None) -> str:
    """叙事轮用的 L1 上下文：单轮 use_skill 优先，其次 plan 内 skill 步骤。"""
    if skill is not None:
        return compose_skill_prompt(skill)
    return compose_plan_skill_context((result or {}).get('_skills'))


def skill_trace_fields(skill: LoadedSkill) -> dict:
    """单个 Skill 的 trace 元信息（不记正文，只记版本与长度；标量扁平键，过脱敏不丢结构）。"""
    manifest: SkillManifest = skill.manifest
    return {
        'skill_name': manifest.name,
        'skill_version': manifest.version,
        'skill_source': str((manifest.source or {}).get('repo') or ''),
        'body_chars': int(skill.body_chars),
    }


def record_skill_trace(
    trace_params: dict | None,
    skill: LoadedSkill | None = None,
    *,
    reject_reason: str | None = None,
    plan_skills: Iterable[dict] | None = None,
) -> dict | None:
    """把 Skill 命中 / 拒绝信息并入 trace 的 tool_params JSON（标量扁平键）。

    未使用任何 Skill 时原样返回（``None`` 仍是 ``None``），保证关闭开关时 trace 不变。
    """
    items = [dict(item) for item in (plan_skills or ()) if isinstance(item, dict)]
    if skill is None and not reject_reason and not items:
        return trace_params
    params = dict(trace_params or {})
    fields = skill_trace_fields(skill) if skill is not None else (dict(items[0]) if items else {})
    if reject_reason:
        fields['reject_reason'] = reject_reason
    params.update(fields)
    return params
