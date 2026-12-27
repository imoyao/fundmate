# -*- coding: utf-8 -*-
"""服务端确定性渲染单文件经理深度报告（#4154，设计稿 §4 / §9.4 / §9.5）。

一份 HTML 三处消费：导出下载、浏览器打印派生 PDF、离线双击即看。与 Vue 在线页
**共享同一事实层与判断层数据**，但不序列化 Vue DOM（设计稿 §4.2）：

- 数字全部来自 `manager-deep-analysis` fact bundle 与 `manager-series` 序列，
  渲染器不做任何二次计算（涨红跌绿，与系统约定一致）；
- ECharts 与样式全内联，零外链；
- 判断层仅渲染 QC 通过的叙事，公开态以 `strip_for_audience` 为唯一裁剪出口；
- `@media print` 由同一 HTML 派生静态定稿 PDF，不引入独立 PDF 引擎。
"""

from __future__ import annotations

import html
import json
from typing import Any, Dict, List, Optional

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

NARRATIVE_LABEL = 'AI 解释 · 待核对'
TOC = [
    ('verdict', '结论'),
    ('return', '收益'),
    ('drawdown', '回撤'),
    ('timing', '超额时机'),
    ('source', '超额来源'),
    ('review', '复核条件'),
]


def _e(value: Any) -> str:
    """所有动态文本的唯一转义出口。"""
    return html.escape('' if value is None else str(value), quote=True)


def _fmt(value: Any, digits: int = 2, signed: bool = False) -> str:
    """纯展示格式化：None 一律显示「—」，不补 0、不改数值口径。"""
    if value is None or isinstance(value, bool):
        return '—'
    try:
        number = float(value)
    except (TypeError, ValueError):
        return '—'
    pattern = f'{{:+.{digits}f}}' if signed else f'{{:.{digits}f}}'
    return pattern.format(number)


def _pct(value: Any, digits: int = 2, signed: bool = False) -> str:
    text = _fmt(value, digits, signed)
    return '—' if text == '—' else f'{text}%'


def _signed_class(value: Any) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return ''
    # 中国市场惯例：涨红跌绿
    return 'up' if number > 0 else ('down' if number < 0 else '')


def _json_block(payload: Dict[str, Any]) -> str:
    """内嵌 JSON，转义闭合标签防注入。"""
    raw = json.dumps(payload, ensure_ascii=False, separators=(',', ':'))
    return raw.replace('</', '<\\/')


def _narrative_block(narrative: Optional[Dict[str, Any]], section_id: Optional[str] = None) -> str:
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
        return f'<div class="narrative"><span class="badge">{_e(NARRATIVE_LABEL)}</span><p>{_e(text)}</p></div>'

    parts = [f'<div class="narrative"><span class="badge">{_e(NARRATIVE_LABEL)}</span>']
    summary = narrative.get('summary') or {}
    if summary.get('text'):
        parts.append(f'<p>{_e(summary["text"])}</p>')

    positioning = narrative.get('positioning') or []
    if positioning:
        parts.append('<h3>分层定位</h3>')
        for item in positioning:
            parts.append(
                '<div class="panel"><p><b>'
                + _e(item.get('label'))
                + '</b></p>'
                + '<p>适配：'
                + _e(item.get('fit_for'))
                + '</p>'
                + '<p>不适配：'
                + _e(item.get('not_fit_for'))
                + '</p></div>'
            )

    conditions = narrative.get('falsifiable_conditions') or []
    if conditions:
        parts.append('<h3>什么情况下这个判断会作废</h3>')
        for item in conditions:
            parts.append(
                '<div class="panel"><p>触发：'
                + _e(item.get('condition'))
                + '</p>'
                + '<p>作废：'
                + _e(item.get('invalidates'))
                + '</p></div>'
            )

    caveats = narrative.get('caveats') or []
    if caveats:
        parts.append('<ul>' + ''.join(f'<li>{_e(c)}</li>' for c in caveats) + '</ul>')
    parts.append('</div>')
    return ''.join(parts)


