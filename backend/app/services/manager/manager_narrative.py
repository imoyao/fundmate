# -*- coding: utf-8 -*-
"""经理研究报告 LM 判断层输出契约与机器质检（#4066 后续 / v2 #4166）。

契约见 ``docs/spec/manager-report-lm-contract.md``（v2）。本模块是**纯函数**：
不发起模型调用、不碰数据库、不读写缓存；只负责四件事：

1. 契约 v2 七段结论骨架的 pydantic 结构（``extra='forbid'``，多字段/缺字段直接判不过）；
2. 质检三道（契约 §4）：QC1 数字命中 fact bundle、``fact_refs`` 可解析；QC2 分项判断 /
   失效条件 / 代表作不自相矛盾；QC3 必带可证伪条件、证据锚点非空、不得有禁用/回避措辞；
3. ``parse_narrative``：从模型原文提取 JSON → 校验，不过就抛 ``NarrativeQCError``；
4. ``strip_for_audience``：公开态剔除 ``representative_products`` 并去掉原文标注符号。

⚠️ ``prompt_version`` 不并入事实层 ``manager-deep-analysis`` 的 fingerprint（见契约 §2）：
判断层缓存键是 ``(mgr_code, legs, fact_fingerprint, prompt_version)``，由调用方组合。
"""

from __future__ import annotations

import copy
import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Tuple

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.services.manager.manager_narrative_blocks import normalize_payload_blocks
from app.services.manager.manager_narrative_decision import check_decision_closure
from app.services.manager.manager_verbatim import prepare_text_for_qc, strip_markers

CONTRACT_VERSION = 'v2'
PROMPT_VERSION = 'lm-v7'

AUDIENCE_PUBLIC = 'public'
AUDIENCE_PRIVATE = 'private'
AUDIENCES = (AUDIENCE_PUBLIC, AUDIENCE_PRIVATE)

#: 报告页六节（与 ``frontend/src/views/manager/report.vue`` 的 toc 一一对应）
SECTION_IDS = ('verdict', 'return', 'drawdown', 'timing', 'source', 'review')
#: 报告页现有图表标识（见 ``ReportChart.vue`` 在各节的调用）
CHART_IDS = ('nav', 'drawdown', 'rolling_excess', 'annual', 'quadrants')
#: 契约 v2 §3.1：分项判断 1~3 项（上限 3）
MAX_DIRECTIONS = 3
MAX_DIMENSIONS = MAX_DIRECTIONS
#: 关键数字一览条数上限
MAX_KEY_NUMBERS = 8
#: 分项判断的相对角色刻度枚举（表达配置角色而非仓位比例）
SCALE_LEVELS = ('core', 'satellite', 'watch')
SCALE_LABELS = {'core': '核心仓', 'satellite': '卫星仓', 'watch': '观察仓'}

#: 设计稿 §2.1 禁用措辞（买多少 / 怎么买 / 操作指令式买哪个）——按文本子串匹配
BANNED_PATTERNS: Tuple[str, ...] = (
    r'买多少',
    r'仓位(?:上限|不超过|控制在)',
    r'仓位?\s*控制在?\s*\d+',
    r'分\s*\d+\s*[笔批]',
    r'分批(?:买入|建仓|进场|加仓)',
    r'(?:现在|立刻|马上|可以|建议|择机|逢低|直接|应当|应该)买',
    r'买哪[个只]?',
    r'买\s*\d{6}',
    r'抄底|梭哈|满仓',
    r'止损|止盈',
    r'加仓|减仓|建仓',
)
_BANNED_RE = re.compile('|'.join(f'(?:{p})' for p in BANNED_PATTERNS))

#: 「加仓/减仓/建仓」裸动作词命中时，若属于客观描述/引用事实包字段则豁免（非操作指令）。
#: 例如事实包 action_tag 取值「知行合一加仓 / 重点建仓」，或描述字段的「增减仓标签」。
_OBJECTIVE_ACTION_WORDS = frozenset({'加仓', '减仓', '建仓'})
_OBJECTIVE_ACTION_NOUN_SUFFIX = ('标签', '字段', '取值', '口径', '记录', '信号', '分类', '标记', '名称', '行为')

