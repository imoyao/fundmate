# -*- coding: utf-8 -*-
"""服务端确定性渲染单文件经理深度报告（#4154 / #4167，设计稿 §4 / §9.4 / §9.5）。

一份 HTML 三处消费：导出下载、浏览器打印派生 PDF、离线双击即看。与 Vue 在线页
**共享同一事实层与判断层数据**，但不序列化 Vue DOM（设计稿 §4.2）：

- 数字全部来自 `manager-deep-analysis` fact bundle 与 `manager-series` 序列，
  渲染器不做任何二次计算（涨红跌绿，与系统约定一致）；
- 组件与交互对齐 IMA `design.md`（#4167）：结论 → 分析 → 数据 → 附录四段式 IA、
  分页浏览 / 连续滚动双模式、逐图 `.src` 与 `.mini`、名词卡、关键数字 sparkline、
  分项判断卡、观点地图、只读高亮、表格排序与行-图高亮；
- ECharts 与样式全内联，零外链；
- 判断层仅渲染 QC 通过的叙事，公开态以 `strip_for_audience` 为唯一裁剪出口；
- `@media print` 由同一 HTML 派生静态定稿 PDF，打印时强制展开全部章节。
"""

from __future__ import annotations

import json
from typing import Any, Dict, Optional

from app.services.manager import (
    manager_deep_quota,
    manager_narrative,
    manager_narrative_generate,
    manager_report,
)
from app.services.manager.manager_report_html_assets import (
    REPORT_CSS,
    REPORT_SCRIPT,
    load_echarts_source,
)
from app.services.manager.manager_report_html_components import (
    _e,
    _fmt,
    _pct,
    highlight_text,
    render_annual_table,
    render_appendix,
    render_beta_table,
    render_glossary,
    render_judgement_cards,
    render_key_numbers,
    render_mini_box,
    render_opinion_map,
    render_page,
    render_quadrants,
    render_review_list,
)
from app.services.manager.manager_report_html_evidence import render_evidence_section
from app.services.manager.manager_report_html_excess_shape import render_excess_shape_block

NARRATIVE_LABEL = 'AI 解释 · 待核对'
#: 站点详情页基址：单文件报告下载后离线打开，相对路径会指到本地文件系统，必须走绝对地址
SITE_BASE = 'https://duoduobei.com'
TOC = [
    ('nav-verdict', '综合结论'),
    ('nav-return', '收益'),
    ('nav-drawdown', '回撤'),
    ('nav-timing', '超额时机'),
    ('nav-source', '超额来源'),
    ('nav-evidence', '证据核对'),
    ('nav-review', '复核与附录'),
]
PARTS = {
    'nav-verdict': '结论',
    'nav-return': '分析',
    'nav-drawdown': '分析',
    'nav-timing': '分析',
    'nav-source': '数据',
    'nav-evidence': '数据',
    'nav-review': '附录',
}


def _json_block(payload: Dict[str, Any]) -> str:
    """内嵌 JSON，转义闭合标签防注入。"""
    raw = json.dumps(payload, ensure_ascii=False, separators=(',', ':'))
    return raw.replace('</', '<\\/')


def _fund_ref(code: Any, name: Any = None) -> str:
    """基金引用统一渲染：名称（编码）或仅编码，名称可点开新标签页进详情页。

    需求来自设计稿 §9.6 / §9.8「提到的基金要名称 + 编码，名称内链新标签页打开」；
    没有名称时退回编码仍可点击，不显示「—」占位。
    """
    code_text = '' if code is None else str(code).strip()
    name_text = '' if name is None else str(name).strip()
    if not code_text:
        return _e(name_text or '—')
    label = name_text or code_text
    url = f'{SITE_BASE}/fund/{code_text}'
    link = '<a href="' + _e(url) + '" target="_blank" rel="noopener noreferrer">' + _e(label) + '</a>'
    return link + (f'（{_e(code_text)}）' if name_text else '')


