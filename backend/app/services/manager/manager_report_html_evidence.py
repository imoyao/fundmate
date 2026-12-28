# -*- coding: utf-8 -*-
"""单文件报告的「证据核对」页渲染（#4177 / P4）。

把 P0 #4165 已算出的六个事实维度如实呈现，让每条判断都能回溯到持仓、
规模、同类分位与季报原文。本模块**只做展示，不做任何二次计算**：

- 数字全部来自 fact bundle 既有字段，缺值一律 `—` + `reason`，不填 0、不估算；
- 每块带 `coverage` 徽标与来源行，不可用块显式说明缺哪块数据；
- 涨红跌绿沿用 `_signed_class`，同类分位只给数值不做好坏染色；
- 所有动态文本走 `_e` 转义，供离线 HTML 与打印 PDF 共用。
"""

from __future__ import annotations

from typing import Any, Dict, List

from app.services.manager.manager_report_html_components import (
    _e,
    _fmt,
    _pct,
    _signed_class,
    render_mini,
    render_src,
)

COVERAGE_LABELS = {
    'available': '可核对',
    'partial': '部分可核对',
    'unavailable': '无数据',
}
COVERAGE_CLASSES = {
    'available': 'is-avail',
    'partial': 'is-part',
    'unavailable': 'is-none',
}

_EVIDENCE_TITLES = (
    ('holdings_detail', '① 持仓明细与行业集中度'),
    ('scale_capacity', '② 规模路径与容量'),
    ('holder_structure', '③ 持有人结构'),
    ('profit_fees', '④ 财务利润与费用'),
    ('peer_quantiles', '⑤ 同类参照系分位'),
    ('evidence_anchors', '⑥ 季报原文证据锚点'),
)


def _as_dict(value: Any) -> Dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _money(value: Any) -> str:
    """定期报告金额（元），缺值为 `—`，不填 0。"""
    if value is None or not isinstance(value, (int, float)):
        return '—'
    return f'{value:,.2f}'


def _cov_badge(block: Dict[str, Any]) -> str:
    code = block.get('coverage') or 'unavailable'
    label = COVERAGE_LABELS.get(code, '无数据')
    cls = COVERAGE_CLASSES.get(code, 'is-none')
    return f'<span class="cov {cls}">{_e(label)}</span>'


def _panel(title: str, block: Dict[str, Any], mini: str, source: str, body: str) -> str:
    """证据块统一外壳：标题 + coverage 徽标 + 读图卡 + 内容 + 来源。"""
    return (
        '<div class="panel ev"><div class="ph">'
        f'<span class="pt">{_e(title)}</span>{_cov_badge(block)}</div>'
        + render_mini(mini)
        + body
        + render_src(source)
        + '</div>'
    )


def _missing(block: Dict[str, Any], source: str) -> str:
    reason = block.get('reason') or block.get('statement_reason') or '本地无对应数据源'
    return (
        '<p class="cap">'
        + _e(reason)
        + '</p><p class="cap">缺失字段保持为空，不以 0 或估算值回填。</p>'
        + render_src(source)
    )


def _kv_table(headers: List[str], rows: List[List[str]], *, numeric_from: int = 1) -> str:
    if not rows:
        return ''
    num_cls = ' class="n"'
    head = ''.join(f'<th{num_cls if idx >= numeric_from else ""}>{_e(text)}</th>' for idx, text in enumerate(headers))
    body = ''.join(
        '<tr>'
        + ''.join(f'<td{num_cls if idx >= numeric_from else ""}>{cell}</td>' for idx, cell in enumerate(row))
        + '</tr>'
        for row in rows
    )
    return '<table data-sortable><thead><tr>' + head + '</tr></thead><tbody>' + body + '</tbody></table>'