#: 契约 v2 §4 QC3：回避式表述黑名单（只禁把判断推回给用户，不禁「适合谁/不适合谁」的适配性结论）
EVASIVE_PATTERNS: Tuple[str, ...] = (r'按需求选产品',)
_EVASIVE_RE = re.compile('|'.join(f'(?:{p})' for p in EVASIVE_PATTERNS))
_NUM_RE = re.compile(r'(?<![A-Za-z0-9_.])[+-]?\d+(?:\.\d+)?%?')

_MISSING = object()


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra='forbid')


class _Block(_StrictModel):
    """带 ``fact_refs`` 的文本块：每个判断必须能回溯到事实层。"""

    text: str = Field(min_length=1)
    fact_refs: List[str] = Field(min_length=1)


class SectionBlock(_Block):
    id: str = Field(min_length=1)


class VerdictBlock(_StrictModel):
    """总判断：**经理能力层**与**当下买点层**分字段陈述，最后一句总判断。"""

    manager_ability: _Block
    entry_timing: _Block
    overall: _Block


class ApproachBlock(_StrictModel):
    """怎么做：首选方向（不写 fund_code）与节奏。"""

    primary_direction: _Block
    rhythm: _Block


class ExpectationBlock(_StrictModel):
    """期待：收益区间与风险区间（数字只能来自事实层）。"""

    return_range: _Block
    risk_range: _Block


class DimensionJudgement(_StrictModel):
    """分项判断四要素：为什么配 / 为什么不多配 / 何时调整 + 相对角色刻度。"""

    key: str = Field(min_length=1, pattern=r'^[a-z][a-z0-9_]*$')
    label: str = Field(min_length=1)
    scale: str = Field(pattern=r'^(core|satellite|watch)$')
    why_include: _Block
    why_limit: _Block
    when_adjust: _Block


class FalsifiableCondition(_StrictModel):
    """何时改判：什么触发（触发信号）→ 哪个判断作废 / 怎么办。"""

    key: str = Field(min_length=1, pattern=r'^[a-z][a-z0-9_]*$')
    condition: str = Field(min_length=1)
    invalidates: str = Field(min_length=1)
    fact_refs: List[str] = Field(min_length=1)


class KeyNumber(_StrictModel):
    """关键数字一览条目：value 为展示串，其中数字同样过 QC1 锚定。"""

    label: str = Field(min_length=1)
    value: str = Field(min_length=1)
    fact_refs: List[str] = Field(min_length=1)


class ProductPick(_StrictModel):
    fund_code: str = Field(pattern=r'^\d{6}$')
    reason: str = Field(min_length=1)
    fact_refs: List[str] = Field(min_length=1)


class DirectionPicks(_StrictModel):
    direction: str = Field(min_length=1)
    primary: ProductPick
    backup: Optional[ProductPick] = None


class ExcludedProduct(_StrictModel):
    fund_code: str = Field(pattern=r'^\d{6}$')
    reason: str = Field(min_length=1)
    fact_refs: List[str] = Field(min_length=1)


class RepresentativeProducts(_StrictModel):
    """倾向性代表作：**仅私人决策卡可渲染**（公开态由 strip_for_audience 置空）。"""

    by_direction: List[DirectionPicks] = Field(default_factory=list, max_length=MAX_DIRECTIONS)
    excluded: List[ExcludedProduct] = Field(default_factory=list)


class ChartBinding(_StrictModel):
    section: str = Field(min_length=1)
    chart: str = Field(min_length=1)
    note: str = ''


class NarrativePayload(_StrictModel):
    """LM 判断层输出的完整 JSON 契约（contract_version = v2，七段结论骨架）。"""

    contract_version: str = Field(min_length=1)
    prompt_version: str = Field(min_length=1)
    mgr_code: str = Field(min_length=1)
    legs: str = Field(min_length=1)
    fact_fingerprint: str = Field(min_length=1)
    thesis: _Block
    verdict: VerdictBlock
    approach: ApproachBlock
    expectation: ExpectationBlock
    dimension_judgements: List[DimensionJudgement] = Field(min_length=1, max_length=MAX_DIMENSIONS)
    falsifiable_conditions: List[FalsifiableCondition] = Field(min_length=1)
    key_numbers: List[KeyNumber] = Field(min_length=1, max_length=MAX_KEY_NUMBERS)
    representative_products: Optional[RepresentativeProducts] = None
    sections: List[SectionBlock] = Field(default_factory=list)
    chart_bindings: List[ChartBinding] = Field(default_factory=list)
    caveats: List[str] = Field(default_factory=list)


