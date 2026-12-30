# -*- coding: utf-8 -*-
"""P4 证据核对页渲染（#4177）：五维度可核对呈现与缺失语义；言行一致不在深度报告渲染。"""

import json
import re

from app.services.manager import manager_report_html
from tests.services.test_manager_narrative import _payload
from tests.services.test_manager_report_html import _fact, _series


def _evidence_fact():
    return dict(
        _fact(),
        holdings_detail={
            'fund_code': '110011',
            'coverage': 'available',
            'available': True,
            'basis_note': '前十大按占净值比降序；行业为最新报告期分类披露',
            'holdings': {
                'period': '2026Q3',
                'report_date': '2026-09-30',
                'stock_count': 10,
                'top10_ratio': 55.2,
                'top_holdings': [
                    {'rank': 1, 'stock_code': '600519', 'stock_name': '贵州茅台', 'ratio_in_nv': 9.8},
                    {'rank': 2, 'stock_code': '000858', 'stock_name': '五粮液', 'ratio_in_nv': 8.1},
                ],
            },
            'industry': {
                'available': True,
                'report_period': '2026Q3',
                'scheme': 'csrc',
                'scheme_label': '证监会门类',
                'cr3': 60.1,
                'cr5': 78.2,
                'hhi': 0.18,
                'items': [
                    {'industry_name': '制造业', 'ratio_in_nv': 52.3},
                    {'industry_name': '信息传输', 'ratio_in_nv': 8.4},
                ],
            },
            'overlap': {
                'available': True,
                'prev_period': '2026Q2',
                'latest_period': '2026Q3',
                'overlap_count': 8,
                'latest_count': 10,
                'prev_count': 10,
                'overlap_ratio': 80.0,
            },
            'benchmark_deviation': {
                'available': True,
                'weighted_excess_pct': 1.23,
                'covered': 6,
                'total': 10,
            },
            'reason': None,
        },
        scale_capacity={
            'fund_code': '110011',
            'coverage': 'available',
            'available': True,
            'basis_note': '规模与份额取季报期末值（亿元/亿份）',
            'latest_period': '2026-09-30',
            'latest_net_assets_yi': 88.1234,
            'growth': {'qoq_pct': 5.2, 'yoy_pct': 60.3},
            'series': [
                {'report_date': '2026-06-30', 'net_assets_yi': 83.8, 'total_shares_yi': 40.1, 'qoq_growth_pct': 2.1},
                {
                    'report_date': '2026-09-30',
                    'net_assets_yi': 88.1234,
                    'total_shares_yi': 41.2,
                    'qoq_growth_pct': 5.15,
                },
            ],
            'capacity_signals': [
                {
                    'key': 'rapid_growth',
                    'label': '规模快速膨胀',
                    'observed': 60.3,
                    'threshold': 50.0,
                    'triggered': True,
                    'reason': None,
                }
            ],
            'reason': None,
        },
        holder_structure={
            'coverage': 'unavailable',
            'available': False,
            'institution_ratio': None,
            'retail_ratio': None,
            'manager_holding_ratio': None,
            'employee_holding_ratio': None,
            'reason': '本地无持有人结构数据源（半年报/年报均未采集）',
            'basis': '字段口径为占基金总份额比例；数据源未接入，不得用估算或 0 回填',
        },
        profit_fees={
            'coverage': 'partial',
            'available': True,
            'period_profit': None,
            'realized_profit': None,
            'statement_reason': '本地无基金定期报告财务数据（本期利润等均未采集）',
            'fees': {
                'available': True,
                'complete': True,
                'management_fee_pct': 1.2,
                'custody_fee_pct': 0.2,
                'sales_service_fee_pct': 0.0,
                'total_operating_fee_pct': 1.4,
                'reason': None,
            },
            'basis': '利润与费用金额为定期报告口径；本块仅能给费率快照',
        },
        peer_quantiles={
            'fund_code': '110011',
            'coverage': 'available',
            'available': True,
            'peer_definition': {'fund_type_name': '混合型', 'basis': 'acc_nav'},
            'metrics': {
                'annual_return': {'available': True, 'value': 12.3, 'percentile': 72.5, 'pool_size': 200},
                'max_drawdown': {'available': True, 'value': -18.4, 'percentile': 41.0, 'pool_size': 200},
                'annual_volatility': {'available': True, 'value': 15.2, 'percentile': 55.0, 'pool_size': 200},
                'size': {'available': True, 'value': 88.1234, 'percentile': 81.0, 'pool_size': 150},
            },
            'basis': '同类 = 同 funds.fund_type_id；分位为升序位置',
        },
        evidence_anchors={
            'coverage': 'available',
            'available': True,
            'basis_note': '摘录自季报原文的可定位引句',
            'source': {
                'report_date': '2026-09-30',
                'report_type': '季报',
                'fund_name': '示例基金',
                'data_source': 'seefundgo',
                'title_note': '上游快照只提供报告期与报告类型，未提供公告标题',
            },
            'anchors': [
                {
                    'industry': '食品饮料',
                    'quote': '本基金继续持有优质白酒龙头<script>alert(1)</script>',
                    'quote_matched': True,
                }
            ],
            'reason': None,
        },
    )