def _holdings_rows(block: Dict[str, Any]) -> str:
    holdings = _as_dict(block.get('holdings'))
    top = holdings.get('top_holdings') or []
    if not top:
        return ''
    rows = [
        [
            _e(item.get('rank') or idx + 1),
            _e(item.get('stock_name') or item.get('stock_code') or '—'),
            _e(item.get('stock_code') or '—'),
            _pct(item.get('ratio_in_nv'), 2),
        ]
        for idx, item in enumerate(top)
    ]
    note = (
        f'报告期 {_e(holdings.get("period"))} · '
        f'披露 {_e(holdings.get("stock_count"))} 只 · '
        f'前十大合计 {_pct(holdings.get("top10_ratio"), 2)}'
    )
    return f'<h3>前十大重仓</h3><p class="cap">{note}</p>' + _kv_table(['排名', '股票', '代码', '占净值比'], rows)


def _industry_rows(block: Dict[str, Any]) -> str:
    industry = _as_dict(block.get('industry'))
    if not industry.get('available'):
        return '<p class="cap">行业集中度：' + _e(industry.get('reason') or '无行业配置披露') + '</p>'
    items = (industry.get('items') or [])[:8]
    rows = [
        [_e(item.get('industry_name') or item.get('industry_code') or '—'), _pct(item.get('ratio_in_nv'), 2)]
        for item in items
    ]
    head = (
        f'{_e(industry.get("scheme_label") or industry.get("scheme"))} · '
        f'{_e(industry.get("report_period"))} · CR3 {_fmt(industry.get("cr3"), 2)}% · '
        f'CR5 {_fmt(industry.get("cr5"), 2)}% · HHI {_fmt(industry.get("hhi"), 4)}'
    )
    return '<h3>行业集中度</h3><p class="cap">' + head + '</p>' + _kv_table(['行业', '占净值比'], rows)


def _turnover_and_deviation(block: Dict[str, Any]) -> str:
    overlap = _as_dict(block.get('overlap'))
    dev = _as_dict(block.get('benchmark_deviation'))
    parts = ['<div class="ev-pair">']
    ov_text = (
        f'{_e(overlap.get("prev_period"))} → {_e(overlap.get("latest_period"))} 前十大重合 '
        f'{_e(overlap.get("overlap_count"))} / {_e(max(overlap.get("latest_count") or 0, overlap.get("prev_count") or 0))}'
        f'（{_fmt(overlap.get("overlap_ratio"), 1)}%）'
        if overlap.get('available')
        else '重合度：' + _e(overlap.get('reason') or '仅一期披露')
    )
    dev_text = (
        f'重仓同期加权超额 {_pct(dev.get("weighted_excess_pct"), 2, True)}'
        f'（覆盖 {_e(dev.get("covered"))} / {_e(dev.get("total"))} 只）'
        if dev.get('available')
        else '基准偏离：' + _e(dev.get('reason') or '无行情覆盖')
    )
    parts.append('<p class="cap">' + ov_text + '</p>')
    parts.append('<p class="cap">' + dev_text + '</p></div>')
    return ''.join(parts)


def render_holdings_detail(fact: Dict[str, Any]) -> str:
    block = _as_dict(fact.get('holdings_detail'))
    if not block.get('available'):
        source = 'P0 事实层 · fund_holdings / fund_industry_allocs'
        return _panel(
            '① 持仓明细与行业集中度', block, '持仓或行业披露缺失，保持空白不估算。', source, _missing(block, source)
        )
    mini = (
        f'最新披露前十大占净值比 {_pct(_as_dict(block.get("holdings")).get("top10_ratio"), 2)}；'
        '重合度与基准偏离按各自口径单独标注，缺覆盖不填 0。'
    )
    source = 'P0 事实层 · ' + _e(block.get('basis_note'))
    body = _holdings_rows(block) + _industry_rows(block) + _turnover_and_deviation(block)
    return _panel('① 持仓明细与行业集中度', block, mini, source, body)