@dataclass
class QCReport:
    """质检报告：``ok`` 为真才允许交给渲染层。"""

    violations: List[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.violations


class NarrativeQCError(ValueError):
    """解析或质检不过：调用方应降级回事实层，不展示半成品。"""

    def __init__(self, violations: List[str]):
        super().__init__('; '.join(violations) or 'LM 判断层输出质检未通过')
        self.violations = list(violations)


def narrative_cache_key(
    mgr_code: str,
    legs: str,
    fact_fingerprint: str,
    prompt_version: str = PROMPT_VERSION,
) -> Tuple[str, str, str, str]:
    """判断层缓存键（契约 §2）：与事实层 fingerprint 分开，不污染事实缓存。"""
    return (mgr_code, legs, fact_fingerprint, prompt_version)


# ── fact bundle 解析辅助 ──────────────────────────────────────────────


def resolve_fact_ref(bundle: Any, ref: str) -> Any:
    """点分路径解析（数组用整数下标，如 ``conclusion.rules.0.observed``）。

    不存在返回内部哨兵 ``_MISSING``（调用方用 ``fact_ref_exists`` 判断）。
    """
    node = bundle
    parts = (ref or '').split('.')
    if not ref or any(part == '' for part in parts):
        return _MISSING
    for part in parts:
        if isinstance(node, dict):
            if part not in node:
                return _MISSING
            node = node[part]
        elif isinstance(node, list):
            if not part.isdigit():
                return _MISSING
            idx = int(part)
            if idx < 0 or idx >= len(node):
                return _MISSING
            node = node[idx]
        else:
            return _MISSING
    return node


def fact_ref_exists(bundle: Any, ref: str) -> bool:
    return resolve_fact_ref(bundle, ref) is not _MISSING


def _iter_leaf_paths(node: Any, prefix: str = '') -> List[str]:
    """枚举 fact bundle 所有叶子路径（点分，数组用整数下标）；与 ``fact_ref_exists`` 同口径。"""
    paths: List[str] = []
    if isinstance(node, dict):
        for key, value in node.items():
            child = f'{prefix}.{key}' if prefix else str(key)
            paths.extend(_iter_leaf_paths(value, child))
    elif isinstance(node, (list, tuple)):
        for idx, value in enumerate(node):
            paths.extend(_iter_leaf_paths(value, f'{prefix}.{idx}'))
    elif prefix:
        paths.append(prefix)
    return paths


def _one_level_deeper_candidates(bundle: Any, ref: str) -> List[str]:
    """补一层中间层级：如 ``evidence_anchors.summary`` → ``evidence_anchors.source.summary``。"""
    parts = ref.split('.')
    if len(parts) < 2:
        return []
    prefix, leaf = '.'.join(parts[:-1]), parts[-1]
    parent = resolve_fact_ref(bundle, prefix)
    if parent is _MISSING or not isinstance(parent, dict) or leaf in parent:
        return []
    return [f'{prefix}.{key}.{leaf}' for key, value in parent.items() if isinstance(value, dict) and leaf in value]


def _suffix_candidates(ref: str, leaf_paths: List[str]) -> List[str]:
    """顶层名写错：如 ``scale_trend.rolling_alpha.earliest`` → ``scale_capacity.rolling_alpha.earliest``。

    只匹配「去掉第一段后的完整后缀」，避免末尾 2 段这种短后缀把不相关块跨块纠偏。
    """
    parts = ref.split('.')
    if len(parts) < 3:
        return []
    tail = '.'.join(parts[1:])
    return [p for p in leaf_paths if p == tail or p.endswith('.' + tail)]


def correct_fact_ref(bundle: Any, ref: str) -> Optional[str]:
    """对不存在的 ``fact_ref`` 做保守纠偏：仅当存在唯一明显笔误候选时返回纠偏路径，否则 ``None``。

    只纠「顶层名/层级写错」这类后缀强匹配；多候选、空路径、数组下标越界一律不纠偏，
    由 ``validate_narrative`` 按原样拒绝（不放宽 QC）。纠偏结果仍走完整质检。
    """
    if fact_ref_exists(bundle, ref):
        return None
    if not ref or any(part == '' for part in ref.split('.')):
        return None
    leaf_paths = _iter_leaf_paths(bundle)
    candidates = _one_level_deeper_candidates(bundle, ref) or _suffix_candidates(ref, leaf_paths)
    unique = sorted({c for c in candidates if c in leaf_paths})
    return unique[0] if len(unique) == 1 else None


def _correct_payload_fact_refs(data: Any, bundle: Any, corrections: Optional[List[str]] = None) -> List[str]:
    """在解析后、质检前原地纠偏 payload 中所有 ``fact_refs``；返回纠偏记录。"""
    if corrections is None:
        corrections = []
    if isinstance(data, dict):
        for key, value in data.items():
            if key == 'fact_refs' and isinstance(value, list):
                for idx, ref in enumerate(value):
                    if isinstance(ref, str):
                        fixed = correct_fact_ref(bundle, ref)
                        if fixed is not None:
                            corrections.append(f'{ref} -> {fixed}')
                            value[idx] = fixed
            else:
                _correct_payload_fact_refs(value, bundle, corrections)
    elif isinstance(data, list):
        for item in data:
            _correct_payload_fact_refs(item, bundle, corrections)
    return corrections


def _iter_leaves(node: Any):
    if isinstance(node, dict):
        for value in node.values():
            yield from _iter_leaves(value)
    elif isinstance(node, (list, tuple)):
        for value in node:
            yield from _iter_leaves(value)
    else:
        yield node


def _collect_bundle_numbers(bundle: Any) -> List[float]:
    """收集 fact bundle 里所有可作「数字命中」依据的数值（含字符串/日期里的数字）。"""
    numbers: List[float] = []
    for leaf in _iter_leaves(bundle):
        if leaf is None or isinstance(leaf, bool):
            continue
        if isinstance(leaf, (int, float)):
            numbers.append(float(leaf))
        elif isinstance(leaf, (date, datetime)):
            text = leaf.isoformat()
        elif isinstance(leaf, str):
            text = leaf
        else:
            continue
        if isinstance(leaf, (date, datetime)) or isinstance(leaf, str):
            for match in _NUM_RE.finditer(text):
                try:
                    numbers.append(float(match.group(0).rstrip('%')))
                except ValueError:
                    continue
    return numbers


def _token_matches_bundle(token: str, bundle_numbers: List[float]) -> bool:
    """数字 token 是否命中 fact bundle（按 token 的小数位做四舍五入容差；百分数兼容小数存储）。"""
    raw = token.strip()
    is_pct = raw.endswith('%')
    numeric_text = raw.rstrip('%')
    try:
        value = float(numeric_text)
    except ValueError:
        return False
    digits = len(numeric_text.split('.')[1]) if '.' in numeric_text else 0
    tolerance = 0.5 * (10 ** (-digits)) + 1e-9
    candidates = [(value, tolerance)]
    if is_pct:
        # 事实层百分比以数字存放（12.34 = 12.34%）；兼容少量字段存小数（0.1234 = 12.34%）
        candidates.append((value / 100.0, tolerance / 100.0))
    for candidate, tol in candidates:
        for num in bundle_numbers:
            if abs(num - candidate) <= tol:
                return True
    return False


def _judgement_blocks(model: NarrativePayload) -> List[Tuple[str, _Block]]:
    """七段骨架里所有「判断块」的路径与 block（QC3 证据锚点 / 文本扫描共用）。"""
    blocks: List[Tuple[str, _Block]] = [
        ('thesis', model.thesis),
        ('verdict.manager_ability', model.verdict.manager_ability),
        ('verdict.entry_timing', model.verdict.entry_timing),
        ('verdict.overall', model.verdict.overall),
        ('approach.primary_direction', model.approach.primary_direction),
        ('approach.rhythm', model.approach.rhythm),
        ('expectation.return_range', model.expectation.return_range),
        ('expectation.risk_range', model.expectation.risk_range),
    ]
    for i, item in enumerate(model.dimension_judgements):
        blocks.extend(
            (
                (f'dimension_judgements[{i}].why_include', item.why_include),
                (f'dimension_judgements[{i}].why_limit', item.why_limit),
                (f'dimension_judgements[{i}].when_adjust', item.when_adjust),
            )
        )
    return blocks


def _narrative_text_fields(model: NarrativePayload) -> List[Tuple[str, str]]:
    """收集所有需要过禁用词 / 回避词 / 数字命中的 LM 文本字段（跳过 fund_code 与元数据）。"""
    fields: List[Tuple[str, str]] = [(f'{path}.text', block.text) for path, block in _judgement_blocks(model)]
    for i, item in enumerate(model.dimension_judgements):
        fields.append((f'dimension_judgements[{i}].label', item.label))
    for i, cond in enumerate(model.falsifiable_conditions):
        fields.append((f'falsifiable_conditions[{i}].condition', cond.condition))
        fields.append((f'falsifiable_conditions[{i}].invalidates', cond.invalidates))
    for i, number in enumerate(model.key_numbers):
        fields.append((f'key_numbers[{i}].label', number.label))
        fields.append((f'key_numbers[{i}].value', number.value))
    if model.representative_products is not None:
        for i, picks in enumerate(model.representative_products.by_direction):
            fields.append((f'representative_products.by_direction[{i}].primary.reason', picks.primary.reason))
            if picks.backup is not None:
                fields.append((f'representative_products.by_direction[{i}].backup.reason', picks.backup.reason))
        for i, excluded in enumerate(model.representative_products.excluded):
            fields.append((f'representative_products.excluded[{i}].reason', excluded.reason))
    fields.extend((f'sections[{i}].text', item.text) for i, item in enumerate(model.sections))
    fields.extend((f'chart_bindings[{i}].note', item.note) for i, item in enumerate(model.chart_bindings))
    fields.extend((f'caveats[{i}]', text) for i, text in enumerate(model.caveats))
    return [(path, text) for path, text in fields if text]


def _collect_fact_refs(model: NarrativePayload) -> List[Tuple[str, str]]:
    refs: List[Tuple[str, str]] = []
    for path, block in _judgement_blocks(model):
        refs.extend((f'{path}.fact_refs[{j}]', ref) for j, ref in enumerate(block.fact_refs))
    for i, section in enumerate(model.sections):
        refs.extend((f'sections[{i}].fact_refs[{j}]', ref) for j, ref in enumerate(section.fact_refs))
    for i, cond in enumerate(model.falsifiable_conditions):
        refs.extend((f'falsifiable_conditions[{i}].fact_refs[{j}]', ref) for j, ref in enumerate(cond.fact_refs))
    for i, number in enumerate(model.key_numbers):
        refs.extend((f'key_numbers[{i}].fact_refs[{j}]', ref) for j, ref in enumerate(number.fact_refs))
    if model.representative_products is not None:
        for i, picks in enumerate(model.representative_products.by_direction):
            refs.extend(
                (f'representative_products.by_direction[{i}].primary.fact_refs[{j}]', ref)
                for j, ref in enumerate(picks.primary.fact_refs)
            )
            if picks.backup is not None:
                refs.extend(
                    (f'representative_products.by_direction[{i}].backup.fact_refs[{j}]', ref)
                    for j, ref in enumerate(picks.backup.fact_refs)
                )
        for i, excluded in enumerate(model.representative_products.excluded):
            refs.extend(
                (f'representative_products.excluded[{i}].fact_refs[{j}]', ref)
                for j, ref in enumerate(excluded.fact_refs)
            )
    return refs


def _evidence_ref_groups(model: NarrativePayload) -> List[Tuple[str, List[str]]]:
    """QC3 证据锚点校验对象：每个判断块 / 条件 / 关键数字 / 代表作理由的 fact_refs。"""
    groups: List[Tuple[str, List[str]]] = [(path, list(block.fact_refs)) for path, block in _judgement_blocks(model)]
    groups.extend(
        (f'falsifiable_conditions[{i}]', list(cond.fact_refs)) for i, cond in enumerate(model.falsifiable_conditions)
    )
    groups.extend((f'key_numbers[{i}]', list(number.fact_refs)) for i, number in enumerate(model.key_numbers))
    if model.representative_products is not None:
        for i, picks in enumerate(model.representative_products.by_direction):
            groups.append((f'representative_products.by_direction[{i}].primary', list(picks.primary.fact_refs)))
            if picks.backup is not None:
                groups.append((f'representative_products.by_direction[{i}].backup', list(picks.backup.fact_refs)))
        for i, excluded in enumerate(model.representative_products.excluded):
            groups.append((f'representative_products.excluded[{i}]', list(excluded.fact_refs)))
    groups.extend((f'sections[{i}]', list(section.fact_refs)) for i, section in enumerate(model.sections))
    return groups


def _payload_fund_codes(model: NarrativePayload) -> set:
    codes = set()
    if model.representative_products is not None:
        for picks in model.representative_products.by_direction:
            codes.add(picks.primary.fund_code)
            if picks.backup is not None:
                codes.add(picks.backup.fund_code)
        for excluded in model.representative_products.excluded:
            codes.update([excluded.fund_code])
    return codes


# ── 质检主入口 ────────────────────────────────────────────────────────


def _schema_violations(exc: ValidationError) -> List[str]:
    out = []
    for err in exc.errors():
        loc = '.'.join(str(part) for part in err.get('loc', ())) or '<root>'
        out.append(f'schema: {loc}: {err.get("msg", "invalid")}')
    return out


def _check_metadata(
    model: NarrativePayload,
    fact_bundle: Any,
    expected_fingerprint: Optional[str],
    expected_prompt_version: str,
) -> List[str]:
    violations: List[str] = []
    if model.contract_version != CONTRACT_VERSION:
        violations.append(f'contract_version 必须为 {CONTRACT_VERSION}，实际 {model.contract_version}')
    if model.prompt_version != expected_prompt_version:
        violations.append(f'prompt_version 必须为 {expected_prompt_version}，实际 {model.prompt_version}')
    if isinstance(fact_bundle, dict):
        bundle_mgr = fact_bundle.get('mgr_code')
        if bundle_mgr and bundle_mgr != model.mgr_code:
            violations.append(f'mgr_code 与 fact bundle 不一致：{model.mgr_code} != {bundle_mgr}')
        legs_block = fact_bundle.get('legs')
        bundle_legs = legs_block.get('key') if isinstance(legs_block, dict) else None
        if bundle_legs and bundle_legs != model.legs:
            violations.append(f'legs 与 fact bundle 不一致：{model.legs} != {bundle_legs}')
    if expected_fingerprint and model.fact_fingerprint != expected_fingerprint:
        violations.append('fact_fingerprint 与调用方传入的 fingerprint 不一致')
    return violations


def _check_fact_refs(model: NarrativePayload, fact_bundle: Any) -> List[str]:
    violations: List[str] = []
    for path, ref in _collect_fact_refs(model):
        if not fact_ref_exists(fact_bundle, ref):
            violations.append(f'fact_ref 不存在（{path}）: {ref}')
    return violations


def _bundle_action_phrases(bundle: Any) -> List[str]:
    """事实包里含「加仓/减仓/建仓」的字符串取值（如 action_tag 的「知行合一加仓」），供客观引用豁免。"""
    return [
        leaf
        for leaf in _iter_leaves(bundle)
        if isinstance(leaf, str) and any(word in leaf for word in _OBJECTIVE_ACTION_WORDS)
    ]


def _is_objective_action_mention(text: str, start: int, end: int, bundle_phrases: List[str]) -> bool:
    """判定「加仓/减仓/建仓」命中是否是对事实包字段/取值的客观描述，而非操作指令。"""
    # 1. 复合词「增减仓」描述标签/字段（如「增减仓标签」），其中「减仓」不构成操作指令
    if text[start:end] == '减仓' and start > 0 and text[start - 1] == '增':
        return True
    # 2. 后接客观名词后缀构成名词短语（如「加仓标签」「建仓口径」）
    if text[end:].startswith(_OBJECTIVE_ACTION_NOUN_SUFFIX):
        return True
    # 3. 落在引号内，且引号内容原样命中事实包字符串取值（引用 action_tag 等）
    for left, right in (('「', '」'), ('“', '”'), ("'", "'"), ('"', '"')):
        li = text.rfind(left, 0, start)
        ri = text.find(right, end)
        if li != -1 and ri != -1 and text[li + 1 : ri] in bundle_phrases:
            return True
    return False


def _check_text_fields(model: NarrativePayload, fact_bundle: Any) -> List[str]:
    """QC1 + QC3：禁用措辞 / 回避式表述 + 数字命中 fact bundle。"""
    violations: List[str] = []
    bundle_numbers = _collect_bundle_numbers(fact_bundle)
    allowed_fund_codes = _payload_fund_codes(model)
    action_phrases = _bundle_action_phrases(fact_bundle)
    for path, text in _narrative_text_fields(model):
        scan_text, illegal_marker = prepare_text_for_qc(text, fact_bundle)
        if illegal_marker:
            violations.append(f'原文标注未闭合或非原文（{path}）')
        # 逐命中判定：客观引用豁免仅作用于裸动作词，避免同一文本里先客观后指令被漏检
        for banned in _BANNED_RE.finditer(scan_text):
            if banned.group(0) in _OBJECTIVE_ACTION_WORDS and _is_objective_action_mention(
                scan_text, banned.start(), banned.end(), action_phrases
            ):
                continue
            violations.append(f'禁用措辞（{path}）: {banned.group(0)}')
        evasive = _EVASIVE_RE.search(scan_text)
        if evasive:
            violations.append(f'回避式表述（{path}）: {evasive.group(0)}')
        for match in _NUM_RE.finditer(scan_text):
            token = match.group(0)
            if token in allowed_fund_codes:
                continue
            if not _token_matches_bundle(token, bundle_numbers):
                violations.append(f'数字未命中 fact bundle（{path}）: {token}')
    return violations


def _is_evidence_value(value: Any) -> bool:
    """「证据值」的机器口径：非空标量/字符串；null、空串、dict/list 容器都不算锚点。"""
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (dict, list, tuple, set)):
        return False
    return True


