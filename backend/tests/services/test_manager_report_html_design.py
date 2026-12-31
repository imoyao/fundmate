# -*- coding: utf-8 -*-
"""单文件报告对齐 IMA design.md 的交互与组件（#4167）。"""

import re

from app.services.manager import manager_report_html
from app.services.manager import manager_report_html_components as comp
from app.services.manager.manager_report_copy import build_report_copy
from tests.services.test_manager_narrative import FINGERPRINT, _payload
from tests.services.test_manager_report_html import _fact, _series


def test_design_ia_and_dual_mode_navigation():
    html_text = manager_report_html.render_manager_report_html(_fact(), _series(), _payload())
    # 四段式 IA + 七页五件套（#4177 新增证据核对页），与 Vue 在线页同一页签编号
    assert [cid for cid, _ in manager_report_html.TOC] == [
        'nav-verdict',
        'nav-return',
        'nav-drawdown',
        'nav-timing',
        'nav-source',
        'nav-evidence',
        'nav-review',
    ]
    assert manager_report_html.PARTS['nav-verdict'] == '结论'
    assert manager_report_html.PARTS['nav-source'] == '数据'
    assert manager_report_html.PARTS['nav-evidence'] == '数据'
    assert manager_report_html.PARTS['nav-review'] == '附录'
    assert 'data-mode="paged"' in html_text
    assert 'data-mode="scroll"' in html_text
    assert 'data-go="nav-review"' in html_text
    assert 'class="pager"' in html_text
    assert 'ArrowRight' in html_text
    assert 'history.replaceState' in html_text
    # 打印时强制展开全部章节
    assert 'body.mode-paged section.is-paged-off{display:none}' in html_text
    assert 'body.mode-paged section.is-paged-off{display:block}' in html_text


def test_design_components_and_highlight():
    html_text = manager_report_html.render_manager_report_html(_fact(), _series(), _payload())
    verdict = html_text.split('<section id="nav-return"')[0]
    appendix = html_text.split('<section id="nav-review"')[-1]
    assert '<mark class="hl">' in html_text
    assert 'class="gloss"' in appendix  # 名词卡只在附录出现一次
    assert 'class="gloss"' not in verdict
    assert 'class="grid g4"' in verdict  # 四张核心 KPI
    assert 'class="grid g6"' not in html_text  # 不再叠加第二套六卡
    assert 'class="acard"' in verdict  # 判据与实测卡
    assert 'id="chart-omap"' not in verdict  # 观点地图下沉超额来源页
    assert 'id="chart-omap"' in html_text.split('<section id="nav-source"')[1].split('<section id="nav-evidence"')[0]
    assert 'class="src">来源：' in html_text  # 逐图来源
    assert 'class="mini"' in html_text  # 逐图读图卡
    assert 'data-sortable' in html_text  # 表格排序
    assert 'data-row-key' in html_text  # 行-图高亮
    assert 'data-window="3y"' in html_text
    assert 'data-window="1y"' in html_text
    assert 'echarts.connect' in html_text
    assert 'axisPointer' in html_text
    assert '口径与局限' in appendix
    assert '核心判断' in verdict
    assert '我的思路' not in html_text
    assert '关键数字' not in html_text
    assert '为什么不多配' not in html_text
    assert '跌破该判据的阈值即重新复核' not in html_text


def test_no_internal_fields_or_engineering_diagnostics_in_html():
    fact = _fact()
    fact['peer_quantiles'] = {
        'coverage': 'unavailable',
        'available': False,
        'basis': '同类 = 同 funds.fund_type_id；收益/回撤/波动取 fund_risk_metrics(basis=acc_nav)',
        'reason': '该基金未分类（fund_type_id 为空），无法建立同类池',
    }
    fact['product_matrix'] = {
        'coverage': 'available',
        'available': True,
        'basis': 'P6-2 事实层 · 在管基金矩阵',
        'unavailable_reason': '股票仓位无源；机构占比无持有人结构数据；年化费率三项未齐全',
        'rows': [{'fund_code': '008261', 'reason': '股票仓位无源；经理自持区间未披露'}],
    }
    html_text = manager_report_html.render_manager_report_html(fact, _series(), _payload())
    for leaked in (
        'fund_type_id',
        'fund_risk_metrics',
        'basis=acc_nav',
        'P0 事实层',
        'P6-2 事实层',
        '股票仓位无源',
        '年化费率三项未齐全',
        'no_stint_record',
    ):
        assert leaked not in html_text
    assert '按基金类型分组，累计净值口径' in html_text
    assert '未披露项保持为空' in html_text


def test_highlight_text_only_marks_first_conclusion_sentence():
    text = '数据来源：本地库日频净值。累计净值跑赢基准 3.2 个百分点，统计显著。起点 = 1。'
    out = comp.highlight_text(text)
    assert out.count('<mark class="hl">') == 1
    assert '<mark class="hl">累计净值跑赢基准 3.2 个百分点，统计显著。</mark>' in out
    assert '<script>' not in comp.highlight_text('<script>alert(1)</script>跑赢基准')


def test_page_mini_is_after_body_and_matches_single_source():
    """小结是正文之后的判断收口，且在线页与单文件 HTML 共用同一来源。"""
    fact, series = _fact(), _series()
    html_text = manager_report_html.render_manager_report_html(fact, series, _payload())
    copy = build_report_copy(fact, series)
    for cid, _ in manager_report_html.TOC:
        start = html_text.index(f'<section id="{cid}"')
        end = html_text.index('</section>', start)
        section = html_text[start:end]
        # 图表卡读图 .mini 也在正文内，页级小结是最后一个 .mini（位于 pager 之前）
        page_mini = section.rfind('class="mini"')
        assert page_mini > section.index('<h2>')
        assert page_mini < section.index('class="pager"')
        plain = re.sub(r'<[^>]+>', '', section)
        assert plain.count(copy['summaries'][cid]) == 1
        assert copy['headings'][cid] in plain


def test_embedded_data_only_contains_public_view_fields():
    html_text = manager_report_html.render_manager_report_html(_fact(), _series(), _payload())
    match = re.search(r'<script id="__MANAGER_REPORT_DATA__" type="application/json">(.*?)</script>', html_text)
    assert match is not None
    embedded = __import__('json').loads(match.group(1))
    assert set(embedded['fact'].keys()) == {'quadrants'}
    assert embedded['fact_fingerprint'] == FINGERPRINT
    assert 'representative_products' not in match.group(1)
