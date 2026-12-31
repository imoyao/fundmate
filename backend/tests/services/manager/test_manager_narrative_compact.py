# -*- coding: utf-8 -*-
"""判断层输入裁剪判据：图表用逐日时序不得把结论/改判字段与路径索引挤出输入。"""

import json

from app.services.manager import manager_narrative_prompt

FINGERPRINT = '6d268cb095472f36ba18940240fea065d8c12ed8788e4dfcb94e2fa560f930e2'


def _bundle_with_daily_curve():
    """模拟真实经理事实层：career_timeline.segments[0].points 1869 个逐日净值点。"""
    return {
        'mgr_code': '98ce0328fff1',
        'career_timeline': {
            'coverage': 'full',
            'segments': [
                {
                    'stint_key': 'mgr:1286|24|2019-04-23',
                    'metrics': {'annualized_return_pct': 12.34, 'max_drawdown_pct': -23.45},
                    'points': [{'date': f'2020-01-{i % 28 + 1:02d}', 'value': 1.0 + i * 0.001} for i in range(1869)],
                }
            ],
        },
        'conclusion': {'tier': 'watch', 'text': '结论字段必须送达模型'},
        'review_conditions': {'conditions': [{'key': 'scale_drop', 'condition': '规模连续两季下滑'}]},
    }


def test_daily_curve_must_not_evict_conclusion_or_path_hint():
    bundle = _bundle_with_daily_curve()
    content = manager_narrative_prompt.build_user_content(bundle, legs='default', fact_fingerprint=FINGERPRINT)
    data = json.loads(content)
    assert len(content) <= manager_narrative_prompt.MAX_FACT_CHARS
    assert 'fact_bundle' in data, '真实规模事实包不得被字符串硬截断为 fact_bundle_prefix'
    assert data['fact_bundle']['conclusion'] == bundle['conclusion']
    assert data['fact_bundle']['review_conditions'] == bundle['review_conditions']
    hint = data.get('fact_ref_path_hint', '')
    assert 'conclusion.tier' in hint
    assert 'review_conditions.conditions[i].condition [i=0..0]' in hint


def test_path_hint_must_not_drop_tail_decision_paths():
    """路径索引按字母序截断时，尾部 review_conditions / scale_capacity 会被挤掉。"""
    bundle = _bundle_with_daily_curve()
    bundle['scale_capacity'] = {'capacity_signals': [{'key': 'rapid_growth_yoy', 'triggered': True}]}
    bundle['review_conditions'] = {'upgrade': {'gaps': [{'key': 'size', 'available': True}]}}
    bundle['padding'] = {f'pad_{i:04d}': 'x' * 10 for i in range(900)}
    content = manager_narrative_prompt.build_user_content(bundle, legs='default', fact_fingerprint=FINGERPRINT)
    data = json.loads(content)
    hint = data.get('fact_ref_path_hint', '')
    assert 'fact_bundle' in data
    assert 'scale_capacity.capacity_signals[i].triggered [i=0..0]' in hint
    assert 'review_conditions.upgrade.gaps[i].available [i=0..0]' in hint


def test_compact_does_not_mutate_caller_bundle():
    bundle = _bundle_with_daily_curve()
    manager_narrative_prompt.build_user_content(bundle, legs='default', fact_fingerprint=FINGERPRINT)
    assert len(bundle['career_timeline']['segments'][0]['points']) == 1869


def test_compact_keeps_metrics_and_boundary_points():
    from app.services.manager.manager_narrative_compact import compact_for_prompt

    bundle = _bundle_with_daily_curve()
    slim = compact_for_prompt(bundle)
    points = slim['career_timeline']['segments'][0]['points']
    assert len(points) == 2
    assert points[0] == bundle['career_timeline']['segments'][0]['points'][0]
    assert points[1] == bundle['career_timeline']['segments'][0]['points'][-1]
    assert slim['career_timeline']['segments'][0]['metrics'] == (bundle['career_timeline']['segments'][0]['metrics'])
    assert slim['conclusion'] == bundle['conclusion']
    assert slim['review_conditions'] == bundle['review_conditions']