def _kpis(fact: Dict[str, Any], series: Optional[Dict[str, Any]]) -> str:
    attribution = fact.get('attribution') or {}
    drawdown = fact.get('drawdown') or {}
    conclusion = fact.get('conclusion') or {}
    nav = (series or {}).get('nav') or []
    bench_map = dict((series or {}).get('bench') or [])
    nav_end = nav[-1][1] if nav else None
    bench_end = bench_map.get(nav[-1][0]) if nav else None
    items = [
        ('结论档位', conclusion.get('label') or conclusion.get('tier') or '—', '确定性结论层', ''),
        (
            '累计净值',
            _fmt(nav_end, 2),
            '起点 = 1' if nav_end is not None else '无净值序列',
            _signed_class((nav_end or 1) - 1),
        ),
        (
            '年化 α',
            _pct(attribution.get('alpha_annual'), 2, True),
            f't = {_fmt(attribution.get("alpha_t"), 2)}',
            _signed_class(attribution.get('alpha_annual')),
        ),
        (
            '最大回撤',
            _pct(drawdown.get('max_drawdown'), 2),
            drawdown.get('basis') or '—',
            'down',
        ),
    ]
    return ''.join(
        f'<div class="kpi"><div class="k">{_e(label)}</div>'
        f'<div class="v {cls}">{_e(value)}</div><div class="s">{_e(sub)}</div></div>'
        for label, value, sub, cls in items
    )


BETA_LABELS = {'market': '市场', 'style': '成长 − 价值', 'size': '小盘 − 大盘'}


def _beta_table(fact: Dict[str, Any]) -> str:
    attribution = fact.get('attribution') or {}
    betas = attribution.get('betas') or {}
    t_stats = attribution.get('t_stats') or {}
    if not betas:
        return ''
    body = ''.join(
        f'<tr><td>{_e(BETA_LABELS.get(key, key))}</td>'
        f'<td class="n">{_fmt(value, 2)}</td>'
        f'<td class="n">{_fmt(t_stats.get(key), 2)}</td></tr>'
        for key, value in betas.items()
    )
    return (
        '<table><thead><tr><th>因子</th><th class="n">暴露 β</th>'
        '<th class="n">t 值</th></tr></thead><tbody>' + body + '</tbody></table>'
    )


def _quadrants(fact: Dict[str, Any]) -> str:
    cells = (fact.get('quadrants') or {}).get('cells') or []
    if not cells:
        return ''
    blocks = []
    for cell in cells:
        mean = cell.get('mean_excess')
        blocks.append(
            '<div class="quad-cell"><span class="quad-label">'
            + _e(cell.get('label'))
            + '</span>'
            + '<span class="quad-value '
            + _signed_class(mean)
            + '">'
            + _pct(mean, 2, True)
            + '</span>'
            + '<span class="quad-meta">'
            + _e(cell.get('months'))
            + ' 个月 · 胜率 '
            + ('—' if cell.get('win_rate') is None else _fmt(round(float(cell['win_rate'])), 0) + '%')
            + '</span></div>'
        )
    return '<div class="quad">' + ''.join(blocks) + '</div>'


def _annual_table(series: Optional[Dict[str, Any]]) -> str:
    rows = (series or {}).get('annual') or []
    if not rows:
        return ''
    body = ''.join(
        '<tr><td>'
        + _e(row.get('year'))
        + (' <span class="quad-meta">不完整年度</span>' if row.get('partial') else '')
        + '</td><td class="n">'
        + _pct(row.get('fund'), 2)
        + '</td><td class="n">'
        + _pct(row.get('bench'), 2)
        + '</td><td class="n '
        + _signed_class(row.get('excess'))
        + '">'
        + _pct(row.get('excess'), 2, True)
        + '</td><td class="n">'
        + _e(row.get('days'))
        + '</td></tr>'
        for row in rows
    )
    return (
        '<table><thead><tr><th>年度</th><th class="n">基金</th><th class="n">基准</th>'
        '<th class="n">超额</th><th class="n">交易日</th></tr></thead><tbody>' + body + '</tbody></table>'
    )