def _representative_products_block(picks: Dict[str, Any], fund_names: Optional[Dict[str, str]]) -> str:
    """渲染按仓位定位的代表产品；基金统一走 `_fund_ref`（名称 + 编码 + 详情页新标签页链接）。"""
    by_direction = picks.get('by_direction') or []
    if not by_direction:
        return ''
    names = fund_names or {}
    parts = ['<h3>按仓位定位的代表产品</h3>']
    for item in by_direction:
        primary = item.get('primary') or {}
        parts.append(
            '<div class="panel"><p><b>主推</b> '
            + _fund_ref(primary.get('fund_code'), names.get(primary.get('fund_code')))
            + '：'
            + _e(primary.get('reason'))
            + '</p>'
        )
        backup = item.get('backup')
        if backup:
            parts.append(
                '<p><b>备选</b> '
                + _fund_ref(backup.get('fund_code'), names.get(backup.get('fund_code')))
                + '：'
                + _e(backup.get('reason'))
                + '</p>'
            )
        parts.append('</div>')
    excluded = picks.get('excluded') or []
    if excluded:
        parts.append(
            '<p>未纳入：'
            + '；'.join(
                _fund_ref(x.get('fund_code'), names.get(x.get('fund_code'))) + '：' + _e(x.get('reason'))
                for x in excluded
            )
            + '</p>'
        )
    return ''.join(parts)


def _as_dict(value: Any) -> Dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _pair_panel(label: str, block: Any) -> str:
    """一段带标题的判断块（v2 骨架）；空块不占位。"""
    text = _as_dict(block).get('text')
    if not text:
        return ''
    return f'<div class="panel"><p><b>{_e(label)}</b></p><p>{_e(text)}</p></div>'


def _skeleton_dimensions(narrative: Dict[str, Any]) -> str:
    dims = narrative.get('dimension_judgements') or []
    if not dims:
        return ''
    panels = ['<h3>分项判断</h3>']
    for item in dims:
        scale = manager_narrative.SCALE_LABELS.get(item.get('scale'), item.get('scale') or '')
        panels.append(
            '<div class="panel"><p><b>'
            + _e(item.get('label'))
            + '</b> <span class="cap">'
            + _e(scale)
            + '</span></p>'
            + '<p>为什么配：'
            + _e(_as_dict(item.get('why_include')).get('text'))
            + '</p>'
            + '<p>为什么不多配：'
            + _e(_as_dict(item.get('why_limit')).get('text'))
            + '</p>'
            + '<p>何时调整：'
            + _e(_as_dict(item.get('when_adjust')).get('text'))
            + '</p></div>'
        )
    return ''.join(panels)


def _skeleton_conditions(narrative: Dict[str, Any]) -> str:
    conds = narrative.get('falsifiable_conditions') or []
    if not conds:
        return ''
    panels = ['<h3>何时改判</h3>']
    for item in conds:
        panels.append(
            '<div class="panel"><p>触发：' + _e(item.get('condition')) + '</p>'
            '<p>作废：' + _e(item.get('invalidates')) + '</p></div>'
        )
    return ''.join(panels)


def _skeleton_numbers(narrative: Dict[str, Any]) -> str:
    numbers = narrative.get('key_numbers') or []
    if not numbers:
        return ''
    items = ''.join(f'<li>{_e(n.get("label"))}：{_e(n.get("value"))}</li>' for n in numbers)
    return '<h3>关键数字</h3><ul>' + items + '</ul>'


def _skeleton_caveats(narrative: Dict[str, Any]) -> str:
    caveats = narrative.get('caveats') or []
    if not caveats:
        return ''
    return '<ul>' + ''.join(f'<li>{_e(c)}</li>' for c in caveats) + '</ul>'