def _check_evidence_anchors(model: NarrativePayload, fact_bundle: Any) -> List[str]:
    """QC3（v2 新增）：每个判断块至少一条 fact_refs 命中非空事实值或原文锚点。"""
    violations: List[str] = []
    for path, refs in _evidence_ref_groups(model):
        anchored = False
        for ref in refs:
            value = resolve_fact_ref(fact_bundle, ref)
            if value is not _MISSING and _is_evidence_value(value):
                anchored = True
                break
        if not anchored:
            violations.append(f'证据锚点不足（{path}）：fact_refs 未命中任何非空事实值或原文锚点')
    return violations


def _check_sections_and_bindings(model: NarrativePayload) -> List[str]:
    violations: List[str] = []
    section_ids = [section.id for section in model.sections]
    for section_id in section_ids:
        if section_id not in SECTION_IDS:
            violations.append(f'sections.id 非法: {section_id}')
    if len(section_ids) != len(set(section_ids)):
        violations.append('sections.id 重复')

    dim_keys = [item.key for item in model.dimension_judgements]
    if len(dim_keys) != len(set(dim_keys)):
        violations.append('dimension_judgements.key 重复')
    for item in model.dimension_judgements:
        if item.scale not in SCALE_LEVELS:
            violations.append(f'dimension_judgements.scale 非法: {item.scale}')

    for i, binding in enumerate(model.chart_bindings):
        if binding.section not in SECTION_IDS:
            violations.append(f'chart_bindings[{i}].section 非法: {binding.section}')
        if binding.chart not in CHART_IDS:
            violations.append(f'chart_bindings[{i}].chart 非法: {binding.chart}')
    binding_sections = [binding.section for binding in model.chart_bindings]
    if len(binding_sections) != len(set(binding_sections)):
        violations.append('chart_bindings.section 重复')
    return violations


