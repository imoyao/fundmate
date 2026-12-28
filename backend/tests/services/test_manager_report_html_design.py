# -*- coding: utf-8 -*-
"""单文件报告对齐 IMA design.md 的交互与组件（#4167）。"""

import re

from app.services.manager import manager_report_html
from app.services.manager import manager_report_html_components as comp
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
    assert '<mark class="hl">' in html_text
    assert 'class="gloss"' in html_text  # 名词卡
    assert 'class="grid g6"' in html_text  # 关键数字一览
    assert '<svg viewBox="0 0 160 34"' in html_text  # sparkline 只画形状
    assert 'class="acard"' in html_text  # 分项判断卡片
    assert 'id="chart-omap"' in html_text  # 观点地图
    assert 'class="src">来源：' in html_text  # 逐图来源
    assert 'class="mini"' in html_text  # 逐图读图卡
    assert 'data-sortable' in html_text  # 表格排序
    assert 'data-row-key' in html_text  # 行-图高亮
    assert 'data-window="3y"' in html_text
    assert 'data-window="1y"' in html_text
    assert 'echarts.connect' in html_text
    assert 'axisPointer' in html_text
    assert '方法、名词与局限' in html_text


def test_highlight_text_only_marks_first_conclusion_sentence():
    text = '数据来源：本地库日频净值。累计净值跑赢基准 3.2 个百分点，统计显著。起点 = 1。'
    out = comp.highlight_text(text)
    assert out.count('<mark class="hl">') == 1
    assert '<mark class="hl">累计净值跑赢基准 3.2 个百分点，统计显著。</mark>' in out
    assert '<script>' not in comp.highlight_text('<script>alert(1)</script>跑赢基准')


def test_embedded_data_only_contains_public_view_fields():
    html_text = manager_report_html.render_manager_report_html(_fact(), _series(), _payload())
    match = re.search(r'<script id="__MANAGER_REPORT_DATA__" type="application/json">(.*?)</script>', html_text)
    assert match is not None
    embedded = __import__('json').loads(match.group(1))
    assert set(embedded['fact'].keys()) == {'quadrants'}
    assert embedded['fact_fingerprint'] == FINGERPRINT
    assert 'representative_products' not in match.group(1)
