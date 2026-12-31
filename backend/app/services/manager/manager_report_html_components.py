# -*- coding: utf-8 -*-
"""单文件经理报告的参考组件与公共工具（#4167，对齐 IMA design.md §2 / §5 / §8）。

所有动态文本统一走 `_e` 转义；数字只做展示格式化，不做二次计算。
组件均为服务端确定性字符串，零外链，打印态与屏幕态共用同一份 DOM。
"""

from __future__ import annotations

import html
import re
from typing import Any, Dict, List, Optional

#: 判断词：只高亮承载结论的一句，不高亮纯数据复述与口径（design.md §6）
_CONCLUSION_HINTS = (
    '跑赢',
    '跑输',
    '不显著',
    '显著',
    '区间跨 0',
    '与运气无法区分',
    '暂不跟踪',
    '观察',
    '值得跟踪',
    '失效',
    '仍待',
    '修复',
    '不足以',
)
_SKIP_HINTS = ('数据来源', '口径', '注：', '样本', '本报告计算', '起点 = 1')
BETA_LABELS = {'market': '市场整体', 'style': '成长风格（相对价值）', 'size': '小盘风格（相对大盘）'}
WINDOWS = [('all', '全部'), ('3y', '近三年'), ('1y', '近一年')]


def _e(value: Any) -> str:
    """所有动态文本的唯一转义出口。"""
    return html.escape('' if value is None else str(value), quote=True)


def _fmt(value: Any, digits: int = 2, signed: bool = False) -> str:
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


def highlight_text(text: Any) -> str:
    """把一段文本里第一句承载核心判断的话包成 `<mark class="hl">`（design.md §6）。"""
    source = ('' if text is None else str(text)).strip()
    if not source:
        return ''
    sentences = re.findall(r'[^。；;]+[。；;]?', source) or [source]
    picked = -1
    for index, sentence in enumerate(sentences):
        if any(skip in sentence for skip in _SKIP_HINTS):
            continue
        if any(hint in sentence for hint in _CONCLUSION_HINTS):
            picked = index
            break
    return ''.join(
        f'<mark class="hl">{_e(part)}</mark>' if index == picked else _e(part) for index, part in enumerate(sentences)
    )


def render_mini(text: Any) -> str:
    """每页五件套之「小结框」（design.md §2.1）。"""
    return f'<div class="mini"><b class="t">小结：</b>{highlight_text(text)}</div>'


def render_src(text: Any) -> str:
    """逐图来源标注（design.md §8.1 / §9.8）。"""
    return f'<div class="src">来源：{_e(text)}</div>' if text else ''


def render_pager(prev_id: str, next_id: str) -> str:
    """每页五件套之「翻页按钮」；首页隐藏上一页、末页隐藏下一页。"""
    prev = f'<button type="button" data-go="{_e(prev_id)}">‹ 上一页</button>' if prev_id else '<span></span>'
    nxt = f'<button type="button" data-go="{_e(next_id)}">下一页 ›</button>' if next_id else '<span></span>'
    return f'<div class="pager">{prev}{nxt}</div>'


def render_glossary() -> str:
    """名词卡片（design.md §5.1）：专业名词首次出现给白话解释。"""
    terms = [
        ('比较基准', '用来回答「不请这位经理、直接买什么会怎样」的参照组合，按本基金交易日对齐。'),
        ('年化 α', '扣除市场、成长价值、大小盘三个因子后可解释部分之外的年化超额，是历史统计。'),
        ('t 值', '衡量 α 是否可能只是运气；t < 2 时样本不足以把能力和随机波动分开。'),
        ('最大回撤', '从历史高点跌到随后低点的最深幅度，回答「最难受的时候要忍多少」。'),
        ('滚动一年超额', '每个交易日往前数 252 个交易日，算窗口相对基准的累计超额。'),
        ('因子暴露 β', '组合收益对市场、成长价值、小盘大盘三种风格的敏感度。'),
        ('风格象限', '按市场涨跌与风格强弱切出的四种环境，月均超额须与胜率一起读。'),
        ('收缩区间', '对样本偏少的 α 做敏感性检验的区间；跨 0 表示与运气无法区分。'),
    ]
    cards = ''.join(f'<div><b>{_e(term)}</b>{_e(plain)}</div>' for term, plain in terms)
    return f'<div class="gloss">{cards}</div>'


def render_window_switch() -> str:
    """时间窗口分段切换（design.md §8.2）。"""
    buttons = ''.join(
        f'<button type="button" data-window="{_e(key)}"'
        + (' class="is-on"' if key == 'all' else '')
        + f'>{_e(label)}</button>'
        for key, label in WINDOWS
    )
    return f'<div class="win">{buttons}</div>'