def _bundle_conclusion_tier(fact_bundle: Any) -> Optional[str]:
    if not isinstance(fact_bundle, dict):
        return None
    conclusion = fact_bundle.get('conclusion')
    if not isinstance(conclusion, dict):
        return None
    return conclusion.get('tier')


def _check_representative_fund_codes(fact_bundle: Any, chosen: List[str], excluded: List[str]) -> List[str]:
    """代表作在线核对（#4157）：主推/备选必须在管、排除项必须在已知关联（任期未回填即空 ⇒ fail-closed）。"""
    funds = fact_bundle.get('manager_funds') if isinstance(fact_bundle, dict) else None
    active_codes = set(funds.get('active_codes') or []) if isinstance(funds, dict) else set()
    known_codes = set(funds.get('known_codes') or []) if isinstance(funds, dict) else set()
    violations: List[str] = []
    unknown_active = sorted(set(chosen) - active_codes)
    if unknown_active:
        violations.append(f'代表作不在经理在管基金清单（manager_funds.active_codes）: {", ".join(unknown_active)}')
    unknown_excluded = sorted(set(excluded) - known_codes)
    if unknown_excluded:
        violations.append(f'排除项不在经理关联基金清单（manager_funds.known_codes）: {", ".join(unknown_excluded)}')
    return violations