def _narrative_skeleton(narrative: Dict[str, Any], fund_names: Optional[Dict[str, str]] = None) -> str:
    """渲染契约 v2 七段结论骨架（#4166）。数字/文本均转义，不做二次加工。"""
    verdict = _as_dict(narrative.get('verdict'))
    approach = _as_dict(narrative.get('approach'))
    expectation = _as_dict(narrative.get('expectation'))
    picks = _as_dict(narrative.get('representative_products'))
    products = _representative_products_block(picks, fund_names) if picks else ''
    parts = [
        _pair_panel('我的思路', narrative.get('thesis')),
        _pair_panel('经理能力层', verdict.get('manager_ability')),
        _pair_panel('当下买点层', verdict.get('entry_timing')),
        _pair_panel('总判断', verdict.get('overall')),
        _pair_panel('首选方向', approach.get('primary_direction')),
        _pair_panel('节奏', approach.get('rhythm')),
        _pair_panel('收益区间', expectation.get('return_range')),
        _pair_panel('风险区间', expectation.get('risk_range')),
        _skeleton_dimensions(narrative),
        _skeleton_conditions(narrative),
        _skeleton_numbers(narrative),
        products,
        _skeleton_caveats(narrative),
    ]
    return ''.join(parts)


def _narrative_block(
    narrative: Optional[Dict[str, Any]],
    section_id: Optional[str] = None,
    fund_names: Optional[Dict[str, str]] = None,
) -> str:
    """渲染 LM 解释段；无叙事或无对应小节时不占位。"""
    if not narrative:
        return ''
    if section_id:
        text = next(
            (item.get('text') for item in narrative.get('sections') or [] if item.get('id') == section_id),
            None,
        )
        if not text:
            return ''
        return (
            '<div class="narrative"><span class="badge">'
            + _e(NARRATIVE_LABEL)
            + '</span><p>'
            + highlight_text(text)
            + '</p></div>'
        )
    return (
        f'<div class="narrative"><span class="badge">{_e(NARRATIVE_LABEL)}</span>'
        + _narrative_skeleton(narrative, fund_names)
        + '</div>'
    )


def _edge_values(
    fact: Dict[str, Any], series: Dict[str, Any]
) -> tuple[Optional[float], Optional[float], Optional[float]]:
    """只做展示口径的末值读取，返回 (累计净值, 基准净值, 差值百分点)。"""
    nav = series.get('nav') or []
    if not nav:
        return None, None, None
    nav_end = nav[-1][1]
    bench_end = dict(series.get('bench') or []).get(nav[-1][0])
    diff = None if nav_end is None or bench_end is None else (nav_end - bench_end) * 100
    return nav_end, bench_end, diff


def _section_verdict(fact: Dict[str, Any], series: Dict[str, Any], narrative: Optional[Dict[str, Any]]) -> str:
    conclusion = fact.get('conclusion') or {}
    _, _, diff = _edge_values(fact, series)
    body = (
        render_key_numbers(fact, series)
        + '<div class="verdict"><p class="stamp">'
        + _e(conclusion.get('label') or conclusion.get('tier') or '—')
        + '</p><p>'
        + _e(conclusion.get('summary') or '—')
        + '</p></div>'
        + render_glossary()
        + render_judgement_cards(fact, narrative)
        + render_opinion_map(
            '本地库风格象限统计；' + _e((fact.get('quadrants') or {}).get('basis')),
            '均值必须与胜率一起看，少数月份大赚会把均值拉正；悬停气泡联动分项判断卡片。',
        )
        + _narrative_block(narrative, fund_names=fact.get('fund_names') or {})
        + (
            '<p class="cap">' + _e(series.get('reason')) + '</p>'
            if series.get('available') is False and series.get('reason')
            else ''
        )
    )
    mini = conclusion.get('summary') or (
        '任职以来相对基准' + ('跑赢' if (diff or 0) >= 0 else '跑输') + '，结论以事实层为准。'
    )
    return render_page(
        'nav-verdict',
        '01 · 结论',
        '综合结论',
        mini,
        body,
        '',
        'nav-return',
    )


