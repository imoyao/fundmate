# -*- coding: utf-8 -*-
"""#1946 财报红旗纯函数：六类阈值边界 / 缺数记 unknown / 年报与最新期分工 / 不出评级。

合成 records 直接喂 ``build_financial_flags``（无 DB、无 HTTP）。
"""

from __future__ import annotations

from app.services.analytics.financial_flags import (
    GOODWILL_RATIO_HIGH_PCT,
    NCO_NP_BELOW,
    build_financial_flags,
    build_key_metrics,
)
from app.services.portfolio.portfolio_structure_checklist import (
    LEVEL_ALERT,
    LEVEL_OK,
    LEVEL_UNKNOWN,
    LEVEL_WATCH,
)


def _rec(
    report_date='2025-12-31',
    report_name='2025年报',
    *,
    is_annual=True,
    **over,
):
    base = {
        'report_date': report_date,
        'report_name': report_name,
        'is_annual': is_annual,
    }
    base.update(over)
    return base


def _by_key(flags):
    return {i['key']: i for i in flags['items']}


def test_empty_records_is_unavailable_not_clean_slate():
    out = build_financial_flags([])
    assert out['available'] is False
    assert out['reason']
    assert out['items'] == []
    # 「没数据」不能表现成「没有红旗」——counts 全 0 但 available=false
    assert out['counts'] == {LEVEL_ALERT: 0, LEVEL_WATCH: 0, LEVEL_OK: 0, LEVEL_UNKNOWN: 0}


def test_ocf_negative_requires_two_consecutive_years():
    two_bad = [
        _rec('2025-12-31', operate_cash_flow=-1e8, net_profit=5e8),
        _rec('2024-12-31', operate_cash_flow=-2e8, net_profit=5e8),
    ]
    item = _by_key(build_financial_flags(two_bad))['ocf_negative']
    assert item['level'] == LEVEL_ALERT

    one_bad = [
        _rec('2025-12-31', operate_cash_flow=-1e8, net_profit=5e8),
        _rec('2024-12-31', operate_cash_flow=2e8, net_profit=5e8),
    ]
    assert _by_key(build_financial_flags(one_bad))['ocf_negative']['level'] == LEVEL_OK


def test_ocf_negative_unknown_when_annual_sample_missing():
    only_interim = [_rec('2026-06-30', '2026中报', is_annual=False, operate_cash_flow=-1e8, net_profit=1e8)]
    item = _by_key(build_financial_flags(only_interim))['ocf_negative']
    # 只有中报：年报样本不足 → unknown（不是 ok）
    assert item['level'] == LEVEL_UNKNOWN
    assert '年报样本不足' in item['reason']


def test_nco_np_diverge_boundary_and_non_positive_profit():
    below = [_rec(operate_cash_flow=0.4e8, net_profit=1e8)]
    item = _by_key(build_financial_flags(below))['nco_np_diverge']
    assert item['level'] == LEVEL_ALERT
    assert item['value_text'] == '0.40'

    # 正好 = 阈值不算背离（严格小于）
    at = [_rec(operate_cash_flow=NCO_NP_BELOW * 1e8, net_profit=1e8)]
    assert _by_key(build_financial_flags(at))['nco_np_diverge']['level'] == LEVEL_OK

    # 亏损时净现比不作背离判据
    loss = [_rec(operate_cash_flow=-0.4e8, net_profit=-1e8)]
    assert _by_key(build_financial_flags(loss))['nco_np_diverge']['level'] == LEVEL_UNKNOWN


def test_deducted_loss_uses_latest_period_not_annual():
    records = [
        _rec('2026-09-30', '2026三季报', is_annual=False, deducted_net_profit=-1e8, net_profit=2e8),
        _rec('2025-12-31', deducted_net_profit=1e8, net_profit=2e8),
    ]
    item = _by_key(build_financial_flags(records))['deducted_loss']
    assert item['level'] == LEVEL_ALERT
    assert item['report_date'] == '2026-09-30'