def _check_representative_products(model: NarrativePayload, fact_bundle: Any) -> List[str]:
    picks = model.representative_products
    if picks is None:
        return []
    violations: List[str] = []
    dim_keys = [item.key for item in model.dimension_judgements]
    if not picks.by_direction:
        violations.append('representative_products.by_direction 不能为空')
    directions = [item.direction for item in picks.by_direction]
    if len(directions) != len(set(directions)):
        violations.append('representative_products.direction 重复')
    for direction in directions:
        if direction not in dim_keys:
            violations.append(f'representative_products.direction 不在 dimension_judgements 中: {direction}')
    chosen = []
    for item in picks.by_direction:
        chosen.append(item.primary.fund_code)
        if item.backup is not None:
            chosen.append(item.backup.fund_code)
    if len(chosen) != len(set(chosen)):
        violations.append('representative_products 主推/备选 fund_code 重复')
    excluded_codes = [item.fund_code for item in picks.excluded]
    if len(excluded_codes) != len(set(excluded_codes)):
        violations.append('representative_products.excluded fund_code 重复')
    overlap = sorted(set(chosen) & set(excluded_codes))
    if overlap:
        violations.append(f'fund_code 同时出现在主推与排除: {", ".join(overlap)}')
    violations.extend(_check_representative_fund_codes(fact_bundle, chosen, excluded_codes))
    if _bundle_conclusion_tier(fact_bundle) == 'skip' and picks.by_direction:
        violations.append('conclusion.tier=skip 时不得给出倾向性代表作（自相矛盾）')
    return violations


