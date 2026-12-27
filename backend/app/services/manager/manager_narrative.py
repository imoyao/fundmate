# -*- coding: utf-8 -*-
"""经理研究报告 LM 判断层输出契约与机器质检（#4066 后续）。

契约见 ``docs/spec/manager-report-lm-contract.md``（v1）。本模块是**纯函数**：
不发起模型调用、不碰数据库、不读写缓存；只负责四件事：

1. 契约 v1 的 pydantic 结构（``extra='forbid'``，多字段/缺字段直接判不过）；
2. 质检三道（契约 §4）：
   - QC1 数字必须命中 fact bundle、``fact_refs`` 必须可解析；
   - QC2 结论 / 定位 / 失效条件 / 代表作不自相矛盾；
   - QC3 必带可证伪条件、不得出现设计稿 §2.1 禁用措辞；
3. ``parse_narrative``：从模型原文提取 JSON → 校验，不过就抛 ``NarrativeQCError``
   （调用方据此降级回事实层，不半渲染、不二次改写）；
4. ``strip_for_audience``：公开态剔除 ``representative_products``，私人决策卡保留。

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

CONTRACT_VERSION = 'v1'
PROMPT_VERSION = 'lm-v2'

AUDIENCE_PUBLIC = 'public'
AUDIENCE_PRIVATE = 'private'
AUDIENCES = (AUDIENCE_PUBLIC, AUDIENCE_PRIVATE)

#: 报告页六节（与 ``frontend/src/views/manager/report.vue`` 的 toc 一一对应）
SECTION_IDS = ('verdict', 'return', 'drawdown', 'timing', 'source', 'review')
#: 报告页现有图表标识（见 ``ReportChart.vue`` 在各节的调用）
CHART_IDS = ('nav', 'drawdown', 'rolling_excess', 'annual', 'quadrants')
#: 契约 §2.3：一个经理最多 2~3 个方向（上限 3）
MAX_DIRECTIONS = 3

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


class PositioningItem(_StrictModel):
    """按仓位定位的分层判断（标签体系待校准，key 先为稳定 slug）。"""

    key: str = Field(min_length=1, pattern=r'^[a-z][a-z0-9_]*$')
    label: str = Field(min_length=1)
    fit_for: str = Field(min_length=1)
    not_fit_for: str = Field(min_length=1)
    fact_refs: List[str] = Field(min_length=1)


class FalsifiableCondition(_StrictModel):
    """可证伪条件：什么触发 → 哪个判断作废 / 怎么办。"""

    key: str = Field(min_length=1, pattern=r'^[a-z][a-z0-9_]*$')
    condition: str = Field(min_length=1)
    invalidates: str = Field(min_length=1)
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
    """LM 判断层输出的完整 JSON 契约（contract_version = v1）。"""

    contract_version: str = Field(min_length=1)
    prompt_version: str = Field(min_length=1)
    mgr_code: str = Field(min_length=1)
    legs: str = Field(min_length=1)
    fact_fingerprint: str = Field(min_length=1)
    summary: _Block
    sections: List[SectionBlock] = Field(default_factory=list)
    positioning: List[PositioningItem] = Field(min_length=1, max_length=MAX_DIRECTIONS)
    falsifiable_conditions: List[FalsifiableCondition] = Field(min_length=1)
    representative_products: Optional[RepresentativeProducts] = None
    highlights: List[_Block] = Field(default_factory=list)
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


def _narrative_text_fields(model: NarrativePayload) -> List[Tuple[str, str]]:
    """收集所有需要过禁用词 / 数字命中的 LM 文本字段（跳过 fund_code 与元数据）。"""
    fields: List[Tuple[str, str]] = [('summary.text', model.summary.text)]
    fields.extend((f'sections[{i}].text', item.text) for i, item in enumerate(model.sections))
    for i, item in enumerate(model.positioning):
        fields.append((f'positioning[{i}].label', item.label))
        fields.append((f'positioning[{i}].fit_for', item.fit_for))
        fields.append((f'positioning[{i}].not_fit_for', item.not_fit_for))
    for i, cond in enumerate(model.falsifiable_conditions):
        fields.append((f'falsifiable_conditions[{i}].condition', cond.condition))
        fields.append((f'falsifiable_conditions[{i}].invalidates', cond.invalidates))
    if model.representative_products is not None:
        for i, picks in enumerate(model.representative_products.by_direction):
            fields.append((f'representative_products.by_direction[{i}].primary.reason', picks.primary.reason))
            if picks.backup is not None:
                fields.append((f'representative_products.by_direction[{i}].backup.reason', picks.backup.reason))
        for i, excluded in enumerate(model.representative_products.excluded):
            fields.append((f'representative_products.excluded[{i}].reason', excluded.reason))
    fields.extend((f'highlights[{i}].text', item.text) for i, item in enumerate(model.highlights))
    fields.extend((f'chart_bindings[{i}].note', item.note) for i, item in enumerate(model.chart_bindings))
    fields.extend((f'caveats[{i}]', text) for i, text in enumerate(model.caveats))
    return [(path, text) for path, text in fields if text]


def _collect_fact_refs(model: NarrativePayload) -> List[Tuple[str, str]]:
    refs: List[Tuple[str, str]] = []
    refs.extend((f'summary.fact_refs[{i}]', ref) for i, ref in enumerate(model.summary.fact_refs))
    for i, section in enumerate(model.sections):
        refs.extend((f'sections[{i}].fact_refs[{j}]', ref) for j, ref in enumerate(section.fact_refs))
    for i, item in enumerate(model.positioning):
        refs.extend((f'positioning[{i}].fact_refs[{j}]', ref) for j, ref in enumerate(item.fact_refs))
    for i, cond in enumerate(model.falsifiable_conditions):
        refs.extend((f'falsifiable_conditions[{i}].fact_refs[{j}]', ref) for j, ref in enumerate(cond.fact_refs))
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
    for i, item in enumerate(model.highlights):
        refs.extend((f'highlights[{i}].fact_refs[{j}]', ref) for j, ref in enumerate(item.fact_refs))
    return refs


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


def _check_text_fields(model: NarrativePayload, fact_bundle: Any) -> List[str]:
    """QC3：禁用措辞 + 数字命中 fact bundle。"""
    violations: List[str] = []
    bundle_numbers = _collect_bundle_numbers(fact_bundle)
    allowed_fund_codes = _payload_fund_codes(model)
    for path, text in _narrative_text_fields(model):
        banned = _BANNED_RE.search(text)
        if banned:
            violations.append(f'禁用措辞（{path}）: {banned.group(0)}')
        for match in _NUM_RE.finditer(text):
            token = match.group(0)
            if token in allowed_fund_codes:
                continue
            if not _token_matches_bundle(token, bundle_numbers):
                violations.append(f'数字未命中 fact bundle（{path}）: {token}')
    return violations


def _check_sections_and_bindings(model: NarrativePayload) -> List[str]:
    violations: List[str] = []
    section_ids = [section.id for section in model.sections]
    for section_id in section_ids:
        if section_id not in SECTION_IDS:
            violations.append(f'sections.id 非法: {section_id}')
    if len(section_ids) != len(set(section_ids)):
        violations.append('sections.id 重复')

    pos_keys = [item.key for item in model.positioning]
    if len(pos_keys) != len(set(pos_keys)):
        violations.append('positioning.key 重复')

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
    pos_keys = [item.key for item in model.positioning]
    if not picks.by_direction:
        violations.append('representative_products.by_direction 不能为空')
    directions = [item.direction for item in picks.by_direction]
    if len(directions) != len(set(directions)):
        violations.append('representative_products.direction 重复')
    for direction in directions:
        if direction not in pos_keys:
            violations.append(f'representative_products.direction 不在 positioning 中: {direction}')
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
    violations.extend(_check_sections_and_bindings(model))
    violations.extend(_check_representative_products(model, fact_bundle))
    return QCReport(violations)


def parse_narrative(
    raw: str,
    fact_bundle: Any,
    *,
    expected_fingerprint: Optional[str] = None,
    expected_prompt_version: str = PROMPT_VERSION,
) -> NarrativePayload:
    """从模型原文提取首个 JSON 对象并校验；解析或 QC 不过抛 ``NarrativeQCError``。"""
    text = (raw or '').strip()
    match = re.search(r'\{[\s\S]*\}', text)
    if not match:
        raise NarrativeQCError(['json: 输出里找不到 JSON 对象'])
    try:
        data = json.loads(match.group(0))
    except (TypeError, ValueError) as exc:
        raise NarrativeQCError([f'json: {exc}']) from exc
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
    return data