def render_mini_box(
    title: str,
    sub: str,
    src: str,
    mini: str,
    body: str,
    *,
    windows: bool = False,
) -> str:
    """图表卡片外壳（design.md §2.1）：标题 → 坐标说明 → 窗口 → 图表 → 来源 → 读图。"""
    switch = render_window_switch() if windows else ''
    return (
        '<div class="panel"><div class="ph">'
        f'<span class="pt">{_e(title)}</span>{switch}</div>'
        f'<p class="pn">{_e(sub)}</p>{body}' + render_src(src) + render_mini(mini) + '</div>'
    )


def _spark(values: List[float], color: str, fill: str) -> str:
    """纯展示迷你走势线（design.md §8.6）：只画形状，不改数值口径。"""
    clean = [v for v in values if v is not None]
    if len(clean) < 2:
        return ''
    lo, hi, n = min(clean), max(clean), len(clean)
    w, h = 160.0, 34.0
    pts = [(i / (n - 1) * w, h - 3 - ((v - lo) / ((hi - lo) or 1)) * (h - 6)) for i, v in enumerate(clean)]
    path = 'M' + 'L'.join(f'{x:.1f},{y:.1f}' for x, y in pts)
    last = pts[-1]
    return (
        '<svg viewBox="0 0 160 34" preserveAspectRatio="none" aria-hidden="true">'
        f'<path d="{path}L160,34L0,34Z" fill="{fill}" opacity=".5"/>'
        f'<path d="{path}" fill="none" stroke="{color}" stroke-width="1.6" '
        'vector-effect="non-scaling-stroke"/>'
        f'<circle cx="{last[0]:.1f}" cy="{last[1]:.1f}" r="2.6" fill="{color}"/>'
        '</svg>'
    )


def _key_number_items(fact: Dict[str, Any], series: Dict[str, Any]) -> List[tuple]:
    """结论页四张核心 KPI（与 Vue ManagerVerdictFacts 同口径，不重复造第二套数字）。"""
    nav = series.get('nav') or []
    attribution = fact.get('attribution') or {}
    drawdown = fact.get('drawdown') or {}
    nav_end = nav[-1][1] if nav else None
    bench = series.get('benchmark') or {}
    alpha_t = attribution.get('alpha_t')
    try:
        significant = alpha_t is not None and float(alpha_t) >= 2
    except (TypeError, ValueError):
        significant = False
    alpha_caption = f't = {_fmt(alpha_t, 2)} · ' + ('统计显著' if significant else '与运气无法区分')
    dd_parts = []
    if drawdown.get('peak_date'):
        dd_parts.append('高点 ' + str(drawdown['peak_date']))
    if drawdown.get('trough_date'):
        dd_parts.append('低点 ' + str(drawdown['trough_date']))
    if drawdown.get('current_drawdown') is not None:
        dd_parts.append('当前距高点 ' + _pct(drawdown['current_drawdown'], 2))
    return [
        ('任职以来', _pct(nav_end, 2, True), f'{len(nav)} 个净值点', '', ''),
        (
            '同期基准',
            _pct(dict(series.get('bench') or []).get(nav[-1][0]) if nav else None, 2, True),
            str(bench.get('label') or bench.get('code') or '—'),
            '',
            '',
        ),
        ('年化 α', _pct(attribution.get('alpha_annual'), 2, True), alpha_caption, '', ''),
        ('最大回撤', _pct(drawdown.get('max_drawdown'), 2), ' · '.join(dd_parts), '', ''),
    ]


def render_key_numbers(fact: Dict[str, Any], series: Dict[str, Any]) -> str:
    """结论页四张核心 KPI（只做展示格式化，与 Vue 在线页同口径）。"""
    return (
        '<div class="grid g4">'
        + ''.join(
            f'<div class="kpi"><div class="k">{_e(k)}</div>'
            f'<div class="v num {cls}">{_e(v)}</div><div class="d">{_e(desc)}</div></div>'
            for k, v, desc, cls, _unused in _key_number_items(fact, series)
        )
        + '</div>'
    )


def _block_text(block: Any) -> Optional[str]:
    text = block.get('text') if isinstance(block, dict) else None
    return text if isinstance(text, str) and text.strip() else None


