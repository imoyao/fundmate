# -*- coding: utf-8 -*-
"""经理深度分析的**结论层**：四条判据 → 三档跟踪强度（纯函数，无 IO）。

## 为什么结论是「跟踪强度」而不是「买不买」

用户要的是「值不值得花时间盯」，不是替他把钱押出去。所以词表**只允许**三档
「值得跟踪 / 观察 / 暂不跟踪」，禁用「买入 / 卖出 / 加仓 / 减仓」——模糊但可核验，
且不越合规红线（`pricing-tier.md` 的准则之外还有一条更硬的：不给投资建议）。

## 为什么做成「规则表」而不是几个 if

四条判据各有自己的数据前置条件：α 显著性、环境胜率来自已接入的净值与因子腿；
规模分位、净赎回来自 P1 季频规模与份额（`fund_scale_history`），且**同档池样本
不足 20 只**或**市值档未判定**时仍会降级。做成规则表后，**每条自带 `available`
与 `reason`**：数据没接进来的判据显示「未接入」，而不是让整块结论消失或悄悄少算一条。

⚠️ 少算一条与「这条不满足」是两件事：前者是**证据缺口**，后者是**负面证据**。
把它们混成一个计数，会让「暂时没数据」被读成「他不行」——这是本模块最容易犯的错，
故 `satisfied` 只统计 `available=True` 且 `passed=True` 的条目。

## 三档的判据

| 满足条数 | 档位 | 语义 |
|---|---|---|
| ≥3 | `watch` 值得跟踪 | 能力可验证，且当前不在逆风侧 |
| =2 | `observe` 观察 | 有可取之处，但证据不够 |
| ≤1 | `skip` 暂不跟踪 | 超额无法与风格区分，或明确逆风 |

**可得条数不足时在文案里说出来**（`coverage`）：只评估了 2 条就下「观察」，
与评估了 4 条下「观察」不是同一句话。
"""

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

#: 结论档位（前端按 key 映射视觉；禁用「买入/卖出」类词）
TIER_WATCH = 'watch'
TIER_OBSERVE = 'observe'
TIER_SKIP = 'skip'

TIER_LABELS: Dict[str, str] = {
    TIER_WATCH: '值得跟踪',
    TIER_OBSERVE: '观察',
    TIER_SKIP: '暂不跟踪',
}

#: 判据阈值（2026-12-23 定稿，随首次标定写死；改动须 bump 算法版本）
ALPHA_T_THRESHOLD = 2.0
QUADRANT_WIN_RATE_THRESHOLD = 60.0
#: 规模过载判据：同市值档基金池中的规模分位上限（P1：需规模时序 + 同风格池标定）
SIZE_PERCENTILE_THRESHOLD = 80.0
#: 负反馈判据：近两季净赎回占份额比（P1：需份额变动数据）
REDEEM_RATIO_THRESHOLD = 20.0

#: 判据 key（稳定枚举，前端按 key 排布）
RULE_ALPHA = 'alpha_significance'
RULE_REGIME = 'regime_tailwind'
RULE_SIZE = 'size_not_overloaded'
RULE_REDEEM = 'no_redemption_feedback'

RULE_LABELS: Dict[str, str] = {
    RULE_ALPHA: '选股超额显著',
    # 标签必须与**通过条件**同极性：通过 = 胜率 ≥60% = 当下环境正是他擅长的。
    # 写成「当前风格环境不顺风」会与 ✓ 的语义打架（通过却显示"不顺风"）。
    RULE_REGIME: '当前风格环境顺风',
    RULE_SIZE: '规模未过载',
    RULE_REDEEM: '无赎回负反馈',
}


@dataclass(frozen=True)
class RuleResult:
    """单条判据。`available=False` 时 `passed` 必为 `None`（不是 False）。"""

    key: str
    label: str
    available: bool
    passed: Optional[bool] = None
    #: 判据原文（给人看：阈值 + 口径）
    criterion: str = ''
    #: 实测值文案（如「t=0.94」「胜率 78%」），缺失为 None
    observed: Optional[str] = None
    #: 不可用时的原因（**为什么没数据**，不是「不满足」）
    reason: Optional[str] = None


@dataclass(frozen=True)
class Conclusion:
    tier: Optional[str]
    label: Optional[str]
    #: 一句话结论（档位 + 最紧的约束），模板生成、不含形容词性判断
    summary: str
    #: 满足的判据数（**只数 available 且 passed 的**）
    satisfied: int = 0
    #: 可评估的判据数 / 总判据数
    available_count: int = 0
    total_count: int = 0
    #: 结论的限定语（如「4 条判据中 2 条可评估」）
    coverage_note: str = ''
    rules: List[Dict[str, Any]] = field(default_factory=list)


