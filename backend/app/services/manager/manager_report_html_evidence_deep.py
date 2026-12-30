# -*- coding: utf-8 -*-
"""P6-2 证据深化页渲染：产品矩阵 / 两块独立收益口径卡片 / 言行判定 / 持仓分层（#4195）。

与 `manager_report_html_evidence.py` 同口径：只读展示，不做二次计算；
缺值一律 `—` + `reason`，不填 0、不估算；涨红跌绿沿用 `_signed_class`；
基金层面资金加权与用户账户 XIRR 是两块独立卡片，口径说明分开。
"""

from __future__ import annotations

from typing import Any, Dict

from app.services.manager.manager_report_html_components import (
    _e,
    _fmt,
    _pct,
    _signed_class,
    render_src,
)
from app.services.manager.manager_report_html_evidence import (
    _as_dict,
    _kv_table,
    _missing,
    _panel,
)


def render_product_matrix(fact: Dict[str, Any]) -> str:
    block = _as_dict(fact.get('product_matrix'))
    source = 'P6-2 事实层 · ' + _e(block.get('basis'))
    rows_in = block.get('rows') or []
    if not rows_in:
        return _panel('⑦ 在管产品横向矩阵', block, '无在管基金候选，矩阵留空。', source, _missing(block, source))
    rows = [
        [
            _e(r.get('fund_code') or '—'),
            _e(r.get('fund_name') or '—'),
            _pct(r.get('tenure_annual_return'), 2, True),
            _pct(r.get('max_drawdown'), 2),
            _fmt(r.get('net_assets_yi'), 2),
            _pct(r.get('equity_position_ratio'), 2),
            _pct(r.get('institution_ratio'), 2),
            _e(r.get('manager_holding_range') or '—'),
            _pct(r.get('total_operating_fee_pct'), 4),
            _fmt(r.get('peer_return_percentile'), 1),
        ]
        for r in rows_in
    ]
    mini = (
        f'在管基金 {len(rows_in)} 只；A/C 份额按独立代码列示、不合并；'
        '股票仓位等字段无源保持「—」+ reason，分位只给数值不做好坏染色。'
    )
    notes = ''.join(
        '<p class="cap">' + _e(r.get('fund_code')) + '：' + _e(r.get('reason')) + '</p>'
        for r in rows_in
        if r.get('reason')
    )
    body = (
        '<p class="cap">'
        + _e(block.get('unavailable_reason'))
        + '</p>'
        + _kv_table(
            [
                '代码',
                '基金',
                '任期年化',
                '最大回撤',
                '规模（亿元）',
                '股票仓位',
                '机构占比',
                '经理自持区间',
                '年化费率',
                '同类分位',
            ],
            rows,
            numeric_from=2,
        )
        + notes
    )
    return _panel('⑦ 在管产品横向矩阵', block, mini, source, body)


def render_fund_return_caliber(fact: Dict[str, Any]) -> str:
    """独立卡片 A：基金层面持有人整体收益口径。"""
    block = _as_dict(fact.get('fund_return_caliber'))
    source = 'P6-2 事实层 · ' + _e(block.get('basis'))
    if not block.get('available'):
        return _panel(
            '⑧ 基金层面收益口径',
            block,
            '基金层面资金加权 / 时间加权 / 盈利投资者占比均无源，保持空白。',
            source,
            _missing(block, source),
        )
    weighted = block.get('weighted_avg_nav_profit_rate')
    growth = block.get('nav_growth_rate')
    gap = block.get('holder_return_gap_pp')
    scale = _as_dict(block.get('scale_decomposition'))
    rows = [
        ['本期加权平均净值利润率（资金加权近似）', _pct(weighted, 2, True)],
        ['本期基金份额净值增长率（时间加权）', _pct(growth, 2, True)],
        [
            '持有人收益 − 净值增长（百分点）',
            '—' if gap is None else f'{_fmt(gap, 2, True)} 个百分点',
        ],
        ['过去一年盈利投资者占比', _pct(block.get('profitable_investor_ratio'), 2)],
        ['期初净资产（亿元）', _fmt(scale.get('begin_net_assets_yi'), 4)],
        [
            '本期利润（亿元）',
            _fmt(
                (scale.get('period_profit_yuan') or 0) / 1e8 if scale.get('period_profit_yuan') is not None else None, 4
            ),
        ],
        ['净申赎倒轧（亿元）', _fmt(scale.get('net_subscription_implied_yi'), 4)],
        ['期末净资产（亿元）', _fmt(scale.get('end_net_assets_yi'), 4)],
    ]
    mini = (
        f'报告期 {_e(block.get("period") or "—")}；'
        f'资金加权近似 {_pct(weighted, 2, True)} 与份额净值增长率 {_pct(growth, 2, True)} 分列；'
        + _e(block.get('holder_return_gap_interpretation'))
        + ' 口径为基金持有人整体，与用户账户 XIRR 分母不同。'
    )
    body = _kv_table(['指标', '数值'], rows) + (
        '<p class="cap">' + _e(scale.get('reason')) + '</p>' if scale.get('reason') else ''
    )
    return _panel('⑧ 基金层面收益口径', block, mini, source, body)