def _judgement_card(
    rule: Dict[str, Any],
    index: int,
    dims_by_key: Dict[str, Dict[str, Any]],
) -> str:
    """单张判据卡：实测、阈值与状态；叙事层按 key 对齐才补边界说明，不套模板凑字。"""
    passed = bool(rule.get('available') and rule.get('passed'))
    tag = '缺数据' if not rule.get('available') else ('满足' if passed else '未满足')
    cls = 'nw' if not rule.get('available') else ('ow' if passed else 'uw')
    obs_cls = 'obs-' + cls
    observed = _e(rule.get('observed') or rule.get('reason') or '—')
    criterion = _e(rule.get('criterion') or '—')
    dim = dims_by_key.get(str(rule.get('key') or '')) or {}
    boundary = _block_text(dim.get('why_limit'))
    adjust = _block_text(dim.get('when_adjust'))
    extra = ''
    if boundary:
        extra += f'<p class="extra"><b>边界：</b>{_e(boundary)}</p>'
    if adjust:
        extra += f'<p class="extra"><b>何时调整：</b>{_e(adjust)}</p>'
    color = ('#e34f38', '#2a78d6', '#8d8a83', '#b7862b')[index % 4]
    return (
        f'<div class="acard" data-key="{_e(rule.get("id") or rule.get("key") or index)}"'
        f' style="--c:{color}">'
        f'<div class="hd"><span class="sw" style="background:{color}"></span>'
        f'<b>{_e(rule.get("label"))}</b><span class="tag {cls}">{_e(tag)}</span></div>'
        '<dl class="facts">'
        f'<dt>实测</dt><dd class="{obs_cls}">{observed}</dd>'
        f'<dt>判据</dt><dd>{criterion}</dd>'
        '</dl>' + extra + '</div>'
    )


def render_judgement_cards(fact: Dict[str, Any], narrative: Optional[Dict[str, Any]]) -> str:
    """四项判据卡（design.md §4.3 / §5.3）：同一事实只呈现一次，不复读覆盖率套话。"""
    conclusion = fact.get('conclusion') or {}
    rules = conclusion.get('rules') or []
    if not rules:
        return ''
    dims_by_key = {
        str(item.get('key') or ''): item
        for item in ((narrative or {}).get('dimension_judgements') or [])
        if isinstance(item, dict)
    }
    cards = [_judgement_card(rule, index, dims_by_key) for index, rule in enumerate(rules)]
    coverage_note = conclusion.get('coverage_note')
    note = f'<p class="cap">{_e(coverage_note)}</p>' if coverage_note else ''
    return '<div class="acards">' + ''.join(cards) + note + '</div>'


def render_annual_table(series: Dict[str, Any]) -> str:
    """分年度收益表：点击表头排序，悬停行联动年度柱图高亮（design.md §9.3）。"""
    rows = series.get('annual') or []
    if not rows:
        return ''
    body = ''.join(
        '<tr data-row-key="'
        + _e(row.get('year'))
        + '" data-year="'
        + _e(row.get('year'))
        + '" data-fund="'
        + _e(row.get('fund'))
        + '" data-bench="'
        + _e(row.get('bench'))
        + '" data-excess="'
        + _e(row.get('excess'))
        + '" data-days="'
        + _e(row.get('days'))
        + '"><td>'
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
        '<table data-sortable data-chart="chart-annual"><thead><tr>'
        '<th data-sort="year">年度</th><th class="n" data-sort="fund">基金</th>'
        '<th class="n" data-sort="bench">基准</th><th class="n" data-sort="excess">超额</th>'
        '<th class="n" data-sort="days">交易日</th></tr></thead><tbody>' + body + '</tbody></table>'
    )


def render_beta_table(fact: Dict[str, Any]) -> str:
    """因子暴露 β 表：可排序，行悬停联动象限高亮。"""
    attribution = fact.get('attribution') or {}
    betas = attribution.get('betas') or {}
    t_stats = attribution.get('t_stats') or {}
    if not betas:
        return ''
    body = ''.join(
        f'<tr data-row-key="{_e(key)}" data-label="{_e(BETA_LABELS.get(key, key))}"'
        f' data-beta="{_e(value)}" data-t="{_e(t_stats.get(key))}">'
        f'<td>{_e(BETA_LABELS.get(key, key))}</td>'
        f'<td class="n">{_fmt(value, 2)}</td>'
        f'<td class="n">{_fmt(t_stats.get(key), 2)}</td></tr>'
        for key, value in betas.items()
    )
    return (
        '<table data-sortable><thead><tr><th data-sort="label">因子</th>'
        '<th class="n" data-sort="beta">暴露 β</th>'
        '<th class="n" data-sort="t">t 值</th></tr></thead><tbody>' + body + '</tbody></table>'
    )