def _section_return(fact: Dict[str, Any], series: Dict[str, Any], narrative: Optional[Dict[str, Any]]) -> str:
    _, _, diff = _edge_values(fact, series)
    mini = (
        '任职以来' + ('跑赢' if diff >= 0 else '跑输') + '基准 ' + _fmt(abs(diff), 2) + ' 个百分点；可切换时间窗口。'
        if diff is not None
        else '末日基准数据不足，不补 0；可切换时间窗口核对共同交易日。'
    )
    body = render_mini_box(
        '累计净值 vs 比较基准',
        '起点 = 1；只算共同交易日，停牌日不补 0',
        '本地库日频净值；' + _e((series.get('benchmark') or {}).get('label') or '—') + '；' + _e(series.get('basis')),
        mini,
        '<div class="panel"><div id="chart-nav" class="chart tall"></div></div>',
        windows=True,
    ) + _narrative_block(narrative, 'return', fund_names=fact.get('fund_names') or {})
    return render_page(
        'nav-return',
        '02 · 分析',
        '收益',
        '看累计净值相对比较基准的表现，切换窗口核对不同区间是否一致。',
        body,
        'nav-verdict',
        'nav-drawdown',
    )


def _section_drawdown(fact: Dict[str, Any], series: Dict[str, Any], narrative: Optional[Dict[str, Any]]) -> str:
    drawdown = fact.get('drawdown') or {}
    recover = drawdown.get('recover_days')
    body = render_mini_box(
        '回撤深度与修复',
        '从历史高点向下的跌幅面积',
        '本地库日频净值；' + _e(drawdown.get('basis')),
        '最深处 '
        + _pct(drawdown.get('max_drawdown'), 2)
        + '，'
        + ('至今未修复' if recover is None else f'{recover} 天修复')
        + '。',
        '<div class="panel"><div id="chart-drawdown" class="chart short"></div></div>',
        windows=True,
    ) + _narrative_block(narrative, 'drawdown', fund_names=fact.get('fund_names') or {})
    return render_page(
        'nav-drawdown',
        '03 · 分析',
        '回撤',
        '最难受的时候要忍多少；回撤与净值图共享十字准线，方便对照时点。',
        body,
        'nav-return',
        'nav-timing',
    )


def _section_timing(fact: Dict[str, Any], series: Dict[str, Any], narrative: Optional[Dict[str, Any]]) -> str:
    annual = series.get('annual') or []
    positive = sum(1 for row in annual if (row.get('excess') or 0) > 0)
    body = (
        render_mini_box(
            '滚动 252 个交易日累计超额',
            '复利后相减，不是日均 × 天数',
            '本地库日频净值与基准；本报告计算',
            '滚动一年超额区间跨 0 时，与运气无法区分，不能只看末值。',
            '<div class="panel"><div id="chart-rolling" class="chart short"></div></div>',
        )
        + render_mini_box(
            '分年度收益与超额',
            '点击表头排序；悬停行高亮图中对应年度',
            '本地库年度收益；不完整年度已标注',
            f'{len(annual)} 个年度样本，超额为正的年份 {positive} 个。',
            '<div class="panel"><div id="chart-annual" class="chart"></div></div>' + render_annual_table(series),
        )
        + render_excess_shape_block(fact)
        + _narrative_block(narrative, 'timing', fund_names=fact.get('fund_names') or {})
    )
    return render_page(
        'nav-timing',
        '04 · 分析',
        '超额时机',
        '超额集中在哪一段、是否跨年度稳定；表格与柱图联动核对。',
        body,
        'nav-drawdown',
        'nav-source',
    )