def render_account_return_caliber(fact: Dict[str, Any]) -> str:
    """独立卡片 B：用户账户层面 XIRR（不进共享缓存）。"""
    block = _as_dict(fact.get('account_return_caliber'))
    source = 'P6-2 事实层 · ' + _e(block.get('basis'))
    if not block.get('available'):
        return _panel(
            '⑨ 用户账户 XIRR',
            block,
            '账户层面 XIRR 无源或当前账户未持有该基金，显式留空，不以 0 冒充。',
            source,
            '<p class="cap">' + _e(block.get('reason') or '当前家庭账户无对应现金流') + '</p>' + render_src(source),
        )
    xirr = block.get('xirr')
    mini = (
        f'账户层面资金加权年化 {_pct(xirr, 2, True)}（现金流 {_e(block.get("cashflow_count"))} 笔）；'
        '仅统计本家庭账户持有该基金的现金流，与基金层面持有人整体收益口径分开。'
    )
    rows = [
        ['年化资金加权（XIRR）', f'<span class="{_signed_class(xirr)}">' + _pct(xirr, 2, True) + '</span>'],
        ['现金流笔数', _e(block.get('cashflow_count'))],
        ['统计口径', '本家庭账户跨账户合并现金流与当前市值'],
    ]
    return _panel('⑨ 用户账户 XIRR', block, mini, source, _kv_table(['项目', '数值'], rows))


def render_say_do_verdicts(fact: Dict[str, Any]) -> str:
    block = _as_dict(fact.get('say_do_verdicts'))
    source = 'P6-2 事实层 · ' + _e(block.get('basis'))
    rows_in = block.get('rows') or []
    if not rows_in:
        return _panel('⑩ 言行一致性判定表', block, '无季报原文对账快照，不臆造判定。', source, _missing(block, source))
    rows = [
        [
            _e(r.get('industry') or '—'),
            _e(r.get('verdict') or '未验证'),
            _e(r.get('reason') or '—'),
            _e((r.get('quote') or '')[:160]),
        ]
        for r in rows_in
    ]
    mini = (
        f'逐条判定 {len(rows_in)} 条季报原文锚点：'
        '已验证 / 部分成立 / 报告有数字正文未解释 / 未验证；'
        '判定来自确定性规则，引句原文随行可回溯。'
    )
    body = _kv_table(['行业 / 节点', '判定', '依据', '原文引句'], rows, numeric_from=99)
    return _panel('⑩ 言行一致性判定表', block, mini, source, body)


def render_holding_layers(fact: Dict[str, Any]) -> str:
    block = _as_dict(fact.get('holding_layers'))
    source = 'P6-2 事实层 · ' + _e(block.get('basis'))
    if not block.get('available'):
        return _panel(
            '⑪ 持仓分层与交易纪律', block, '最新报告期无持仓明细，保持空白。', source, _missing(block, source)
        )
    rows = [
        ['报告期', _e(block.get('period') or '—')],
        ['有效持仓数', _e(block.get('effective_count') if block.get('effective_count') is not None else '—')],
        ['疑似打新碎股数', _e(block.get('fragment_count') if block.get('fragment_count') is not None else '—')],
        ['买卖与期末持仓加权 PB', _e(block.get('weighted_pb') or '—')],
        ['卖出兑现盈亏率', _pct(block.get('sell_realized_pnl_rate'), 2)],
        ['年化单边换手', _pct(block.get('annualized_side_turnover_pct'), 2)],
        ['买卖估值单调性', _e(block.get('valuation_monotonicity') or '—')],
    ]
    fragments = block.get('fragments') or []
    frag_note = (
        '<p class="cap">疑似碎股：'
        + '、'.join(_e(f.get('stock_name') or f.get('stock_code') or '—') for f in fragments)
        + '</p>'
        if fragments
        else '<p class="cap">最新披露无占净值比低于阈值的疑似碎股。</p>'
    )
    body = (
        _kv_table(['项目', '数值'], rows)
        + frag_note
        + ('<p class="cap">' + _e(block.get('unavailable_reason')) + '</p>' if block.get('unavailable_reason') else '')
    )
    return _panel(
        '⑪ 持仓分层与交易纪律', block, '有效持仓与疑似打新碎股按披露占比区分；估值与兑现盈亏率无源留空。', source, body
    )


_RENDERERS = (
    render_product_matrix,
    render_fund_return_caliber,
    render_account_return_caliber,
    render_say_do_verdicts,
    render_holding_layers,
)


def render_evidence_deep_section(fact: Dict[str, Any]) -> str:
    """装配 P6-2 的五块（含两块独立收益口径卡片），缺失块也如实占位。"""
    return ''.join(renderer(fact) for renderer in _RENDERERS)


__all__ = [
    'render_account_return_caliber',
    'render_evidence_deep_section',
    'render_fund_return_caliber',
    'render_holding_layers',
    'render_product_matrix',
    'render_say_do_verdicts',
]
