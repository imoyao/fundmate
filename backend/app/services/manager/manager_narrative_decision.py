# -*- coding: utf-8 -*-
"""决策闭环 QC4：适配性结论放开，但决策要素必须锚定事实（lm-v6）。

五要素（角色刻度 / 适配与不适配 / 介入姿态 / 保守折算预期 / 改判条件）中，
角色刻度与改判条件由 schema 强制存在，这里钉住最容易「临场发挥」的两环：
预期区间必须回溯贝叶斯收缩区间，介入姿态必须回溯买点层事实。
"""

from __future__ import annotations

from typing import Any, List, Tuple

#: 预期收益区间必须锚定贝叶斯收缩区间（「年化超额多少」不得凭空给数）
DECISION_EXPECTATION_REF_PREFIX = 'attribution.shrinkage.'
#: 介入姿态/节奏必须锚定买点层事实（「不宜追高」必须能回溯到回撤/规模/容量/信号）
DECISION_ENTRY_REF_PREFIXES: Tuple[str, ...] = (
    'drawdown.',
    'scale.',
    'scale_capacity.',
    'scale_trend.',
    'conclusion.',
    'review_conditions.',
)


def check_decision_closure(model: Any) -> List[str]:
    violations: List[str] = []
    return_refs = model.expectation.return_range.fact_refs
    if not any(ref.startswith(DECISION_EXPECTATION_REF_PREFIX) for ref in return_refs):
        violations.append(f'决策闭环缺预期锚点（expectation.return_range 须引用 {DECISION_EXPECTATION_REF_PREFIX}*）')
    for label, block in (
        ('verdict.entry_timing', model.verdict.entry_timing),
        ('approach.rhythm', model.approach.rhythm),
    ):
        if not any(ref.startswith(DECISION_ENTRY_REF_PREFIXES) for ref in block.fact_refs):
            violations.append(f'决策闭环缺买点层锚点（{label} 须引用买点层事实）')
    return violations


__all__ = [
    'DECISION_ENTRY_REF_PREFIXES',
    'DECISION_EXPECTATION_REF_PREFIX',
    'check_decision_closure',
]