def test_evidence_section_renders_five_dimensions_without_say_do():
    html_text = manager_report_html.render_manager_report_html(_evidence_fact(), _series(), _payload())
    assert 'id="nav-evidence"' in html_text
    assert 'data-go="nav-evidence"' in html_text
    assert '① 持仓明细与行业集中度' in html_text
    assert '② 规模路径与容量' in html_text
    assert '③ 持有人结构' in html_text
    assert '④ 财务利润与费用' in html_text
    assert '⑤ 同类参照系分位' in html_text
    # 言行一致归基金详情页展示，深度报告不渲染对应两张卡
    assert '⑥ 季报原文证据锚点' not in html_text
    assert '⑩ 言行一致性判定表' not in html_text
    assert '五项证据中' in html_text
    # 具体数值与读图卡 / 来源行
    assert '贵州茅台' in html_text
    assert 'CR3 60.10%' in html_text
    assert '88.1234' in html_text
    assert '规模快速膨胀' in html_text
    assert '72.50%' in html_text
    assert '引句已定位' not in html_text
    assert 'class="mini"' in html_text
    assert 'class="src">来源：' in html_text
    assert 'class="cov is-avail"' in html_text
    assert 'class="cov is-part"' in html_text
    assert 'class="cov is-none"' in html_text


def test_missing_evidence_never_fills_zero_or_estimates():
    fact = _evidence_fact()
    fact['holder_structure']['reason'] = '本地无持有人结构数据源（半年报/年报均未采集）'
    html_text = manager_report_html.render_manager_report_html(fact, _series())
    assert '本地无持有人结构数据源（半年报/年报均未采集）' in html_text
    assert '不以 0 或估算值回填' in html_text
    assert '机构占比 / 个人占比 / 经理自持 / 内部员工持有：均为空' in html_text
    # 利润类字段缺源，只给费率快照
    assert '本期利润 / 已实现收益 / 公允价值变动 / 交易费用率' in html_text
    assert '费率快照' in html_text


def test_evidence_text_is_escaped_and_embedded_contract_unchanged():
    fact = _evidence_fact()
    # 言行一致已移出深度报告展示层，XSS 探针改挂在仍渲染的持有人结构缺失原因上
    fact['holder_structure']['reason'] = '本地无数据源<script>alert(1)</script>'
    html_text = manager_report_html.render_manager_report_html(fact, _series(), _payload(), audience='private')
    assert '<script>alert(1)</script>' not in html_text
    assert '&lt;script&gt;alert(1)&lt;/script&gt;' in html_text
    match = re.search(r'<script id="__MANAGER_REPORT_DATA__" type="application/json">(.*?)</script>', html_text)
    assert match is not None
    embedded = json.loads(match.group(1))
    assert set(embedded['fact'].keys()) == {'quadrants'}
    assert 'holdings_detail' not in match.group(1)
