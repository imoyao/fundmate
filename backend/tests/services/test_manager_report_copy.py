# -*- coding: utf-8 -*-
"""报告页文案单一来源：页头事实句 / 小结判断收口 / 读图方法说明三层分工。"""

from app.services.manager.manager_report_copy import build_report_copy
from tests.services.test_manager_report_html import _fact, _series

SECTIONS = (
    'nav-verdict',
    'nav-return',
    'nav-drawdown',
    'nav-timing',
    'nav-source',
    'nav-evidence',
    'nav-review',
)


def test_copy_anchors_page_facts_and_keeps_layers_separate():
    fact = _fact()
    fact['drawdown'] = {'max_drawdown': -22.95, 'recover_days': 132, 'basis': '本地库日频净值'}
    fact['conclusion'].update({'total_count': 4, 'available_count': 4, 'satisfied': 3, 'label': '值得跟踪'})
    fact['review_conditions'] = {
        'upgrade': {'gaps': [{'key': 'alpha'}]},
        'downgrade': {'signals': [{'key': 'a'}, {'key': 'b'}]},
    }
    copy = build_report_copy(fact, _series())

    assert set(copy) == {'headings', 'summaries', 'readers'}
    for key in SECTIONS:
        assert copy['headings'][key].strip()
        assert copy['summaries'][key].strip()
    assert set(copy['readers']) >= {
        'return',
        'drawdown',
        'rolling',
        'annual',
        'beta',
        'quadrants',
        'excess_shape',
    }

    # 小结锚本页事实，给出判断边界而不是解释章节含义
    assert '-22.95%' in copy['summaries']['nav-drawdown']
    assert '132 天修复' in copy['summaries']['nav-drawdown']
    assert '单一样本不足以推断' in copy['summaries']['nav-drawdown']
    assert '4 条判据中 4 条可评估、3 条满足' in copy['summaries']['nav-verdict']
    assert '五项证据中' in copy['summaries']['nav-evidence']
    assert '升级还差 1 项、下调信号 2 项' in copy['summaries']['nav-review']

    # 读图层只讲口径与交互，不写判断；小结层不写读图操作
    for reader in copy['readers'].values():
        assert '持有体验' not in reader
        assert '单一样本' not in reader
        assert '不足以' not in reader
    for summary in copy['summaries'].values():
        assert '悬停' not in summary
        assert '点击表头' not in summary

    # 释义型导语与过期口径不得回潮
    blob = ' '.join(copy['summaries'].values())
    for stale in ('六项证据', '季报原文', '共同决定持有体验', '不承诺未来', '统计显著性只说明过去'):
        assert stale not in blob


def test_copy_degrades_cleanly_on_empty_bundle():
    copy = build_report_copy({}, {})
    assert set(copy['summaries']) == set(SECTIONS)
    assert all(copy['summaries'].values())
    assert all(copy['headings'].values())
    # 降级路径也不得把页头标题复述成小结
    assert copy['summaries']['nav-verdict'] != copy['headings']['nav-verdict']


def test_full_satisfaction_does_not_restate_count_and_reports_downgrade_rule():
    fact = _fact()
    fact['conclusion'].update(
        {'total_count': 4, 'available_count': 4, 'satisfied': 4, 'label': '值得跟踪'}
    )
    copy = build_report_copy(fact, _series())
    summary = copy['summaries']['nav-verdict']
    assert '4/4 满足' in summary
    assert '低于 3 条' in summary
    assert '4 条可评估' not in summary
