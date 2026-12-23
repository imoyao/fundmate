# -*- coding: utf-8 -*-
"""改判条件面板（S5）：条件式改判，不替用户下注。"""

from app.services.manager import manager_review_conditions as rc


def _payload(tier='skip', satisfied=1, rules=None):
    rules = rules or [
        {
            'key': 'alpha_significance',
            'label': '选股超额显著',
            'criterion': 't ≥ 2',
            'observed': 't=0.94',
            'available': True,
            'passed': False,
            'reason': None,
        },
        {
            'key': 'regime_tailwind',
            'label': '当前风格环境顺风',
            'criterion': '胜率 ≥ 60%',
            'observed': '胜率 53%',
            'available': True,
            'passed': False,
            'reason': None,
        },
        {
            'key': 'size_not_overloaded',
            'label': '规模未过载',
            'criterion': '分位 < P80',
            'observed': '分位 48%',
            'available': True,
            'passed': True,
            'reason': None,
        },
        {
            'key': 'no_redemption_feedback',
            'label': '无赎回负反馈',
            'criterion': '净赎回 ≤ 20%',
            'observed': '净赎回 +21.2%',
            'available': True,
            'passed': False,
            'reason': None,
        },
    ]
    return {
        'conclusion': {
            'tier': tier,
            'label': {'skip': '暂不跟踪', 'observe': '观察', 'watch': '值得跟踪'}.get(tier),
            'satisfied': satisfied,
            'available_count': 4,
            'total_count': 4,
            'rules': rules,
        },
        'drawdown': {
            'anchor': {
                'threshold': -35.0,
                'first_date': '2024-03-11',
                'further_drawdown': -12.0,
                'occurrences': 1,
            }
        },
    }


class TestUpgradePath:
    def test_gaps_are_the_rules_not_yet_passed(self):
        p = rc.build_review_conditions(_payload())
        up = p['upgrade']
        assert up['target'] == 'observe'
        assert up['required_satisfied'] == 2
        assert up['current_satisfied'] == 1
        assert up['still_needed'] == 1
        assert {g['key'] for g in up['gaps']} == {
            'alpha_significance',
            'regime_tailwind',
            'no_redemption_feedback',
        }

    def test_watch_has_no_upgrade_path(self):
        p = rc.build_review_conditions(_payload(tier='watch', satisfied=4))
        assert p['upgrade']['target'] is None
        assert p['upgrade']['still_needed'] == 0

    def test_observe_upgrades_to_watch(self):
        p = rc.build_review_conditions(_payload(tier='observe', satisfied=2))
        assert p['upgrade']['target'] == 'watch'
        assert p['upgrade']['required_satisfied'] == 3


class TestDowngradeSignals:
    def test_signals_are_passed_rules_from_same_table(self):
        p = rc.build_review_conditions(_payload(tier='observe', satisfied=2))
        assert [s['key'] for s in p['downgrade']['signals']] == ['size_not_overloaded']
        assert p['downgrade']['target'] == 'skip'

    def test_skip_has_no_lower_tier(self):
        p = rc.build_review_conditions(_payload())
        assert p['downgrade']['target'] is None


class TestVocabularyAndAnchor:
    def test_no_trading_imperatives(self):
        banned = ('买入', '卖出', '加仓', '减仓', '建仓', '清仓')
        text = str(rc.build_review_conditions(_payload()))
        assert all(w not in text for w in banned)

    def test_single_occurrence_anchor_marked_as_case(self):
        p = rc.build_review_conditions(_payload())
        assert '样本仅 1 次' in p['anchor_note']
