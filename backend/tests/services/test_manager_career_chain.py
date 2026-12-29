# -*- coding: utf-8 -*-
"""职业生涯收益链纯函数测试（#4197）：跨公司串联 / 断点 / 无净值段 / A/C 份额 / 基准。"""

from datetime import date

import pytest

from app.services.manager.manager_career_chain import (
    BENCHMARK_CODE,
    REASON_NO_FUND,
    REASON_NO_NAV,
    build_career_chain,
    is_equity_fund,
    merge_share_class_nav,
    select_stint_representative,
    slice_chain_window,
)

D = date


def _stint(key, company, start, end=None, *, current=False):
    return {
        'stint_key': key,
        'company_id': 1 if company == '易方达基金' else 2,
        'company_name': company,
        'org_type': 'public_fund',
        'start_date': start,
        'end_date': end,
        'is_current': current,
    }


def _fund_row(code, name='某基金', ftype='混合型-偏股', start=None, end=None):
    return {
        'fund_code': code,
        'fund_name': name,
        'fund_type': ftype,
        'start_date': start,
        'end_date': end,
        'is_current': end is None,
    }


def _points(pairs):
    return [(D(*d), v) for d, v in pairs]


# ---------------------------------------------------------------------------
# 1. 跨公司串联（段内几何连乘 + 段间 gap 水平 + 公司边界）
# ---------------------------------------------------------------------------


def test_cross_company_chain_links_geometrically_and_marks_gap():
    stints = [
        _stint('A', '易方达基金', D(2020, 1, 1), D(2020, 12, 31)),
        _stint('B', '博时基金', D(2021, 1, 1), D(2021, 12, 31)),
    ]
    rows = {
        'A': [_fund_row('000001', start=D(2020, 1, 1), end=D(2020, 12, 31))],
        'B': [_fund_row('000085', start=D(2021, 1, 1), end=D(2021, 12, 31))],
    }
    navs = {
        '000001': _points([((2020, 1, 1), 1.0), ((2020, 1, 2), 1.1), ((2020, 1, 3), 1.21)]),
        '000085': _points([((2021, 1, 1), 2.0), ((2021, 1, 4), 1.8)]),
    }
    bench = _points([((2020, 1, 1), 1000.0), ((2021, 1, 4), 1200.0)])

    out = build_career_chain(stints, rows, navs, bench, today=D(2026, 12, 29))

    assert [s['stint_key'] for s in out['segments']] == ['A', 'B']
    seg_a, seg_b = out['segments']
    assert seg_a['available'] is True and seg_a['return_pct'] == pytest.approx(0.21)
    assert seg_b['available'] is True and seg_b['return_pct'] == pytest.approx(-0.1)
    assert seg_b['start_level'] == pytest.approx(1.21)
    assert seg_b['end_level'] == pytest.approx(1.089)

    # 日历空档（2020-01-03 → 2021-01-01）走水平线 + gap 灰带，不插值
    gap = next(g for g in out['gaps'] if g['kind'] == 'gap')
    assert (gap['start'], gap['end']) == ('2020-01-03', '2021-01-01')
    assert gap['level'] == pytest.approx(1.21)
    chain_by_date = {p['date']: p['value'] for p in out['chain']}
    assert chain_by_date['2020-01-03'] == pytest.approx(1.21)
    assert chain_by_date['2021-01-01'] == pytest.approx(1.21)
    assert chain_by_date['2021-01-04'] == pytest.approx(1.089)

    # 公司边界 + 色带
    assert out['breakpoints'] == [{'date': '2021-01-01', 'kind': 'company_boundary', 'company_name': '博时基金'}]
    assert [b['company_name'] for b in out['company_bands']] == ['易方达基金', '博时基金']

    # 基准只认 885001.WI 且按链首归一
    assert out['benchmark_code'] == BENCHMARK_CODE
    assert out['benchmark']['available'] is True
    assert [(p['date'], p['value']) for p in out['benchmark']['points']] == [
        ('2020-01-01', 1.0),
        ('2021-01-04', pytest.approx(1.2)),
    ]


# ---------------------------------------------------------------------------
# 2. 无公开净值段显式留空（公转私 / 无净值覆盖），不插值
# ---------------------------------------------------------------------------