def render_quadrants(fact: Dict[str, Any]) -> str:
    """风格象限四格：悬停与表格/观点地图双向联动。"""
    cells = (fact.get('quadrants') or {}).get('cells') or []
    if not cells:
        return ''
    blocks = []
    for cell in cells:
        mean = cell.get('mean_excess')
        key = cell.get('key') or cell.get('label')
        blocks.append(
            f'<div class="quad-cell" data-key="{_e(key)}"><span class="quad-label">'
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


def render_opinion_map(src: str, mini: str) -> str:
    """观点地图气泡图容器（design.md §5.4）：与同页四象限格共用键双向高亮。"""
    return (
        '<div class="panel"><div class="ph"><span class="pt">观点地图 · 月均超额 × 胜率</span></div>'
        '<p class="pn">气泡大小 = 样本月数；悬停气泡联动同页四象限格子</p>'
        '<div id="chart-omap" class="omap"></div>' + render_src(src) + render_mini(mini) + '</div>'
    )


def render_review_list(fact: Dict[str, Any]) -> str:
    """复核条件清单：升级还差什么 + 下调信号。"""
    conditions = fact.get('review_conditions') or {}
    upgrade = conditions.get('upgrade') or {}
    downgrade = conditions.get('downgrade') or {}
    gaps = upgrade.get('gaps') or []
    gap_text = ''.join(
        '<span class="gap">'
        + _e(g.get('label'))
        + '：'
        + _e(g.get('observed') or g.get('reason') or g.get('criterion'))
        + '</span>'
        for g in gaps
    )
    signals = downgrade.get('signals') or []
    sig_text = ''.join(
        '<span class="gap">' + _e(s.get('label')) + '：' + _e(s.get('criterion')) + '</span>' for s in signals
    )
    return (
        '<ul class="review">'
        '<li><b>升级到「'
        + _e(upgrade.get('target_label') or '—')
        + '」还差什么</b>'
        + '<span>'
        + _e(upgrade.get('note'))
        + '</span>'
        + gap_text
        + '</li>'
        '<li><b>下调信号</b><span>' + _e(downgrade.get('note')) + '</span>' + sig_text + '</li>'
        '</ul>'
    )


def render_appendix(fact: Dict[str, Any]) -> str:
    """附录（design.md §2 / §11）：方法说明、名词卡片与局限。"""
    attribution = fact.get('attribution') or {}
    return (
        '<div class="appendix"><h3>口径与局限：方法、名词与边界</h3>'
        '<div class="defs">'
        '<p><b>收益对齐</b>：净值按本基金交易日与比较基准对齐，停牌/节假日不补 0；'
        '滚动超额按 252 个交易日复利后相减。</p>'
        '<p><b>因子归因</b>：年化 α 为扣除市场、成长价值、小盘大盘三因子后的历史超额；'
        f'股息漂移已校正（{_fmt(attribution.get("style_div_drift_annual"), 2)}%/年）。</p>'
        '<p><b>判断层</b>：确定性事实层与受控 LM 解释分离，QC 不过只渲染事实层，不半渲染。</p>'
        '<p><b>局限</b>：历史统计与回测只说明过去，不代表未来收益，也不构成投资建议；'
        '公开资料仅作补充，与定期报告口径冲突时以定期报告与本地库为准。</p>'
        '</div>' + render_glossary() + '</div>'
    )


def render_page(
    cid: str,
    tag: str,
    heading: str,
    mini: str,
    body: str,
    prev_id: str,
    next_id: str,
) -> str:
    """每页五件套外壳（design.md §2.1）：页头 → 内容 → 小结框（判断收口）→ 翻页。"""
    return (
        f'<section id="{_e(cid)}" data-page="{_e(cid)}">'
        f'<p class="sec-tag">{_e(tag)}</p><h2>{_e(heading)}</h2>'
        + body
        + render_mini(mini)
        + render_pager(prev_id, next_id)
        + '</section>'
    )


__all__ = [
    'BETA_LABELS',
    'WINDOWS',
    '_e',
    '_fmt',
    '_pct',
    '_signed_class',
    'highlight_text',
    'render_annual_table',
    'render_appendix',
    'render_beta_table',
    'render_glossary',
    'render_judgement_cards',
    'render_key_numbers',
    'render_mini',
    'render_mini_box',
    'render_opinion_map',
    'render_page',
    'render_pager',
    'render_quadrants',
    'render_review_list',
    'render_src',
    'render_window_switch',
]
