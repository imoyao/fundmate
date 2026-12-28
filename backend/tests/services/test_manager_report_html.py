# -*- coding: utf-8 -*-
"""单文件经理深度报告 HTML 渲染器（#4154，设计稿 §4 / §9.4 / §9.5）。"""

import json
import re

import pytest

from app.services.manager import manager_report_html
from tests.services.test_manager_narrative import BUNDLE, FINGERPRINT, _payload

MGR_CODE = 'abcdef123456'


def _series():
    return {
        'available': True,
        'subject_fund': '110011',
        'benchmark': {'code': '000300', 'label': '沪深300'},
        'nav': [['2024-01-02', 1.0], ['2024-01-03', 1.1234], ['2024-01-04', 1.2]],
        'bench': [['2024-01-02', 1.0], ['2024-01-03', 1.01], ['2024-01-04', 1.02]],
        'drawdown': [['2024-01-02', 0.0], ['2024-01-03', -3.5]],
        'rolling_excess': [['2024-01-03', 2.1]],
        'annual': [{'year': 2024, 'fund': 20.0, 'bench': 2.0, 'excess': 18.0, 'days': 240, 'partial': False}],
        'points': {'dropped': 1},
        'basis': '累计净值（分红不制造假跌幅）；比较基准取当前方案的市场基准',
    }


def _fact():
    return dict(BUNDLE, fact_fingerprint=FINGERPRINT, name='梁辰', company='易方达')


def test_single_file_zero_external_links_and_print_styles():
    html_text = manager_report_html.render_manager_report_html(_fact(), _series(), _payload())
    # 零外链：无外链脚本/样式/字体/图片
    assert not re.search(r'<link\b|<script[^>]+src=|@import|url\(\s*https?://', html_text, re.I)
    assert 'echarts.init' in html_text
    assert "renderer: 'svg'" in html_text
    assert '__preparePrint' in html_text
    assert 'beforeprint' in html_text
    # 打印样式四件套
    assert '@media print' in html_text
    assert 'print-color-adjust:exact' in html_text
    assert 'break-inside:avoid' in html_text
    assert '@page' in html_text
    assert 'counter(page)' in html_text
    for section_id, _ in manager_report_html.TOC:
        assert f'id="{section_id}"' in html_text
    # 图表容器必须带 chart 高度类且不得出现重复 class 属性（曾导致回撤图高度塌陷）
    for chart_id in ('chart-nav', 'chart-drawdown', 'chart-rolling', 'chart-annual'):
        match = re.search(rf'<div [^>]*id="{chart_id}"[^>]*>', html_text)
        assert match is not None
        assert 'class="chart' in match.group(0)
        assert match.group(0).count('class=') == 1


def test_numbers_come_from_fact_bundle_and_series():
    fact = _fact()
    series = _series()
    html_text = manager_report_html.render_manager_report_html(fact, series)
    assert fact['conclusion']['summary'] in html_text
    assert '1.20' in html_text  # nav 末值，纯展示格式化
    assert '+1.02' in html_text or '1.02' in html_text  # 基准按本基金交易日对齐
    assert '2024' in html_text
    assert '20.00%' in html_text
    assert '已剔除 1 个' in html_text
    data_match = re.search(r'<script id="__MANAGER_REPORT_DATA__" type="application/json">(.*?)</script>', html_text)
    assert data_match is not None
    embedded = json.loads(data_match.group(1))
    assert embedded['series']['nav'] == series['nav']
    assert embedded['series']['bench'] == series['bench']
    assert embedded['fact_fingerprint'] == FINGERPRINT