def test_no_public_nav_segment_is_explicitly_unavailable():
    stints = [
        _stint('A', '易方达基金', D(2020, 1, 1), D(2020, 12, 31)),
        _stint('B', '博时基金', D(2021, 1, 1), D(2021, 12, 31)),
    ]
    rows = {
        'A': [_fund_row('000001', start=D(2020, 1, 1), end=D(2020, 12, 31))],
        # B 有代表作候选，但无任何净值
        'B': [_fund_row('000085', start=D(2021, 1, 1), end=D(2021, 12, 31))],
    }
    navs = {'000001': _points([((2020, 1, 1), 1.0), ((2020, 1, 3), 1.21)])}

    out = build_career_chain(stints, rows, navs, [], today=D(2026, 12, 29))
    seg_b = out['segments'][1]
    assert seg_b['available'] is False
    assert seg_b['reason'] == REASON_NO_NAV
    assert seg_b['points'] == []
    assert seg_b['return_pct'] is None

    unavail = next(g for g in out['gaps'] if g['kind'] == 'unavailable')
    assert unavail['reason'] == REASON_NO_NAV
    assert unavail['level'] == pytest.approx(1.21)
    # 无净值段不出假点：链末水平停在段首水平
    assert out['chain'][-1]['value'] == pytest.approx(1.21)
    assert any(bp['kind'] == REASON_NO_NAV for bp in out['breakpoints'])
    assert out['benchmark']['available'] is False


def test_segment_without_fund_history_reports_no_fund():
    stints = [_stint('A', '易方达基金', D(2020, 1, 1), None, current=True)]
    out = build_career_chain(stints, {'A': []}, {}, [], today=D(2026, 12, 29))
    seg = out['segments'][0]
    assert seg['available'] is False and seg['reason'] == REASON_NO_FUND
    assert out['chain'] == [] and out['start'] is None and out['end'] is None


# ---------------------------------------------------------------------------
# 3. A/C 份额合并与代表作选取
# ---------------------------------------------------------------------------


def test_merge_share_class_nav_fills_missing_days_with_sibling():
    """A/C 份额合并按各自日收益拼接，不把绝对净值水平差当成涨跌。"""
    navs = {
        '000001': _points([((2020, 1, 1), 1.0), ((2020, 1, 2), 1.1)]),
        '000002': _points([((2020, 1, 1), 1.5), ((2020, 1, 3), 1.21)]),
    }
    merged = merge_share_class_nav('000001', ['000002'], navs)
    # 1/2 用主码 +10% → 1.10；1/3 用兄弟自身日收益 1.21/1.5 - 1 → 1.10 * (1.21/1.5)
    assert merged[0] == (D(2020, 1, 1), 1.0)
    assert merged[1] == (D(2020, 1, 2), pytest.approx(1.1))
    assert merged[2] == (D(2020, 1, 3), pytest.approx(1.1 * 1.21 / 1.5))


def test_merge_share_class_nav_different_levels_never_inject_fake_jump():
    """A/C 累计净值绝对水平不同但同日收益率一致时，合并后不得出现水平差跳变。"""
    navs = {
        '000001': _points([((2020, 1, 1), 1.0), ((2020, 1, 2), 1.1)]),
        '000002': _points([((2020, 1, 1), 3.0), ((2020, 1, 3), 3.3)]),
    }
    merged = dict(merge_share_class_nav('000001', ['000002'], navs))
    assert merged[D(2020, 1, 2)] == pytest.approx(1.1)
    assert merged[D(2020, 1, 3)] == pytest.approx(1.21)


def test_overlapping_stints_apply_incremental_return_only():
    """跳槽交接期两段重叠时，链日期必须单调且重叠期收益不重复计入。"""
    stints = [
        _stint('A', '易方达基金', D(2020, 1, 1), D(2020, 6, 30)),
        _stint('B', '博时基金', D(2020, 6, 1), D(2020, 12, 31)),
    ]
    rows = {
        'A': [_fund_row('000001', start=D(2020, 1, 1), end=D(2020, 6, 30))],
        'B': [_fund_row('000085', start=D(2020, 6, 1), end=D(2020, 12, 31))],
    }
    navs = {
        '000001': _points([((2020, 1, 1), 1.0), ((2020, 6, 1), 1.2), ((2020, 6, 30), 1.5)]),
        '000085': _points([((2020, 6, 1), 1.0), ((2020, 6, 30), 1.1), ((2020, 12, 31), 1.21)]),
    }
    out = build_career_chain(stints, rows, navs, _points([((2020, 1, 1), 100.0)]), today=D(2026, 12, 29))
    dates = [p['date'] for p in out['chain']]
    assert dates == sorted(dates), '链日期不得倒退'
    assert out['chain'][-1]['value'] == pytest.approx(1.5 * 1.1), '仅计入 B 段 6/30→12/31 的增量'