def validate_narrative(
    payload: Any,
    fact_bundle: Any,
    *,
    expected_fingerprint: Optional[str] = None,
    expected_prompt_version: str = PROMPT_VERSION,
) -> QCReport:
    """按契约 §4 跑质检三道 + 元数据一致性；返回 ``QCReport``（``ok`` 才可渲染）。"""
    try:
        model = NarrativePayload.model_validate(payload)
    except ValidationError as exc:
        return QCReport(_schema_violations(exc))
    violations = _check_metadata(model, fact_bundle, expected_fingerprint, expected_prompt_version)
    violations.extend(_check_fact_refs(model, fact_bundle))
    violations.extend(_check_text_fields(model, fact_bundle))
    violations.extend(_check_evidence_anchors(model, fact_bundle))
    violations.extend(_check_sections_and_bindings(model))
    violations.extend(check_decision_closure(model))
    violations.extend(_check_representative_products(model, fact_bundle))
    return QCReport(violations)


def parse_narrative(
    raw: str,
    fact_bundle: Any,
    *,
    expected_fingerprint: Optional[str] = None,
    expected_prompt_version: str = PROMPT_VERSION,
    corrections_out: Optional[List[str]] = None,
) -> NarrativePayload:
    """从模型原文提取首个 JSON 对象并校验；解析或 QC 不过抛 ``NarrativeQCError``。

    解析后先做两件不放宽 QC 的预处理：① 对 ``_Block`` 槽位的「JSON 字符串」形态做无损归一
    （#4208）；② 对 ``fact_refs`` 做保守纠偏（仅纠明显笔误）。随后仍跑完整质检；
    ``corrections_out`` 可供调试期记录归一/路径纠偏轨迹。
    """
    text = (raw or '').strip()
    match = re.search(r'\{[\s\S]*\}', text)
    if not match:
        raise NarrativeQCError(['json: 输出里找不到 JSON 对象'])
    try:
        data = json.loads(match.group(0))
    except (TypeError, ValueError) as exc:
        raise NarrativeQCError([f'json: {exc}']) from exc
    corrections = corrections_out if corrections_out is not None else []
    data = normalize_payload_blocks(data, corrections)
    _correct_payload_fact_refs(data, fact_bundle, corrections)
    report = validate_narrative(
        data,
        fact_bundle,
        expected_fingerprint=expected_fingerprint,
        expected_prompt_version=expected_prompt_version,
    )
    if not report.ok:
        raise NarrativeQCError(report.violations)
    return NarrativePayload.model_validate(data)


def strip_for_audience(payload: Any, audience: str) -> Dict[str, Any]:
    """按权限档位裁剪（契约 §6）：公开态剔除 ``representative_products``。

    渲染层唯一出口：禁止各页面自行裁剪。未知 audience 直接抛错（不静默放行）。
    """
    if audience not in AUDIENCES:
        raise ValueError(f'未知 audience: {audience}（仅支持 public / private）')
    if isinstance(payload, NarrativePayload):
        data = payload.model_dump()
    elif isinstance(payload, dict):
        data = copy.deepcopy(payload)
    else:
        raise TypeError('payload 必须是 NarrativePayload 或 dict')
    if audience == AUDIENCE_PUBLIC:
        if 'representative_products' in data or data.get('representative_products') is not None:
            data['representative_products'] = None
    return strip_markers(data)