def test_public_audience_strips_representative_products():
    narrative = _payload()
    picks = narrative.get('representative_products') or {}
    by_direction = picks.get('by_direction') or []
    assert by_direction  # 夹具本身含私人决策卡内容
    secret_code = by_direction[0]['primary']['fund_code']
    html_text = manager_report_html.render_manager_report_html(_fact(), _series(), narrative, audience='public')
    assert 'AI 解释 · 待核对' in html_text
    assert narrative['thesis']['text'] in html_text
    assert narrative['verdict']['manager_ability']['text'] in html_text
    assert f'主推 {secret_code}' not in html_text
    assert '按仓位定位的代表产品' not in html_text
    with pytest.raises(ValueError):
        manager_report_html.render_manager_report_html(_fact(), _series(), audience='unknown')


def test_fund_mentions_show_name_code_and_new_tab_detail_link():
    """设计稿 §9.6 / §9.8：报告里提到的基金要同时给出名称与编码，名称内链详情页新标签页打开。"""
    fact = _fact()
    fact['fund_names'] = {'005827': '测试基金', '008261': '备选基金'}
    html_text = manager_report_html.render_manager_report_html(fact, _series())
    expected = (
        '<a href="https://duoduobei.com/fund/005827" target="_blank" rel="noopener noreferrer">测试基金</a>（005827）'
    )
    assert expected in html_text

    private_html = manager_report_html.render_manager_report_html(fact, _series(), _payload(), audience='private')
    assert expected in private_html
    assert (
        '<a href="https://duoduobei.com/fund/008261" target="_blank" rel="noopener noreferrer">备选基金</a>（008261）'
    ) in private_html


def test_style_reference_copy_is_plain_language():
    html_text = manager_report_html.render_manager_report_html(_fact(), _series())
    assert '大盘成长减大盘价值' not in html_text
    assert '判断偏成长还是偏价值' in html_text


def test_html_escaping_prevents_injection():
    fact = _fact()
    fact['name'] = '<script>alert(1)</script>'
    html_text = manager_report_html.render_manager_report_html(fact, _series())
    assert '<script>alert(1)</script>' not in html_text
    assert '&lt;script&gt;alert(1)&lt;/script&gt;' in html_text


def test_no_narrative_renders_facts_only():
    html_text = manager_report_html.render_manager_report_html(_fact(), _series(), None)
    assert _fact()['conclusion']['summary'] in html_text
    assert 'AI 解释 · 待核对' not in html_text


def test_build_document_reuses_quota_and_narrative_cache(monkeypatch):
    calls = []

    def fake_with_quota(user_db, market_db, family_id, mgr_code, refresh=False, legs=None):
        calls.append(('facts', family_id, mgr_code, legs, refresh))
        return _fact()

    def fake_series(market_db, mgr_code, legs=None):
        calls.append(('series', mgr_code, legs))
        return _series()

    def fake_cached(market_db, mgr_code, legs, fact_fingerprint, prompt_version):
        calls.append(('narrative', mgr_code, legs, fact_fingerprint, prompt_version))
        return type('Row', (), {'payload_json': _payload()})()

    monkeypatch.setattr(manager_report_html.manager_deep_quota, 'build_with_quota', fake_with_quota)
    monkeypatch.setattr(manager_report_html.manager_report, 'build_report_series', fake_series)
    monkeypatch.setattr(manager_report_html.manager_narrative_generate, 'get_cached_narrative', fake_cached)

    html_text = manager_report_html.build_manager_report_html_document(object(), object(), 7, MGR_CODE, legs='default')
    assert html_text is not None
    assert 'echarts.init' in html_text
    assert calls == [
        ('facts', 7, MGR_CODE, 'default', False),
        ('series', MGR_CODE, 'default'),
        ('narrative', MGR_CODE, 'default', FINGERPRINT, manager_report_html.manager_narrative.PROMPT_VERSION),
    ]

    # 经理不存在 → None；私人决策卡未开放 → 拒绝
    monkeypatch.setattr(manager_report_html.manager_deep_quota, 'build_with_quota', lambda *a, **k: None)
    assert manager_report_html.build_manager_report_html_document(object(), object(), 7, MGR_CODE) is None
    with pytest.raises(ValueError):
        manager_report_html.build_manager_report_html_document(object(), object(), 7, MGR_CODE, audience='private')
