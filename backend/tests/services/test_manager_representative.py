# -*- coding: utf-8 -*-
"""代表作判据（#1864 · owner 2026-12-21 拍板的四条口径）。

钉住「写错了不会报错、只会显示成另一只基金」的四件事：

1. **权益类优先**：同时管股票型与债券型时给权益那只；全是债基才退到非权益档
   （债基经理也得有一格，不另列第二格）；
2. **共管偏好有阈值**：年化差 ≤ 3 个百分点时独立管理优先，超过则仍按年化——
   阈值是可执行的数字，不是「差不多」这种自定义函数；
3. **数据缺口不淘汰**：净值未覆盖 ⇒ 年化算不出（None）⇒ 仍参与候选、排在有年化之后，
   而不是把整格抹空；
4. **唯一判据**：``manager-profile`` / ``manager-holdings`` / 黑马候选共用同一份，
   同一经理不会算出两只不同的代表作。
"""

import pytest

from app.services.manager.representative_fund import (
    CO_MANAGED_GAP,
    MIN_REPRESENTATIVE_DAYS,
    pick_representative_fund,
    select_representative,
)


def _row(code, annualized=0.1, days=800, *, current=True, equity=True, co=False, classic=False):
    return {
        'fund_code': code,
        'fund_name': f'基金{code}',
        'annualized_return': annualized,
        'days_in_office': days,
        'is_current': current,
        'is_equity': equity,
        'is_co_managed': co,
        'is_classic': classic,
    }


class TestEquityFirst:
    def test_equity_fund_beats_higher_bond_fund(self):
        """股票型年化 8% vs 债券型 20%：给权益那只（owner 口径：权益优先于年化）。"""
        picked = select_representative([_row('000001', 0.20, equity=False), _row('000002', 0.08, equity=True)])
        assert picked['fund_code'] == '000002'

    def test_bond_only_manager_still_gets_one(self):
        """全是债基时退到非权益档——不整格空白，也不另列第二格。"""
        picked = select_representative(
            [_row('000001', 0.05, 900, equity=False), _row('000002', 0.04, 1200, equity=False)]
        )
        assert picked['fund_code'] == '000001'

    def test_unknown_type_counts_as_equity_tier(self):
        """类型未收录（is_equity=None）按权益档参与——不因缺类型把它降级。"""
        picked = select_representative(
            [
                {'fund_code': '000003', 'annualized_return': 0.06, 'days_in_office': 900, 'is_current': True},
                _row('000004', 0.20, equity=False),
            ]
        )
        assert picked['fund_code'] == '000003'


class TestCoManagedThreshold:
    def test_gap_within_threshold_prefers_solo(self):
        """年化差 1pp（≤3pp）时独立管理的优先。"""
        picked = select_representative([_row('000001', 0.121, co=False), _row('000002', 0.131, co=True)])
        assert picked['fund_code'] == '000001'
        assert picked['is_co_managed'] is False

    def test_gap_beyond_threshold_still_picks_higher_annualized(self):
        """年化差 10pp（>3pp）时仍按年化——共管偏好不该盖过真实业绩差。"""
        picked = select_representative([_row('000001', 0.10, co=False), _row('000002', 0.20, co=True)])
        assert picked['fund_code'] == '000002'

    def test_threshold_is_a_number_not_a_vibe(self):
        """阈值必须是常量数字（「差不多」「相仿」这种自定义函数迟早被改乱）。"""
        assert isinstance(CO_MANAGED_GAP, float)
        assert CO_MANAGED_GAP == pytest.approx(0.03)


class TestMissingDataNotEliminated:
    def test_none_annualized_still_eligible_but_ranks_after(self):
        """净值未覆盖 ⇒ 年化 None ⇒ 仍候选，但排在有年化的之后。"""
        picked = select_representative(
            [
                {'fund_code': '000001', 'annualized_return': None, 'days_in_office': 2000, 'is_current': True},
                _row('000002', 0.02),
            ]
        )
        assert picked['fund_code'] == '000002'

    def test_all_none_annualized_still_returns_a_pick(self):
        """全都没年化时不空手——任期更长者优先（可复现）。"""
        picked = select_representative(
            [
                {'fund_code': '000001', 'annualized_return': None, 'days_in_office': 1200, 'is_current': True},
                {'fund_code': '000002', 'annualized_return': None, 'days_in_office': 2000, 'is_current': True},
            ]
        )
        assert picked['fund_code'] == '000002'

    def test_short_tenure_and_not_current_are_excluded(self):
        """不足一年 / 已卸任 一律不候选——没有任何合格候选时返回 None（不硬凑）。"""
        rows = [
            _row('000001', 0.30, days=MIN_REPRESENTATIVE_DAYS - 1),
            _row('000002', 0.30, current=False),
        ]
        assert select_representative(rows) is None

    def test_negative_annualized_is_eligible_for_detail_page(self):
        """详情页如实展示：负年化也照样当代表作（只有黑马榜那套带正收益门槛）。"""
        picked = select_representative([_row('000001', -0.05, 1500)])
        assert picked['fund_code'] == '000001'
        assert picked['annualized_return'] == pytest.approx(-0.05)


class TestClassicOverride:
    def test_classic_flag_wins_over_ranking(self):
        """人工手标（is_classic）是「人给的答案」，不该被排序规则盖过。"""
        picked = select_representative([_row('000001', 0.30, 1500), _row('000002', 0.01, 500, classic=True)])
        assert picked['fund_code'] == '000002'
        assert picked['picked_by'] == 'classic'

    def test_basis_is_always_carried(self):
        """口径原文必须随值下发（`basis` 是前端问号悬停的唯一文案源）。"""
        picked = select_representative([_row('000001', 0.1)])
        assert picked['basis'] and '在任满 1 年' in picked['basis']


class TestBlackhorseShareSameJudgement:
    def test_pick_representative_fund_keeps_positive_return_gate(self):
        """黑马榜那套仍要求年化 > 0（榜的门槛），与详情页不同，别改成同一套。"""
        assert pick_representative_fund([_row('000001', -0.05, 1400)]) is None

    def test_blackhorse_pick_is_the_same_fund_as_selection(self):
        """同一批候选里，榜与详情页挑中的是同一只（否则界面上两个代表作打架）。"""
        rows = [_row('000001', 0.15, 900), _row('000002', 0.19, 1200)]
        assert pick_representative_fund(rows)['fund_code'] == select_representative(rows)['fund_code']