def _alpha_rule(attribution: Dict[str, Any]) -> RuleResult:
    if not attribution.get('available'):
        return RuleResult(
            key=RULE_ALPHA,
            label=RULE_LABELS[RULE_ALPHA],
            available=False,
            criterion=f'α 的 t 值 ≥ {ALPHA_T_THRESHOLD:.0f} 且 α > 0',
            reason=attribution.get('reason') or '回归结果不可用',
        )
    t = attribution.get('alpha_t')
    alpha = attribution.get('alpha_annual')
    passed = bool(t is not None and alpha is not None and t >= ALPHA_T_THRESHOLD and alpha > 0)
    return RuleResult(
        key=RULE_ALPHA,
        label=RULE_LABELS[RULE_ALPHA],
        available=True,
        passed=passed,
        criterion=f'α 的 t 值 ≥ {ALPHA_T_THRESHOLD:.0f} 且 α > 0',
        observed=f't={t:.2f}，α={alpha:+.2f}%' if t is not None and alpha is not None else None,
    )


def _regime_rule(quadrants: Dict[str, Any]) -> RuleResult:
    """当前所处象限的**历史胜率**是否 ≥ 阈值。

    注意主语：判的是「他擅不擅长**当下这个环境**」，不是「当下环境好不好」。
    环境好坏是市场问题，与我们评经理无关。
    """
    if not quadrants.get('available'):
        return RuleResult(
            key=RULE_REGIME,
            label=RULE_LABELS[RULE_REGIME],
            available=False,
            criterion=f'当前象限历史胜率 ≥ {QUADRANT_WIN_RATE_THRESHOLD:.0f}%',
            reason=quadrants.get('reason') or '象限数据不可用',
        )
    current = quadrants.get('current_key')
    cells = {c.get('key'): c for c in (quadrants.get('cells') or [])}
    cell = cells.get(current) if current else None
    if not cell or not cell.get('months'):
        return RuleResult(
            key=RULE_REGIME,
            label=RULE_LABELS[RULE_REGIME],
            available=False,
            criterion=f'当前象限历史胜率 ≥ {QUADRANT_WIN_RATE_THRESHOLD:.0f}%',
            reason='当前环境在窗口内没有可比较的历史月份',
        )
    win = cell.get('win_rate')
    passed = bool(win is not None and win >= QUADRANT_WIN_RATE_THRESHOLD)
    return RuleResult(
        key=RULE_REGIME,
        label=RULE_LABELS[RULE_REGIME],
        available=True,
        passed=passed,
        criterion=f'当前象限历史胜率 ≥ {QUADRANT_WIN_RATE_THRESHOLD:.0f}%',
        observed=f'{cell.get("label")}，胜率 {win:.0f}%（{cell.get("months")} 个月）' if win is not None else None,
    )


def _size_rule(scale: Dict[str, Any]) -> RuleResult:
    """规模过载：**同市值档池中的规模分位** < P80。

    刻意不用绝对规模阈值：微盘 30 亿即到容量上限、大盘价值可容百亿，
    同一个数字套在所有档上必然错（2026-12-23 用户定调）。

    注意降级的**两种原因要分开说**：「规模数据没采」与「池子样本不足」是不同的缺口，
    后者意味着数据在但横向比较还不成立（`MIN_POOL_SIZE` 见 `manager_scale`）。
    """
    criterion = f'规模在同市值档基金池中的分位 < P{SIZE_PERCENTILE_THRESHOLD:.0f}'
    if not scale.get('available'):
        return RuleResult(
            key=RULE_SIZE,
            label=RULE_LABELS[RULE_SIZE],
            available=False,
            criterion=criterion,
            reason=scale.get('reason') or '规模数据不可用',
        )
    pct = scale.get('scale_percentile') or {}
    if not pct.get('available'):
        return RuleResult(
            key=RULE_SIZE,
            label=RULE_LABELS[RULE_SIZE],
            available=False,
            criterion=criterion,
            reason=pct.get('reason') or '同市值档池样本不足',
        )
    value = pct.get('percentile')
    passed = bool(value is not None and value < SIZE_PERCENTILE_THRESHOLD)
    return RuleResult(
        key=RULE_SIZE,
        label=RULE_LABELS[RULE_SIZE],
        available=True,
        passed=passed,
        criterion=criterion,
        observed=f'分位 {value:.0f}%（池 {pct.get("pool_size")} 只）' if value is not None else None,
    )