def test_goodwill_ratio_threshold_and_missing_fields():
    high = [_rec(goodwill=40e8, parent_equity=100e8)]
    item = _by_key(build_financial_flags(high))['goodwill_ratio']
    assert item['level'] == LEVEL_ALERT
    assert item['value_text'] == '40.00%'

    ok = [_rec(goodwill=GOODWILL_RATIO_HIGH_PCT * 1e8 / 100, parent_equity=100e8)]
    assert _by_key(build_financial_flags(ok))['goodwill_ratio']['level'] == LEVEL_OK

    # 商誉字段完全没有（列缺失）+ 有净资产 ⇒ 视为没有商誉，判 ok 而不是 unknown
    no_goodwill_col = [_rec(parent_equity=100e8)]
    assert _by_key(build_financial_flags(no_goodwill_col))['goodwill_ratio']['level'] == LEVEL_OK

    no_equity = [_rec(goodwill=1e8)]
    assert _by_key(build_financial_flags(no_equity))['goodwill_ratio']['level'] == LEVEL_UNKNOWN


def test_growth_gap_flags_watch_when_ar_or_inventory_outpaces_revenue():
    watch = [
        _rec(
            '2026-09-30',
            '2026三季报',
            is_annual=False,
            revenue_yoy_pct=10.0,
            accounts_receivable_yoy_pct=45.0,
            inventory_yoy_pct=12.0,
        )
    ]
    item = _by_key(build_financial_flags(watch))['growth_gap']
    assert item['level'] == LEVEL_WATCH

    ok = [
        _rec(
            '2026-09-30',
            '2026三季报',
            is_annual=False,
            revenue_yoy_pct=10.0,
            accounts_receivable_yoy_pct=15.0,
            inventory_yoy_pct=5.0,
        )
    ]
    assert _by_key(build_financial_flags(ok))['growth_gap']['level'] == LEVEL_OK


def test_growth_gap_bank_without_inventory_fields_is_unknown():
    bank = [_rec('2026-09-30', '2026三季报', is_annual=False, revenue_yoy_pct=10.0)]
    item = _by_key(build_financial_flags(bank))['growth_gap']
    # 银行没有应收/存货增速字段 → unknown 而不是 ok
    assert item['level'] == LEVEL_UNKNOWN
    assert '缺失' in item['reason']


def test_audit_opinion_standard_vs_nonstandard_vs_missing():
    std = [_rec(audit_opinion='标准无保留意见')]
    assert _by_key(build_financial_flags(std))['audit_opinion']['level'] == LEVEL_OK

    non_std = [_rec(audit_opinion='保留意见')]
    assert _by_key(build_financial_flags(non_std))['audit_opinion']['level'] == LEVEL_ALERT

    # 只有季报（无审计意见）→ unknown
    interim = [_rec('2026-09-30', '2026三季报', is_annual=False)]
    assert _by_key(build_financial_flags(interim))['audit_opinion']['level'] == LEVEL_UNKNOWN


def test_no_score_or_grade_fields_emitted():
    out = build_financial_flags([_rec(net_profit=1e8, operate_cash_flow=1e8)])
    assert 'score' not in out and 'grade' not in out
    for item in out['items']:
        assert 'score' not in item and 'deduction' not in item
    assert out['disclaimer'] == '客观参考，非投资建议'


def test_key_metrics_uses_annual_for_cash_flow_and_latest_for_roe():
    records = [
        _rec('2026-09-30', '2026三季报', is_annual=False, roe_pct=12.3, revenue_yoy_pct=8.0, gross_margin_pct=None),
        _rec('2025-12-31', operate_cash_flow=3e8, capex=1e8, net_profit=2e8, roe_pct=9.9),
    ]
    flags = build_financial_flags(records)
    metrics = flags['key_metrics']
    assert metrics['roe']['value'] == 12.3
    assert metrics['roe']['report_date'] == '2026-09-30'
    assert metrics['free_cash_flow']['value'] == 2e8
    assert metrics['free_cash_flow']['report_date'] == '2025-12-31'
    assert metrics['nco_np']['value'] == 1.5
    # 缺数字段 → available=false + value=None，不补 0
    assert metrics['gross_margin']['available'] is False
    assert metrics['gross_margin']['value'] is None


def test_key_metrics_without_annual_reports_are_unavailable():
    records = [_rec('2026-09-30', '2026三季报', is_annual=False, roe_pct=5.0)]
    metrics = build_key_metrics(records, [])
    assert metrics['roe']['available'] is True
    assert metrics['free_cash_flow']['available'] is False
    assert metrics['nco_np']['available'] is False
