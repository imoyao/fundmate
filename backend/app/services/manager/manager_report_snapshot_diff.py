# -*- coding: utf-8 -*-
"""快照对比与关键数字抽取（#4168 / P3，设计稿 §4）。

所有数字与判据**只从快照载荷的事实层原值取**，不做二次计算、不臆造「改判条件
已触发」：条件变化以确定性判据 ``conclusion.rules`` 的 passed 跃迁为准，
叙事层 ``falsifiable_conditions`` 只展示文本变化。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

KEY_NUMBER_FIELDS: Tuple[Tuple[str, str, Tuple[str, ...]], ...] = (
    ('tier', '跟踪强度档位', ('conclusion', 'tier')),
    ('satisfied', '满足判据数', ('conclusion', 'satisfied')),
    ('alpha_annual', '年化 α（%）', ('attribution', 'alpha_annual')),
    ('alpha_t', '年化 α t 值', ('attribution', 'alpha_t')),
    ('max_drawdown', '最大回撤（%）', ('drawdown', 'max_drawdown')),
    ('top10_ratio', '前十大集中度（%）', ('holdings', 'top10_ratio')),
)


def _dig(payload: Dict[str, Any], path: Tuple[str, ...]) -> Any:
    node: Any = payload
    for key in path:
        if not isinstance(node, dict):
            return None
        node = node.get(key)
    return node


def extract_summary(fact: Dict[str, Any], narrative: Optional[Dict[str, Any]]) -> str:
    """总判断一句话：优先叙事总判断，否则确定性结论层摘要。"""
    verdict = (narrative or {}).get('verdict') or {}
    overall = verdict.get('overall') if isinstance(verdict, dict) else None
    for candidate in (
        (overall.get('text') if isinstance(overall, dict) else None),
        ((narrative or {}).get('summary') or {}).get('text'),
        (fact.get('conclusion') or {}).get('summary'),
    ):
        if isinstance(candidate, str) and candidate.strip():
            return candidate.strip()
    return ''


def _first_not_none(*values: Any) -> Any:
    for value in values:
        if value is not None:
            return value
    return None


def _scale_latest(fact: Dict[str, Any]) -> Any:
    cap = fact.get('scale_capacity') or {}
    scale = fact.get('scale') or {}
    return _first_not_none(
        cap.get('latest_net_assets_yi'),
        cap.get('latest_scale'),
        scale.get('net_assets'),
        scale.get('latest'),
    )


def _peer_sample_size(fact: Dict[str, Any]) -> Any:
    peer = fact.get('peer_quantiles') or {}
    definition = peer.get('peer_definition') or {}
    sample = definition.get('sample_size') if definition else peer.get('sample_size')
    return sample.get('annual_return') if isinstance(sample, dict) else sample


def extract_key_numbers(
    fact: Dict[str, Any],
    series: Optional[Dict[str, Any]],
    narrative: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    """抽取关键数字快照；无数据留 ``None``，绝不填 0。"""
    numbers: Dict[str, Any] = {key: _dig(fact, path) for key, _, path in KEY_NUMBER_FIELDS}
    nav = (series or {}).get('nav') or []
    rolling = (series or {}).get('rolling_excess') or []
    numbers['nav_end'] = nav[-1][1] if nav and len(nav[-1]) > 1 else None
    numbers['rolling_excess_1y'] = rolling[-1][1] if rolling and len(rolling[-1]) > 1 else None
    numbers['scale_latest'] = _scale_latest(fact)
    numbers['peer_sample_size'] = _peer_sample_size(fact)
    numbers['prompt_version'] = (narrative or {}).get('prompt_version') or ''
    return numbers


def _rule_map(fact: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    rules = (fact.get('conclusion') or {}).get('rules') or []
    return {
        str(rule.get('id') or rule.get('key') or index): rule
        for index, rule in enumerate(rules)
        if isinstance(rule, dict)
    }


def rule_state(rule: Dict[str, Any]) -> str:
    if rule.get('available') is False or rule.get('passed') is None:
        return '缺数据'
    return '满足' if rule.get('passed') else '未满足'


def _condition_changes(prev_fact: Dict[str, Any], curr_fact: Dict[str, Any]) -> List[Dict[str, Any]]:
    before, after = _rule_map(prev_fact), _rule_map(curr_fact)
    changes: List[Dict[str, Any]] = []
    for key, rule in after.items():
        old = before.get(key)
        cur_state = rule_state(rule)
        old_state = None if old is None else rule_state(old)
        if old_state != cur_state:
            changes.append(
                {
                    'key': key,
                    'label': rule.get('label') or key,
                    'previous': old_state,
                    'current': cur_state,
                    'transition': f'{old_state or "新增"} → {cur_state}',
                }
            )
    return changes


def _number_changes(prev_numbers: Dict[str, Any], curr_numbers: Dict[str, Any]) -> List[Dict[str, Any]]:
    labels = {key: label for key, label, _ in KEY_NUMBER_FIELDS}
    labels.update(
        {
            'nav_end': '累计净值指数',
            'rolling_excess_1y': '近一年滚动超额（%）',
            'scale_latest': '最新规模（亿元）',
            'peer_sample_size': '同类样本量',
        }
    )
    changes: List[Dict[str, Any]] = []
    for key, label in labels.items():
        old, new = prev_numbers.get(key), curr_numbers.get(key)
        if old == new:
            continue
        delta = None
        if (
            isinstance(old, (int, float))
            and isinstance(new, (int, float))
            and not isinstance(old, bool)
            and not isinstance(new, bool)
        ):
            delta = round(float(new) - float(old), 4)
        changes.append({'key': key, 'label': label, 'previous': old, 'current': new, 'delta': delta})
    return changes


def diff_snapshots(previous: Optional[Dict[str, Any]], current: Dict[str, Any]) -> Dict[str, Any]:
    """生成「与上期对比」结构；无上期时 ``first_generated=True``。"""
    if previous is None:
        return {
            'first_generated': True,
            'previous': None,
            'verdict_change': {'changed': False, 'previous': '', 'current': current.get('summary') or ''},
            'condition_changes': [],
            'key_number_changes': [],
            'notice': '首次生成，暂无上期可对比',
        }
    prev_nums = previous.get('key_numbers') or {}
    curr_nums = current.get('key_numbers') or {}
    prev_summary = previous.get('summary') or ''
    curr_summary = current.get('summary') or ''
    return {
        'first_generated': False,
        'previous': {
            'id': previous.get('id'),
            'created_at': previous.get('created_at'),
            'prompt_version': previous.get('prompt_version'),
            'fact_fingerprint': previous.get('fact_fingerprint'),
            'summary': prev_summary,
        },
        'verdict_change': {
            'changed': prev_summary != curr_summary,
            'previous': prev_summary,
            'current': curr_summary,
        },
        'condition_changes': _condition_changes(
            (previous.get('payload') or {}).get('fact') or {},
            (current.get('payload') or {}).get('fact') or {},
        ),
        'key_number_changes': _number_changes(prev_nums, curr_nums),
    }