def _section_source(fact: Dict[str, Any], series: Dict[str, Any], narrative: Optional[Dict[str, Any]]) -> str:
    attribution = fact.get('attribution') or {}
    alpha_t = attribution.get('alpha_t')
    try:
        significant = alpha_t is not None and float(alpha_t) >= 2
    except (TypeError, ValueError):
        significant = False
    body = (
        render_mini_box(
            '因子暴露 β 与 t 值',
            '年化 α 扣除了市场、成长价值、大小盘三种风格',
            '本地库因子回归；' + _e(attribution.get('basis')),
            '年化 α '
            + _pct(attribution.get('alpha_annual'), 2, True)
            + '（t = '
            + _fmt(alpha_t, 2)
            + '），统计'
            + ('显著' if significant else '不显著，与运气无法区分')
            + '。',
            render_beta_table(fact),
        )
        + render_mini_box(
            '风格象限：月均超额与胜率',
            '均值必须与胜率一起看，少数月份大赚会把均值拉正',
            '本地库风格象限统计；' + _e((fact.get('quadrants') or {}).get('basis')),
            '格子内为月均超额，结合胜率判断稳定性；悬停格子联动表格与观点地图。',
            render_quadrants(fact),
        )
        + _narrative_block(narrative, 'source', fund_names=fact.get('fund_names') or {})
    )
    return render_page(
        'nav-source',
        '05 · 数据',
        '超额来源',
        '年化 α '
        + _pct(attribution.get('alpha_annual'), 2, True)
        + '，t = '
        + _fmt(alpha_t, 2)
        + '；扣因子后的历史超额仍须看样本与胜率。',
        body,
        'nav-timing',
        'nav-evidence',
    )


def _section_evidence(fact: Dict[str, Any], series: Dict[str, Any], narrative: Optional[Dict[str, Any]]) -> str:
    """P4 证据核对页：六维度可核对事实与缺失原因，纯展示不重算。"""
    return render_page(
        'nav-evidence',
        '06 · 数据',
        '证据核对',
        '持仓、规模、持有人、费用、同类分位与季报原文，逐项标明可核对程度与缺失原因。',
        render_evidence_section(fact),
        'nav-source',
        'nav-review',
    )


def _section_review(fact: Dict[str, Any], series: Dict[str, Any], narrative: Optional[Dict[str, Any]]) -> str:
    return render_page(
        'nav-review',
        '07 · 附录',
        '复核与附录',
        '复核条件不是免责声明，是「他失灵时你会先看到什么」。',
        '<div class="panel">'
        + render_review_list(fact)
        + '</div>'
        + render_appendix(fact)
        + _narrative_block(narrative, 'review', fund_names=fact.get('fund_names') or {}),
        'nav-evidence',
        '',
    )


def _render_sections(
    fact_bundle: Dict[str, Any],
    series: Dict[str, Any],
    safe_narrative: Optional[Dict[str, Any]],
) -> str:
    return ''.join(
        [
            _section_verdict(fact_bundle, series, safe_narrative),
            _section_return(fact_bundle, series, safe_narrative),
            _section_drawdown(fact_bundle, series, safe_narrative),
            _section_timing(fact_bundle, series, safe_narrative),
            _section_source(fact_bundle, series, safe_narrative),
            _section_evidence(fact_bundle, series, safe_narrative),
            _section_review(fact_bundle, series, safe_narrative),
        ]
    )


def _render_mast(fact_bundle: Dict[str, Any], series: Dict[str, Any]) -> str:
    window = fact_bundle.get('window') or {}
    subject = fact_bundle.get('subject') or {}
    benchmark = series.get('benchmark') or {}
    name = fact_bundle.get('name') or '—'
    fallback_flag = (
        ' <span class="quad-meta">代表作取不到，已退化为净值点最多的基金</span>'
        if not subject.get('is_representative')
        else ''
    )
    return (
        '<header class="mast"><p class="eyebrow">基金经理深度报告 · 离线定稿</p>'
        f'<h1>{_e(name)}</h1>'
        '<p class="sub">'
        + _e(fact_bundle.get('company') or '—')
        + ' · 代表作 '
        + _fund_ref(subject.get('fund_code'), subject.get('fund_name'))
        + fallback_flag
        + '</p><div class="meta"><span>窗口 <b>'
        + _e(window.get('start'))
        + '</b> → <b>'
        + _e(window.get('end'))
        + '</b></span>'
        '<span>比较基准 <b>' + _e(benchmark.get('label') or benchmark.get('code') or '—') + '</b></span>'
        '<span>数据截至 <b>' + _e(fact_bundle.get('as_of') or '—') + '</b></span></div>'
        '<div class="toolbar"><button type="button" id="btn-print">打印 / 另存为 PDF</button></div>'
        '</header>'
    )