def _scale_rows(block: Dict[str, Any]) -> str:
    series = block.get('series') or []
    if not series:
        return ''
    rows = [
        [
            _e(point.get('report_date')),
            _fmt(point.get('net_assets_yi'), 4),
            _fmt(point.get('total_shares_yi'), 4),
            f'<span class="{_signed_class(point.get("qoq_growth_pct"))}">'
            + _pct(point.get('qoq_growth_pct'), 2, True)
            + '</span>',
        ]
        for point in series
    ]
    return '<h3>季度规模路径</h3>' + _kv_table(['报告期', '净资产（亿元）', '份额（亿份）', '环比'], rows)


def _signal_rows(block: Dict[str, Any]) -> str:
    signals = block.get('capacity_signals') or []
    if not signals:
        return ''
    rows = []
    for sig in signals:
        triggered = sig.get('triggered')
        flag = '—' if triggered is None else ('触发' if triggered else '未触发')
        observed = _pct(sig.get('observed'), 2, True) if sig.get('observed') is not None else '—'
        rows.append(
            [
                _e(sig.get('label')),
                observed,
                _pct(sig.get('threshold'), 2),
                flag,
                _e(sig.get('reason') or '—'),
            ]
        )
    return '<h3>容量约束信号</h3>' + _kv_table(['信号', '观测值', '阈值', '状态', '说明'], rows, numeric_from=1)


def render_scale_capacity(fact: Dict[str, Any]) -> str:
    block = _as_dict(fact.get('scale_capacity'))
    source = 'P0 事实层 · ' + _e(block.get('basis_note'))
    if not block.get('available'):
        return _panel('② 规模路径与容量', block, '规模历史缺失，不做容量推断。', source, _missing(block, source))
    growth = _as_dict(block.get('growth'))
    mini = (
        f'最新一期 {_e(block.get("latest_period"))} 净资产 '
        f'{_fmt(block.get("latest_net_assets_yi"), 2)} 亿元；'
        f'环比 {_pct(growth.get("qoq_pct"), 2, True)}，同比 {_pct(growth.get("yoy_pct"), 2, True)}。'
    )
    return _panel(
        '② 规模路径与容量',
        block,
        mini,
        source,
        _scale_rows(block) + _signal_rows(block),
    )


def render_holder_structure(fact: Dict[str, Any]) -> str:
    block = _as_dict(fact.get('holder_structure'))
    source = 'P0 事实层 · ' + _e(block.get('basis'))
    if block.get('available'):
        mgr_holding = _as_dict(block.get('manager_holding'))
        exec_holding = _as_dict(block.get('executive_holding'))
        rows = [
            ['机构持有比例', _pct(block.get('institution_ratio'))],
            ['个人持有比例', _pct(block.get('retail_ratio'))],
            ['基金经理自持', _pct(block.get('manager_holding_ratio'))],
            ['基金经理自持区间', _e(mgr_holding.get('range_text') or '—')],
            ['高管 / 投研负责人持有区间', _e(exec_holding.get('range_text') or '—')],
            ['内部员工持有比例', _pct(block.get('employee_holding_ratio'))],
            ['内部员工持有份额', _fmt(block.get('employee_shares'))],
            ['持有人户数', _fmt(block.get('holder_accounts'), 0)],
            ['户均份额', _fmt(block.get('avg_shares_per_account'))],
            ['过去一年盈利投资者占比', _pct(block.get('profitable_investor_ratio'))],
        ]
        body = (
            '<p class="cap">'
            + _e(block.get('period'))
            + ' 定期报告持有人结构；'
            + _e(block.get('manager_holding_reason') or block.get('reason'))
            + '</p>'
            + _kv_table(['持有人类型 / 扩展指标', '数值'], rows)
        )
        return _panel(
            '③ 持有人结构',
            block,
            '定期报告持有人结构（机构 / 个人 / 内部员工）与正文扩展指标；基金经理自持仅按万份区间披露，不折算占比。',
            source,
            body,
        )
    body = (
        '<div class="ev-pair">'
        '<p class="cap">机构占比 / 个人占比 / 经理自持 / 内部员工持有：均为空。</p>'
        + _missing(block, source)
        + '</div>'
    )
    return _panel(
        '③ 持有人结构',
        block,
        '本地无半年报 / 年报持有人结构数据源，全部字段留空。',
        source,
        body,
    )


