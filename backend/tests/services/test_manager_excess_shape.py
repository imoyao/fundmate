# -*- coding: utf-8 -*-
"""超额形态诊断与持有人收益差额判据（2026-12-30，不依赖新数据源）。"""

from datetime import date

from app.services.manager.manager_evidence_deep import build_fund_return_caliber
from app.services.manager.manager_excess_shape import build_excess_shape

MONTH_DAYS = 10
# 7 个完整月：基金月收益 / 基准月收益，超额（百分点）=[12,10,8,5,3,2,-2]
FUND_MONTHLY = [0.22, 0.18, 0.15, 0.10, 0.08, 0.06, -0.02]
BENCH_MONTHLY = [0.10, 0.08, 0.07, 0.05, 0.05, 0.04, 0.00]


def _monthly_series(values):
    out = {}
    for i, monthly in enumerate(values):
        daily = (1.0 + monthly) ** (1.0 / MONTH_DAYS) - 1.0
        for day in range(1, MONTH_DAYS + 1):
            out[date(2025, 1 + i, day)] = daily
    return out


def test_excess_shape_concentration_capture_and_drawdown():
    block = build_excess_shape(_monthly_series(FUND_MONTHLY), _monthly_series(BENCH_MONTHLY))
    assert block['available'] is True and block['coverage'] == 'available'
    assert block['sample_months'] == 7
    assert [r['excess_pct'] for r in block['monthly']] == [12.0, 10.0, 8.0, 5.0, 3.0, 2.0, -2.0]
    # 前 5 大正超额月 = 12+10+8+5+3 = 38，全部正超额 = 40 ⇒ 95%
    assert block['top5_share_pct'] == 95.0
    assert block['positive_months'] == 6 and block['negative_months'] == 1
    assert block['monthly_excess_std_pct'] is not None
    assert block['excess_max_drawdown_pct'] is not None and block['excess_max_drawdown_pct'] < 0
    # 基准 6 个上涨月、0 个下跌月 ⇒ down_capture 不给值，不填 0
    assert block['up_capture_pct'] is not None
    assert block['down_capture_pct'] is None


def test_excess_shape_sensitive_to_benchmark_change():
    """基准改一个月，集中度必须跟着变（防止写死或只读基金序列的假绿）。"""
    bench = list(BENCH_MONTHLY)
    bench[0] = 0.20  # 首月超额由 12pp 降到 2pp
    changed = build_excess_shape(_monthly_series(FUND_MONTHLY), _monthly_series(bench))
    assert changed['top5_share_pct'] != 95.0
    assert changed['monthly'][0]['excess_pct'] == 2.0


def test_excess_shape_short_sample_fail_closed():
    short = _monthly_series(FUND_MONTHLY[:3])
    block = build_excess_shape(short, short)
    assert block['available'] is False and block['coverage'] == 'unavailable'
    assert block['top5_share_pct'] is None
    assert '不足' in block['reason']


def test_holder_return_gap_and_interpretation():
    """同报告期两口径差额 = 资金加权 − 时间加权（百分点），不臆测现金流时点。"""
    fact = {
        'holder_structure': {'profitable_investor_ratio': 0.6},
        'profit_fees': {
            'period': '2026-06-30',
            'weighted_avg_nav_profit_rate': 8.25,
            'nav_growth_rate': 12.0,
            'scale_decomposition': None,
        },
    }
    card = build_fund_return_caliber(fact)
    assert card['holder_return_gap_pp'] == -3.75
    assert '拖累' in card['holder_return_gap_interpretation']

    fact['profit_fees']['weighted_avg_nav_profit_rate'] = 13.0
    assert build_fund_return_caliber(fact)['holder_return_gap_pp'] == 1.0
    assert '改善' in build_fund_return_caliber(fact)['holder_return_gap_interpretation']

    fact['profit_fees']['nav_growth_rate'] = None
    assert build_fund_return_caliber(fact)['holder_return_gap_pp'] is None


def test_html_renders_excess_shape_and_holder_gap():
    """单文件 HTML 与 Vue 同步渲染新结论，不做全文字串假绿。"""
    from app.services.manager.manager_report_html_evidence_deep import render_fund_return_caliber
    from app.services.manager.manager_report_html_excess_shape import render_excess_shape_block

    shape = build_excess_shape(_monthly_series(FUND_MONTHLY), _monthly_series(BENCH_MONTHLY))
    html = render_excess_shape_block({'excess_shape': shape})
    assert '最好 5 个月贡献占比' in html and '95.00%' in html
    assert '样本不足时不给集中度结论' not in html

    card = build_fund_return_caliber(
        {
            'holder_structure': {},
            'profit_fees': {
                'period': '2026-06-30',
                'weighted_avg_nav_profit_rate': 8.25,
                'nav_growth_rate': 12.0,
            },
        }
    )
    html2 = render_fund_return_caliber({'fund_return_caliber': card})
    assert '-3.75 个百分点' in html2 and '拖累了持有人体验' in html2