def _render_nav() -> str:
    modes = (
        '<div class="modes"><button type="button" data-mode="paged" class="is-on">分页浏览</button>'
        '<button type="button" data-mode="scroll">连续滚动</button></div>'
    )
    tabs = ''.join(f'<a href="#{cid}" data-go="{cid}" title="{_e(PARTS[cid])}">{_e(label)}</a>' for cid, label in TOC)
    return (
        '<nav class="toc" aria-label="章节目录">'
        + modes
        + f'<div class="tabs">{tabs}</div><span class="pageno">1 / {len(TOC)}</span></nav>'
    )


def _footer(fact: Dict[str, Any], series: Optional[Dict[str, Any]]) -> str:
    legs = fact.get('legs') or {}
    attribution = fact.get('attribution') or {}
    subject = fact.get('subject') or {}
    lines = [
        '净值：<b>'
        + _fund_ref(subject.get('fund_code') or (series or {}).get('subject_fund'), subject.get('fund_name'))
        + '</b> 累计净值（分红不造假跌），起点为任职窗口首日。',
        '比较基准：<b>'
        + _e(((series or {}).get('benchmark') or {}).get('label') or legs.get('market_label'))
        + '</b>（'
        + _e(legs.get('market'))
        + '），当前对比方案为「'
        + _e(legs.get('label'))
        + '」。',
        '风格参照：用「'
        + _e(legs.get('style_label'))
        + '」判断偏成长还是偏价值，用「'
        + _e(legs.get('size_label'))
        + '」判断偏大盘还是偏小盘；股息影响已校正（'
        + _fmt(attribution.get('style_div_drift_annual'), 2)
        + '%/年）。',
        _e((series or {}).get('basis')),
    ]
    dropped = (series or {}).get('points', {}).get('dropped')
    if dropped:
        lines.append('异常点：已剔除 ' + _e(dropped) + ' 个单日涨跌超过 ±30% 的脏点（剔除后不做插值）。')
    lines.append('估算说明：归因、收缩区间与象限统计均基于本地库历史样本，样本偏少时统计意义有限。')
    lines.append('比较基准按本基金的交易日对齐，两边节假日不同，各画各的会让人以为基准多了几天。')
    return (
        '<footer class="foot"><h3>数据来源与口径</h3><ul>'
        + ''.join(f'<li>{line}</li>' for line in lines)
        + '</ul><p class="note">本报告所有数字由本地库确定性计算，不构成投资建议。</p></footer>'
    )