def _review_list(fact: Dict[str, Any]) -> str:
    conditions = fact.get('review_conditions') or {}
    upgrade = conditions.get('upgrade') or {}
    downgrade = conditions.get('downgrade') or {}
    items: List[str] = []
    gaps = upgrade.get('gaps') or []
    gap_text = ''.join(
        '<span class="gap">'
        + _e(g.get('label'))
        + '：'
        + _e(g.get('observed') or g.get('reason') or g.get('criterion'))
        + '</span>'
        for g in gaps
    )
    items.append(
        '<li><b>升级到「'
        + _e(upgrade.get('target_label') or '—')
        + '」还差什么</b>'
        + '<span>'
        + _e(upgrade.get('note'))
        + '</span>'
        + gap_text
        + '</li>'
    )
    signals = downgrade.get('signals') or []
    sig_text = ''.join(
        '<span class="gap">' + _e(s.get('label')) + '：' + _e(s.get('criterion')) + '</span>' for s in signals
    )
    items.append('<li><b>下调信号</b><span>' + _e(downgrade.get('note')) + '</span>' + sig_text + '</li>')
    return '<ul class="review">' + ''.join(items) + '</ul>'


def _footer(fact: Dict[str, Any], series: Optional[Dict[str, Any]]) -> str:
    legs = fact.get('legs') or {}
    attribution = fact.get('attribution') or {}
    lines = [
        '净值：<b>'
        + _e((series or {}).get('subject_fund') or (fact.get('subject') or {}).get('fund_name') or '—')
        + '</b> 累计净值（分红不造假跌），起点为任职窗口首日。',
        '比较基准：<b>'
        + _e(((series or {}).get('benchmark') or {}).get('label') or legs.get('market_label'))
        + '</b>（'
        + _e(legs.get('market'))
        + '），当前对比方案为「'
        + _e(legs.get('label'))
        + '」。',
        '风格参照：成长价值为 '
        + _e(legs.get('style_label'))
        + '，小盘为 '
        + _e(legs.get('size_label'))
        + '，股息漂移已校正（'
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
        + _e(subject.get('fund_name') or subject.get('fund_code') or '—')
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


def _render_sections(
    fact_bundle: Dict[str, Any],
    series: Dict[str, Any],
    safe_narrative: Optional[Dict[str, Any]],
) -> str:
    conclusion = fact_bundle.get('conclusion') or {}
    attribution = fact_bundle.get('attribution') or {}
    series_notice = (
        '<p class="cap">' + _e(series.get('reason')) + '</p>'
        if series.get('available') is False and series.get('reason')
        else ''
    )
    sections = [
        (
            'verdict',
            '01 · 结论',
            _e(conclusion.get('summary') or '—'),
            '<div class="kpis">'
            + _kpis(fact_bundle, series)
            + '</div>'
            + series_notice
            + _narrative_block(safe_narrative),
        ),
        (
            'return',
            '02 · 收益',
            '任职窗口内累计净值相对比较基准的表现',
            '<div class="panel"><div id="chart-nav" class="chart tall"></div></div>'
            + '<p class="cap">累计净值指数（起点 = 1）。'
            + _e(series.get('basis'))
            + '</p>'
            + _narrative_block(safe_narrative, 'return'),
        ),
        (
            'drawdown',
            '03 · 回撤',
            '回撤的深度与修复时间',
            '<div class="panel"><div id="chart-drawdown" class="chart short"></div></div>'
            + '<p class="cap">最大回撤 '
            + _pct((fact_bundle.get('drawdown') or {}).get('max_drawdown'))
            + ' · '
            + _e((fact_bundle.get('drawdown') or {}).get('basis'))
            + '</p>'
            + _narrative_block(safe_narrative, 'drawdown'),
        ),
        (
            'timing',
            '04 · 超额什么时候出现',
            '滚动一年超额与分年度收益',
            '<div class="panel"><div class="ph"><span class="pt">滚动 252 个交易日累计超额</span></div>'
            '<div id="chart-rolling" class="chart short"></div></div>'
            '<div class="panel"><div class="ph"><span class="pt">分年度收益</span></div>'
            '<div id="chart-annual" class="chart"></div>'
            + _annual_table(series)
            + '</div>'
            + _narrative_block(safe_narrative, 'timing'),
        ),
        (
            'source',
            '05 · 超额从哪里来',
            '因子暴露与风格象限',
            '<div class="panel">'
            + _beta_table(fact_bundle)
            + '<p class="cap">年化 α <b>'
            + _pct(attribution.get('alpha_annual'), 2, True)
            + '</b>（t = '
            + _fmt(attribution.get('alpha_t'), 2)
            + '），R² = '
            + _fmt(attribution.get('r2'), 2)
            + '，样本 '
            + _e(attribution.get('n') or 0)
            + ' 天'
            + ('（样本偏少）' if attribution.get('sample_short') else '')
            + '。'
            + _e(attribution.get('basis'))
            + '</p></div>'
            '<div class="panel">'
            + _quadrants(fact_bundle)
            + '<p class="cap">格子内是该风格象限下的月均超额，须与胜率一起看。'
            + _e((fact_bundle.get('quadrants') or {}).get('basis'))
            + '</p></div>'
            + _narrative_block(safe_narrative, 'source'),
        ),
        (
            'review',
            '06 · 什么时候该重新看',
            '复核条件不是免责声明，是「他失灵时你会先看到什么」',
            _review_list(fact_bundle) + _narrative_block(safe_narrative, 'review'),
        ),
    ]
    return ''.join(
        f'<section id="{cid}"><p class="sec-tag">{_e(tag)}</p><h2>{heading}</h2>{body}</section>'
        for cid, tag, heading, body in sections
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
    bundle = {
        'series': {
            'nav': nav_rows,
            'bench': aligned_bench,
            'drawdown': series.get('drawdown') or [],
            'rolling_excess': series.get('rolling_excess') or [],
            'annual': series.get('annual') or [],
        },
        'fact_fingerprint': fact_bundle.get('fact_fingerprint'),
        'as_of': fact_bundle.get('as_of'),
    }
    toc = ''.join(f'<a href="#{cid}">{_e(label)}</a>' for cid, label in TOC)
    title = f'{fact_bundle.get("name") or "—"} · 基金经理深度报告'
    return (
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<title>{_e(title)}</title>'
        f'<style>{REPORT_CSS}</style></head><body><div class="wrap">'
        + _render_mast(fact_bundle, series)
        + f'<nav class="toc" aria-label="章节目录">{toc}</nav>'
        + _render_sections(fact_bundle, series, safe_narrative)
        + _footer(fact_bundle, series)
        + '</div>'
        + f'<script id="__MANAGER_REPORT_DATA__" type="application/json">{_json_block(bundle)}</script>'
        + f'<script>{load_echarts_source()}</script>'
        + f'<script>{REPORT_SCRIPT}</script>'
        + '</body></html>'
    )


def build_manager_report_html_document(
    user_db: Any,
    market_db: Any,
    family_id: int,
    mgr_code: str,
    legs: str = 'default',
    audience: str = 'public',
) -> Optional[str]:
    """按与在线页同一口径取齐三份数据并渲染单文件 HTML；经理不存在返回 ``None``。

    两域会话由调用方掌管、不 join：认定档与首次分析配额在 user 域，事实缓存、
    序列与叙事缓存在 market 域。命中缓存的导出 0 扣额，不会因反复导出重复扣费。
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
    return render_manager_report_html(fact, series, narrative, audience=audience)


__all__ = [
    'NARRATIVE_LABEL',
    'TOC',
    'build_manager_report_html_document',
    'render_manager_report_html',
]