def render_profit_fees(fact: Dict[str, Any]) -> str:
    block = _as_dict(fact.get('profit_fees'))
    source = 'P0 事实层 · ' + _e(block.get('basis'))
    fees = _as_dict(block.get('fees'))
    actual = _as_dict(block.get('actual_fees'))
    if actual:
        profit_rows = [
            ['本期利润（净利润）', _money(block.get('period_profit'))],
            ['已实现收益（投资收益）', _money(block.get('realized_profit'))],
            ['公允价值变动收益', _money(block.get('fair_value_change'))],
            ['交易费用率', _pct(block.get('trading_fee_ratio'), 4)],
        ]
        actual_rows = [
            ['管理人报酬', _money(actual.get('management_fee'))],
            ['托管费', _money(actual.get('custody_fee'))],
            ['销售服务费', _money(actual.get('sales_service_fee'))],
            ['交易费用', _money(actual.get('trading_fee'))],
        ]
        fee_rows = [
            ['管理费', _pct(fees.get('management_fee_pct'), 4)],
            ['托管费', _pct(fees.get('custody_fee_pct'), 4)],
            ['销售服务费', _pct(fees.get('sales_service_fee_pct'), 4)],
            ['合计年化费率', _pct(fees.get('total_operating_fee_pct'), 4)],
        ]
        body = (
            '<p class="cap">' + _e(block.get('period')) + ' 定期报告利润表（单位：元）；'
            '利润表、本期实际计提与年化费率快照分口径列示。</p>'
            '<h3>利润表关键科目</h3>'
            + _kv_table(['科目', '金额 / 比率'], profit_rows)
            + '<h3>本期实际计提（元）</h3>'
            + _kv_table(['费用项', '金额'], actual_rows)
            + '<h3>运作费率快照（年化）</h3>'
            + _kv_table(['费率项', '年化费率'], fee_rows)
            + ('<p class="cap">' + _e(block.get('reason')) + '</p>' if block.get('reason') else '')
        )
        return _panel(
            '④ 财务利润与费用',
            block,
            '定期报告利润与本期实际计提金额（元）；与年化费率快照分列，不混用。',
            source,
            body,
        )
    if not fees:
        return _panel('④ 财务利润与费用', block, '利润与费率数据均缺失，不估算。', source, _missing(block, source))
    rows = [
        ['管理费', _pct(fees.get('management_fee_pct'), 4)],
        ['托管费', _pct(fees.get('custody_fee_pct'), 4)],
        ['销售服务费', _pct(fees.get('sales_service_fee_pct'), 4)],
        ['合计年化费率', _pct(fees.get('total_operating_fee_pct'), 4)],
    ]
    mini = '利润类字段无定期报告数据源，保持为空；仅展示 fee_ratios 费率快照，不等同本期实际计提金额。'
    body = (
        '<p class="cap">本期利润 / 已实现收益 / 公允价值变动 / 交易费用率：'
        + _e(block.get('statement_reason'))
        + '</p><h3>运作费率快照</h3>'
        + _kv_table(['费率项', '年化费率'], rows)
        + ('<p class="cap">' + _e(fees.get('reason')) + '</p>' if fees.get('reason') else '')
    )
    return _panel('④ 财务利润与费用', block, mini, source, body)


def _peer_metric_rows(block: Dict[str, Any]) -> str:
    metrics = _as_dict(block.get('metrics'))
    labels = [
        ('annual_return', '年化收益'),
        ('max_drawdown', '最大回撤'),
        ('annual_volatility', '年化波动率'),
        ('size', '基金规模（亿元）'),
    ]
    rows = []
    for key, label in labels:
        stat = _as_dict(metrics.get(key))
        value = _pct(stat.get('value'), 2) if key != 'size' else _fmt(stat.get('value'), 4)
        pct = _fmt(stat.get('percentile'), 2)
        rows.append(
            [
                label,
                value,
                pct + '%' if stat.get('available') else '—',
                _e(stat.get('pool_size') or '—'),
                _e(stat.get('reason') or '—'),
            ]
        )
    return _kv_table(['指标', '自身值', '同类分位', '样本量', '说明'], rows, numeric_from=1)