def render_manager_report_html(
    fact_bundle: Dict[str, Any],
    series: Optional[Dict[str, Any]] = None,
    narrative: Optional[Dict[str, Any]] = None,
    *,
    audience: str = 'public',
) -> str:
    """把事实层 + 序列 + 判断层组装为零外链单文件 HTML。

    ``audience`` 只影响渲染（契约 §2）：此处再经 ``strip_for_audience`` 兜底，
    保证公开态交付物绝不携带 ``representative_products``。
    """
    if audience not in manager_narrative.AUDIENCES:
        raise ValueError(f'未知 audience: {audience}')
    safe_narrative = manager_narrative.strip_for_audience(narrative, audience) if narrative else None
    series = series or {}
    nav_rows = series.get('nav') or []
    bench_map = dict(series.get('bench') or [])
    # 与在线页同一口径：基准按本基金交易日对齐，停牌/节假日不补 0
    aligned_bench = [[d, bench_map[d]] for d, _ in nav_rows if d in bench_map]
    # 只 embedding 视图需要的公开事实字段，绝不把fact bundle整包写入 JSON
    quadrants = fact_bundle.get('quadrants') or {}
    bundle = {
        'series': {
            'nav': nav_rows,
            'bench': aligned_bench,
            'drawdown': series.get('drawdown') or [],
            'rolling_excess': series.get('rolling_excess') or [],
            'annual': series.get('annual') or [],
        },
        'fact': {
            'quadrants': {
                'cells': [
                    {
                        'key': c.get('key') or c.get('label'),
                        'label': c.get('label'),
                        'mean_excess': c.get('mean_excess'),
                        'win_rate': c.get('win_rate'),
                        'months': c.get('months'),
                    }
                    for c in quadrants.get('cells') or []
                ]
            }
        },
        'fact_fingerprint': fact_bundle.get('fact_fingerprint'),
        'as_of': fact_bundle.get('as_of'),
    }
    title = f'{fact_bundle.get("name") or "—"} · 基金经理深度报告'
    return (
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<title>{_e(title)}</title>'
        f'<style>{REPORT_CSS}</style></head><body class="mode-paged"><div class="wrap">'
        + _render_mast(fact_bundle, series)
        + _render_nav()
        + _render_sections(fact_bundle, series, safe_narrative)
        + _footer(fact_bundle, series)
        + '</div>'
        + f'<script id="__MANAGER_REPORT_DATA__" type="application/json">{_json_block(bundle)}</script>'
        + f'<script>{load_echarts_source()}</script>'
        + f'<script>{REPORT_SCRIPT}</script>'
        + '</body></html>'
    )


def build_manager_report_html_parts(
    user_db: Any,
    market_db: Any,
    family_id: int,
    mgr_code: str,
    legs: str = 'default',
    audience: str = 'public',
) -> Optional[Dict[str, Any]]:
    """取齐事实 / 序列 / 叙事三份数据并渲染单文件 HTML；经理不存在返回 ``None``。

    #4168 快照留档需复用同一次取数的三份载荷，避免重复扣额或口径漂移。
    两域会话由调用方掌管、不 join：认定档与首次分析配额在 user 域，事实缓存、
    序列与叙事缓存在 market 域。命中缓存的导出 0 扣额。
    """
    if audience != manager_narrative.AUDIENCE_PUBLIC:
        raise ValueError('私人决策卡尚未开放，请稍后再试')
    fact = manager_deep_quota.build_with_quota(user_db, market_db, family_id, mgr_code, refresh=False, legs=legs)
    if fact is None:
        return None
    series = manager_report.build_report_series(market_db, mgr_code, legs=legs)
    fingerprint = fact.get('fact_fingerprint')
    cached = (
        manager_narrative_generate.get_cached_narrative(
            market_db, fact.get('mgr_code') or mgr_code, legs, fingerprint, manager_narrative.PROMPT_VERSION
        )
        if fingerprint
        else None
    )
    narrative = manager_narrative.strip_for_audience(cached.payload_json, audience) if cached else None
    html_text = render_manager_report_html(fact, series, narrative, audience=audience)
    return {'html': html_text, 'fact': fact, 'series': series, 'narrative': narrative}


def build_manager_report_html_document(
    user_db: Any,
    market_db: Any,
    family_id: int,
    mgr_code: str,
    legs: str = 'default',
    audience: str = 'public',
) -> Optional[str]:
    """兼容 #4154 的纯 HTML 入口；内部复用 :func:`build_manager_report_html_parts`。"""
    parts = build_manager_report_html_parts(user_db, market_db, family_id, mgr_code, legs=legs, audience=audience)
    return None if parts is None else parts['html']


__all__ = [
    'NARRATIVE_LABEL',
    'PARTS',
    'TOC',
    'build_manager_report_html_document',
    'build_manager_report_html_parts',
    'render_manager_report_html',
]
