# -*- coding: utf-8 -*-
"""结论层（`manager_conclusion`）判据。

最贵的一条：**「没有数据」不等于「不满足」**。

四条判据里两条要等 P1 采集。若把「未接入」算成不满足，任何经理的满足数都会
被压到 ≤2，结论永远停在「观察」或「暂不跟踪」——而用户会把它读成「这位经理不行」，
实际上是「我们还没接这个数据」。所以 `satisfied` 只数 `available=True and passed=True`。
"""

import pytest

from app.services.manager import manager_conclusion as mc


def _payload(alpha_ok=True, regime_ok=True, regime_available=True, alpha_available=True):
    return {
        'attribution': {
            'available': alpha_available,
            'alpha_annual': 12.0 if alpha_ok else 3.0,
            'alpha_t': 3.2 if alpha_ok else 0.9,
            **({} if alpha_available else {'reason': '因子腿不完整'}),
        },
        'quadrants': {
            'available': regime_available,
            'current_key': 'growth_small',
            'cells': [
                {
                    'key': 'growth_small',
                    'label': '成长 + 小盘',
                    'months': 9,
                    'mean_excess': 3.64,
                    'win_rate': 78.0 if regime_ok else 40.0,
                }
            ],
            **({} if regime_available else {'reason': '因子腿不完整'}),
        },
    }


class TestRuleAvailability:
    def test_missing_data_is_not_a_failure(self):
        """未接入的两条必须是 `available=False` + `passed=None`，**不是** False。

        `passed=False` 会被读成「他规模过载了 / 他在被赎回」——那是负面证据，
        而我们其实只是没数据。
        """
        result = mc.build_conclusion(_payload())
        rules = {r['key']: r for r in result.rules}
        for key in (mc.RULE_SIZE, mc.RULE_REDEEM):
            assert rules[key]['available'] is False
            assert rules[key]['passed'] is None
            assert rules[key]['reason'], '缺数据必须说明原因，否则用户以为他在骗人'
        assert result.available_count == 2
        assert result.total_count == 4

    def test_satisfied_counts_only_available_and_passed(self):
        result = mc.build_conclusion(_payload(alpha_ok=True, regime_ok=True))
        assert result.satisfied == 2  # 两条未接入的不加分
        # 只评估 2 条 ⇒ 最多到「观察」，不会因为"看起来都对"而升到「值得跟踪」
        assert result.tier == mc.TIER_OBSERVE

    def test_coverage_note_states_the_gap(self):
        result = mc.build_conclusion(_payload())
        assert '4 条判据中 2 条可评估' in result.coverage_note
        assert '待数据接入' in result.coverage_note


class TestTiers:
    def test_two_of_two_gives_observe_not_watch(self):
        """两条可评估且都满足 → 观察，不是「值得跟踪」。

        「值得跟踪」要求 ≥3 条满足，而可评估上限只有 2 —— 这个天花板是刻意的：
        证据不足时给高结论，等于把缺口藏进结论里。
        """
        assert mc.build_conclusion(_payload(True, True)).tier == mc.TIER_OBSERVE

    def test_one_failure_caps_at_skip(self):
        result = mc.build_conclusion(_payload(alpha_ok=False, regime_ok=True))
        assert result.satisfied == 1
        assert result.tier == mc.TIER_SKIP

    def test_no_available_rules_returns_no_tier(self):
        result = mc.build_conclusion(
            _payload(alpha_available=False, regime_available=False)
        )
        assert result.tier is None
        assert result.label is None
        assert '不足' in result.summary

    def test_summary_points_at_the_tightest_constraint(self):
        result = mc.build_conclusion(_payload(alpha_ok=False, regime_ok=True))
        assert '选股超额显著未满足' in result.summary
        assert 't=0.90' in result.summary


class TestVocabulary:
    def test_no_trading_imperatives(self):
        """结论词表里不许出现买卖动作词——那是投资建议，不是跟踪强度。"""
        banned = ('买入', '卖出', '加仓', '减仓', '建仓', '清仓')
        for tier in (mc.TIER_WATCH, mc.TIER_OBSERVE, mc.TIER_SKIP):
            label = mc.TIER_LABELS[tier]
            assert all(word not in label for word in banned)
        payload = _payload()
        text = mc.build_conclusion(payload).summary
        assert all(word not in text for word in banned)


class TestRegimeRule:
    def test_judges_his_record_in_current_regime_not_market_goodness(self):
        """判的是「他擅长当下这个环境吗」，不是「当下环境好不好」。

        环境好坏是市场问题，跟评经理无关——混淆会让结论变成市场择时。
        """
        result = mc.build_conclusion(_payload(alpha_ok=False, regime_ok=False))
        rule = {r['key']: r for r in result.rules}[mc.RULE_REGIME]
        assert rule['available'] is True
        assert rule['passed'] is False
        assert '胜率 40%' in rule['observed']

    def test_missing_current_cell_is_unavailable(self):
        payload = _payload()
        payload['quadrants']['current_key'] = 'value_large'  # cells 里没有
        rule = {r['key']: r for r in mc.build_conclusion(payload).rules}[mc.RULE_REGIME]
        assert rule['available'] is False
        assert '没有可比较的历史月份' in rule['reason']


class TestThresholdDrift:
    def test_thresholds_are_documented_constants(self):
        """阈值集中在一处、且是定稿值——散落会让口径漂移无人察觉。"""
        assert mc.ALPHA_T_THRESHOLD == 2.0
        assert mc.QUADRANT_WIN_RATE_THRESHOLD == 60.0
        assert mc.SIZE_PERCENTILE_THRESHOLD == 80.0
        assert mc.REDEEM_RATIO_THRESHOLD == 20.0


class TestLabelPolarity:
    def test_regime_label_matches_pass_condition(self):
        """标签必须与**通过条件**同极性。

        通过条件 = 当前象限胜率 ≥60% = 「当下环境是他擅长的」。若标签写成
        「当前风格环境不顺风」，就会出现「✓ 当前风格环境不顺风」这种自相矛盾的渲染——
        用户读到的语义正好反了。
        """
        assert '顺风' in mc.RULE_LABELS[mc.RULE_REGIME]
        assert '不顺风' not in mc.RULE_LABELS[mc.RULE_REGIME]