def _redeem_rule(scale: Dict[str, Any]) -> RuleResult:
    """负反馈：近两季**净赎回 / 期初份额** ≤ 20%。

    分母是期初份额而不是当前份额：用当前份额做分母，在"已经赎掉一半"之后比例会被
    算小，恰好把最严重的情形掩盖掉（`manager_scale.redeem_stat` 的注释）。
    """
    criterion = f'近两季净赎回占期初份额 ≤ {REDEEM_RATIO_THRESHOLD:.0f}%'
    if not scale.get('available'):
        return RuleResult(
            key=RULE_REDEEM,
            label=RULE_LABELS[RULE_REDEEM],
            available=False,
            criterion=criterion,
            reason=scale.get('reason') or '份额数据不可用',
        )
    redeem = scale.get('redeem') or {}
    if not redeem.get('available'):
        return RuleResult(
            key=RULE_REDEEM,
            label=RULE_LABELS[RULE_REDEEM],
            available=False,
            criterion=criterion,
            reason=redeem.get('reason') or '期数不足',
        )
    ratio = redeem.get('ratio')
    passed = bool(ratio is not None and ratio <= REDEEM_RATIO_THRESHOLD)
    return RuleResult(
        key=RULE_REDEEM,
        label=RULE_LABELS[RULE_REDEEM],
        available=True,
        passed=passed,
        criterion=criterion,
        # 负数=净流入。写成「净赎回 -118.8%」要读者做两次心算，直接说净申购。
        observed=(
            f'净申购 {abs(ratio):.1f}%（近 {redeem.get("quarters")} 季）'
            if ratio < 0
            else f'净赎回 {ratio:+.1f}%（近 {redeem.get("quarters")} 季）'
        ),
    )


def _tier_for(satisfied: int) -> str:
    """满足条数 → 跟踪强度。阈值表见模块 docstring。"""
    if satisfied >= 3:
        return TIER_WATCH
    if satisfied == 2:
        return TIER_OBSERVE
    return TIER_SKIP


def _summary_for(tier: str, available: List[RuleResult], failed: List[RuleResult], missing: List[RuleResult]) -> str:
    """一句话结论：档位 + **最紧的那条约束**（先说不满足的，没有再说缺口）。"""
    if failed:
        return f'{TIER_LABELS[tier]}：{failed[0].label}未满足（{failed[0].observed or "见下方判据"}）'
    if missing:
        return f'{TIER_LABELS[tier]}：已可评估的 {len(available)} 条均满足，其余 {len(missing)} 条待数据接入'
    return f'{TIER_LABELS[tier]}：四条判据全部满足'


def build_conclusion(payload: Dict[str, Any]) -> Conclusion:
    """由分析 payload 生成结论。`payload` 即 `_assemble` 的产出（cap_tier 暂不参与判据）。

    `cap_tier` 不直接进判据是刻意的：它是**容量基准的分母**，而不是一条独立的证据。
    把它当判据会让「档位判不出来」直接压低结论档，而档位缺失是数据问题、不是能力问题。
    """
    scale = payload.get('scale') or {}
    rules = [
        _alpha_rule(payload.get('attribution') or {}),
        _regime_rule(payload.get('quadrants') or {}),
        _size_rule(scale),
        _redeem_rule(scale),
    ]

    available_rules = [r for r in rules if r.available]
    satisfied = sum(1 for r in available_rules if r.passed)
    failed = [r for r in available_rules if r.passed is False]
    missing = [r for r in rules if not r.available]

    if not available_rules:
        tier = None
        summary = '可评估的判据不足，暂不给结论。'
    else:
        tier = _tier_for(satisfied)
        summary = _summary_for(tier, available_rules, failed, missing)

    coverage_note = f'{len(rules)} 条判据中 {len(available_rules)} 条可评估' + (
        f'（{len(missing)} 条待数据接入）' if missing else ''
    )

    return Conclusion(
        tier=tier,
        label=TIER_LABELS.get(tier) if tier else None,
        summary=summary,
        satisfied=satisfied,
        available_count=len(available_rules),
        total_count=len(rules),
        coverage_note=coverage_note,
        rules=[
            {
                'key': r.key,
                'label': r.label,
                'available': r.available,
                'passed': r.passed,
                'criterion': r.criterion,
                'observed': r.observed,
                'reason': r.reason,
            }
            for r in rules
        ],
    )


__all__ = [
    'TIER_WATCH',
    'TIER_OBSERVE',
    'TIER_SKIP',
    'TIER_LABELS',
    'ALPHA_T_THRESHOLD',
    'QUADRANT_WIN_RATE_THRESHOLD',
    'SIZE_PERCENTILE_THRESHOLD',
    'REDEEM_RATIO_THRESHOLD',
    'RULE_ALPHA',
    'RULE_REGIME',
    'RULE_SIZE',
    'RULE_REDEEM',
    'RuleResult',
    'Conclusion',
    'build_conclusion',
]