def render_peer_quantiles(fact: Dict[str, Any]) -> str:
    block = _as_dict(fact.get('peer_quantiles'))
    source = 'P0 事实层 · ' + _e(block.get('basis'))
    if not block.get('available'):
        return _panel('⑤ 同类参照系分位', block, '同类池或风险快照不足，不给分位。', source, _missing(block, source))
    definition = _as_dict(block.get('peer_definition'))
    mini = (
        f'同类为 {_e(definition.get("fund_type_name") or definition.get("fund_type_id"))}'
        f'（{_e(definition.get("basis"))}，样本不足不给分位）；分位为升序位置，只给数值不做好坏染色。'
    )
    return _panel('⑤ 同类参照系分位', block, mini, source, _peer_metric_rows(block))


def render_evidence_anchors(fact: Dict[str, Any]) -> str:
    block = _as_dict(fact.get('evidence_anchors'))
    source = 'P0 事实层 · ' + _e(block.get('basis_note'))
    if not block.get('available'):
        return _panel('⑥ 季报原文证据锚点', block, '无季报原文对账快照，不臆造引句。', source, _missing(block, source))
    src = _as_dict(block.get('source'))
    anchor_list = block.get('anchors') or []
    origin = (
        f'来源：{_e(src.get("report_date"))} · {_e(src.get("report_type"))} · '
        f'{_e(src.get("fund_name") or src.get("fund_code"))} · {_e(src.get("data_source"))}'
    )
    items = ''.join(
        '<div class="ev-quote"><p class="cap">'
        + _e(a.get('industry') or a.get('node_type') or '原文摘录')
        + (' · 引句已定位' if a.get('quote_matched') else ' · 引句未定位')
        + '</p><blockquote>'
        + _e(a.get('quote'))
        + '</blockquote></div>'
        for a in anchor_list
    )
    body = (
        '<p class="cap">'
        + origin
        + (' · ' + _e(src.get('title_note')) if src.get('title_note') else '')
        + '</p>'
        + (items or '<p class="cap">' + _e(block.get('reason') or '快照可用但无可定位引句') + '</p>')
    )
    return _panel(
        '⑥ 季报原文证据锚点',
        block,
        f'摘录自季报原文的可定位引句，共 {len(anchor_list)} 条；公告标题上游未提供时如实留空。',
        source,
        body,
    )


_RENDERERS = (
    render_holdings_detail,
    render_scale_capacity,
    render_holder_structure,
    render_profit_fees,
    render_peer_quantiles,
    render_evidence_anchors,
)


def render_evidence_section(fact: Dict[str, Any]) -> str:
    """装配「证据核对」页正文：六维度按固定顺序渲染，缺失块也如实占位。"""
    panels = [renderer(fact) for renderer in _RENDERERS]
    coverage = [_as_dict(fact.get(key)).get('coverage') or 'unavailable' for key, _ in _EVIDENCE_TITLES]
    available = sum(1 for c in coverage if c == 'available')
    partial = sum(1 for c in coverage if c == 'partial')
    missing = sum(1 for c in coverage if c == 'unavailable')
    summary = (
        f'六项证据中 {available} 项可核对、{partial} 项部分可核对、{missing} 项无数据；'
        '缺失项保留原因，不以 0 或估算值补齐。'
    )
    from app.services.manager.manager_report_html_evidence_deep import render_evidence_deep_section  # noqa: PLC0415

    return (
        render_mini(summary) + '<div class="ev-list">' + ''.join(panels) + render_evidence_deep_section(fact) + '</div>'
    )


__all__ = [
    'COVERAGE_LABELS',
    'render_evidence_anchors',
    'render_evidence_section',
    'render_holder_structure',
    'render_holdings_detail',
    'render_peer_quantiles',
    'render_profit_fees',
    'render_scale_capacity',
]
