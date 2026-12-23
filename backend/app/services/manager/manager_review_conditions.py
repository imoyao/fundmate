# -*- coding: utf-8 -*-
"""改判条件面板（S5，2026-12-23）：把「什么时候该改看」写成可核验的条件。

## 为什么不是再给一句结论

原始研究材料里最值钱的不是「现在能不能买」，而是**可核验的承诺**：
「三条件同时满足才转多」「连续两季跑输就复核」。产品里不能输出时点判断，
但可以输出**机器可核验的条件 + 当前值**——用户看到的是「上调还需 2 条、当前缺口是哪几条」，
而不是我们替他下注。词表与结论层一致：只说跟踪强度，不含买卖动作词。

## 不另造判据

面板完全消费 `conclusion.rules`（同一份规则表、同一批阈值与实测值），
只回答「要改判，哪几条必须翻转」。若在这里另写一套阈值，两处迟早分叉。
"""

from typing import Any, Dict, List, Optional, Tuple

from app.services.manager.manager_conclusion import TIER_LABELS, TIER_OBSERVE, TIER_SKIP, TIER_WATCH

#: 升降档的档位阶梯（与 `manager_conclusion` 的满足条数规则一致）
_TIER_LADDER = (TIER_SKIP, TIER_OBSERVE, TIER_WATCH)
#: 达到各档所需的可评估且满足条数（`_tier_for` 的逆映射）
_TIER_REQUIRED = {TIER_SKIP: 0, TIER_OBSERVE: 2, TIER_WATCH: 3}


def _rule_brief(rule: Dict[str, Any]) -> Dict[str, Any]:
    return {
        'key': rule.get('key'),
        'label': rule.get('label'),
        'criterion': rule.get('criterion'),
        'observed': rule.get('observed'),
        'reason': rule.get('reason'),
        'available': rule.get('available'),
        'passed': rule.get('passed'),
    }


def _neighbors(tier: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
    """当前档位在阶梯上的上下相邻档（不在阶梯内则都没有）。"""
    if tier not in _TIER_LADDER:
        return None, None
    idx = _TIER_LADDER.index(tier)
    prev_tier = _TIER_LADDER[idx - 1] if idx > 0 else None
    next_tier = _TIER_LADDER[idx + 1] if idx + 1 < len(_TIER_LADDER) else None
    return prev_tier, next_tier


def _upgrade_block(rules: List[Dict[str, Any]], tier: Optional[str], satisfied: int) -> Dict[str, Any]:
    _, next_tier = _neighbors(tier)
    required = _TIER_REQUIRED.get(next_tier) if next_tier else None
    return {
        'target': next_tier,
        'target_label': TIER_LABELS.get(next_tier) if next_tier else None,
        'required_satisfied': required,
        'current_satisfied': satisfied,
        'still_needed': max(0, required - satisfied) if required is not None else 0,
        'gaps': [_rule_brief(r) for r in rules if r.get('passed') is not True],
        'note': (
            f'上调至「{TIER_LABELS[next_tier]}」需至少 {required} 条判据满足，当前 {satisfied} 条'
            if next_tier and required is not None
            else '已处于最高跟踪强度，无上调路径'
        ),
    }


def _downgrade_block(rules: List[Dict[str, Any]], tier: Optional[str]) -> Dict[str, Any]:
    """下调/复核条件 = 当前已满足的判据中，哪几条翻转就是明确的改判信号。"""
    prev_tier, _ = _neighbors(tier)
    return {
        'target': prev_tier,
        'target_label': TIER_LABELS.get(prev_tier) if prev_tier else None,
        'signals': [_rule_brief(r) for r in rules if r.get('passed') is True],
        'note': (
            f'下列已满足的判据若翻转为不满足，且满足条数低于 {_TIER_REQUIRED[tier]}，即回到「{TIER_LABELS[prev_tier]}」'
            if prev_tier and tier
            else '当前已是最低跟踪强度；若原缺口数据接入后仍不通过，维持不变'
        ),
    }


def _anchor_note(drawdown: Dict[str, Any]) -> Optional[str]:
    anchor = drawdown.get('anchor')
    if not anchor or not anchor.get('first_date'):
        return None
    occ = anchor.get('occurrences')
    case = '（样本仅 1 次，属个案而非规律）' if occ is not None and occ <= 1 else ''
    return (
        f'历史深跌锚点：首次跌破 {anchor.get("threshold")} 是在 {anchor["first_date"]}，'
        f'之后又跌 {anchor.get("further_drawdown")}%；共触及 {occ} 次{case}。'
    )


def build_review_conditions(payload: Dict[str, Any]) -> Dict[str, Any]:
    """由分析 payload 生成改判条件面板（纯函数，不重算任何指标）。"""
    conclusion = payload.get('conclusion') or {}
    rules = conclusion.get('rules') or []
    tier = conclusion.get('tier')
    satisfied = int(conclusion.get('satisfied') or 0)
    available = int(conclusion.get('available_count') or 0)
    total = int(conclusion.get('total_count') or len(rules))
    return {
        'available': bool(rules),
        'current_tier': tier,
        'current_label': conclusion.get('label'),
        'coverage': f'{available}/{total} 条判据可评估，{satisfied} 条满足',
        'upgrade': _upgrade_block(rules, tier, satisfied),
        'downgrade': _downgrade_block(rules, tier),
        'anchor_note': _anchor_note(payload.get('drawdown') or {}),
        'basis': '改判条件直接复用结论层的四条判据与阈值，不另设一套口径；仅为跟踪强度变化条件，非买卖建议',
    }


__all__ = ['build_review_conditions']