def test_select_representative_collapses_share_classes_and_orders():
    stint = _stint('A', '易方达基金', D(2020, 1, 1), D(2020, 12, 31))
    rows = [
        _fund_row('000002', ftype='股票型', start=D(2020, 1, 1), end=D(2020, 12, 31)),
        _fund_row('000001', ftype='股票型', start=D(2020, 1, 1), end=D(2020, 12, 31)),
    ]
    groups = {'000001': ['000002'], '000002': ['000001']}
    picked = select_stint_representative(rows, stint, share_groups=groups, today=D(2026, 12, 29))
    assert picked is not None
    assert picked['fund_code'] == '000001', '同覆盖同类型按基金码升序'
    assert picked['sibling_codes'] == ['000002']


def test_representative_order_coverage_then_equity_then_annualized():
    stint = _stint('A', '易方达基金', D(2020, 1, 1), D(2020, 12, 31))
    today = D(2026, 12, 29)
    # 覆盖最久优先：债基覆盖 365 天 > 权益只覆盖 200 天
    rows = [
        _fund_row('000001', ftype='股票型', start=D(2020, 6, 1), end=D(2020, 12, 31)),
        _fund_row('000002', ftype='债券型', start=D(2020, 1, 1), end=D(2020, 12, 31)),
    ]
    assert select_stint_representative(rows, stint, today=today)['fund_code'] == '000002'

    # 覆盖率相同 → 权益优先
    rows = [
        _fund_row('000001', ftype='债券型', start=D(2020, 1, 1), end=D(2020, 12, 31)),
        _fund_row('000002', ftype='股票型', start=D(2020, 1, 1), end=D(2020, 12, 31)),
    ]
    assert select_stint_representative(rows, stint, today=today)['fund_code'] == '000002'

    # 同覆盖同权益 → 任期年化高者
    rows = [
        {**_fund_row('000001', start=D(2020, 1, 1), end=D(2020, 12, 31)), 'annualized_return': 0.05},
        {**_fund_row('000002', start=D(2020, 1, 1), end=D(2020, 12, 31)), 'annualized_return': 0.12},
    ]
    assert select_stint_representative(rows, stint, today=today)['fund_code'] == '000002'
    # 都无年化 → 基金码升序
    rows = [
        _fund_row('000002', start=D(2020, 1, 1), end=D(2020, 12, 31)),
        _fund_row('000001', start=D(2020, 1, 1), end=D(2020, 12, 31)),
    ]
    assert select_stint_representative(rows, stint, today=today)['fund_code'] == '000001'


def test_is_equity_fund_classification():
    assert is_equity_fund('股票型') is True
    assert is_equity_fund('混合型-偏股') is True
    assert is_equity_fund('QDII') is True
    assert is_equity_fund('') is True
    assert is_equity_fund('债券型-长债') is False
    assert is_equity_fund('货币型') is False
    assert is_equity_fund('固收+') is False


# ---------------------------------------------------------------------------
# 4. 三档窗口切片（PR-2 消费；这里钉住归一语义）
# ---------------------------------------------------------------------------


def test_slice_chain_window_rebases_and_rejects_unknown():
    chain = [
        {'date': '2019-01-02', 'value': 1.0},
        {'date': '2020-01-02', 'value': 1.2},
        {'date': '2024-01-02', 'value': 2.0},
        {'date': '2026-01-02', 'value': 2.4},
    ]
    today = D(2026, 12, 29)
    three = slice_chain_window(chain, window='3y', today=today)
    assert [p['date'] for p in three] == ['2024-01-02', '2026-01-02']
    assert three[0]['value'] == 1.0 and three[1]['value'] == 1.2

    five = slice_chain_window(chain, window='5y', today=today)
    assert five[0]['date'] == '2024-01-02'  # 2021-12-29 之后仅剩这两点

    full = slice_chain_window(chain, window='all', today=today)
    assert full == chain
    assert slice_chain_window([], window='3y', today=today) == []

    with pytest.raises(ValueError):
        slice_chain_window(chain, window='10y', today=today)
