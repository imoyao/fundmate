# -*- coding: utf-8 -*-
"""基金经理对比的组装器（#1969 §10.4）。

从 ``product_compare.py`` 拆出，理由有二：

1. ``product_compare.py`` 已接近 800 行体量闸门（``scripts/guard_service_size.py``），
   再往里加经理分位 / 代表作走势会顶破；
2. 经理对比有一批**只属于它**的口径（代表作代理走势、代表作内链、同类分位块），
   放在这里比混在「三品类组装器」里更容易读。

纪律与主模块一致：只呈现事实、逐项标优/接近、不打分不排序（D112）。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

from loguru import logger
from sqlalchemy.orm import Session

from app.services.product import product_compare_trend
from app.services.product.product_compare_helpers import RISK_ROWS
from app.services.product.product_compare_helpers import block as _block
from app.services.product.product_compare_helpers import direction_flag as _direction_flag
from app.services.product.product_compare_helpers import facts_row as _facts_row
from app.services.product.product_compare_helpers import num as _num
from app.services.product.product_compare_helpers import safe_blocks as _safe_blocks
from app.services.product.product_compare_helpers import table_row as _table_row
from app.services.product.product_compare_helpers import trend_block as _trend_block

#: 同类分位块的行（与旧内联「经理横向对比」同一批指标；方向一律越大越好）
PERCENTILE_ROWS: Sequence[tuple] = (
    ('annual_return', '年化收益'),
    ('ret_1y', '近1年'),
    ('annual_volatility', '年化波动'),
    ('max_drawdown', '最大回撤'),
    ('sharpe', '夏普'),
    ('calmar', '卡玛'),
    ('win_rate', '胜率'),
)

#: 代表作代理走势的口径说明（放进 caveats，不让用户误以为是经理本人业绩）
REPRESENTATIVE_PROXY_CAVEAT = '基金经理走势以代表作基金净值代理，不代表经理全任期业绩'


def assemble_manager(
    db: Session,
    symbols: Sequence[str],
    *,
    range_key: str = '1Y',
    **_unused: Any,
) -> Dict[str, Any]:
    """经理品类组装器：列信息 + 身份/风险/分位/风格/重叠 + 代表作代理走势。"""
    from app.services.manager.manager_code import bare_manager_code
    from app.services.manager.manager_compare import build_manager_compare

    data = build_manager_compare(db, list(symbols))
    managers = data['managers']
    # 列 key 回填「入参 token」：manager 侧的入参可能是 `MGR_xxx` 也可能是裸码，
    # 前端篮子存的是它自己传的那个形态——回传原始 token，移除才命中同一格。
    token_by_code = {bare_manager_code(raw): raw for raw in symbols}
    columns = [
        {
            'key': token_by_code.get(m['mgr_code'], m['mgr_code']),
            'name': m['name'],
            # 内部 mgr_code 不作为可见代码下发（§10.4：页面上不出现内部 ID）；
            # 展示代码位留给公司（type_label），移除仍按 key 命中。
            # 公司缺失给 None（不兜底「基金经理」：与页标题同义，槽位会渲染成废话）
            'code': None,
            'type_label': m.get('company') or None,
            'representative_name': (m.get('representative') or {}).get('fund_name'),
            'badges': [],
            'asset_type': 'manager',
        }
        for m in managers
    ]
    blocks = _safe_blocks(
        [
            lambda: _manager_identity_block(managers),
            lambda: _manager_risk_block(managers, data['comparison_basis']),
            lambda: _manager_percentile_block(managers),
            lambda: _manager_style_block(managers),
            lambda: _manager_overlap_block(managers, data['overlaps']),
        ]
    )
    caveats = list(data['caveats'])
    caveats.append(REPRESENTATIVE_PROXY_CAVEAT)
    if range_key == 'ALL':
        caveats.append('「全部」以代表作可用历史展示；缺失段不代表经理任职业绩的起点')
    # 经理列 key 回填映射（mgr_code → 入参 token）：pending 下发用列 key，前端才能对上格
    token_by_mgr = {m['mgr_code']: token_by_code.get(bare_manager_code(m['mgr_code']), m['mgr_code']) for m in managers}
    pending_keys = [token_by_mgr[c] for c in (data.get('score_pending') or []) if c in token_by_mgr]
    pending_keys += [token_by_mgr[c] for c in (data.get('metrics_pending') or []) if c in token_by_mgr]
    return {
        'basis': data['comparison_basis'],
        'columns': columns,
        'blocks': blocks,
        'trend': _manager_trend(db, managers, columns, range_key),
        'caveats': caveats,
        'sources': ['managers', 'fund_managers', 'fund_holdings', 'fund_risk_metrics', 'daily_worth'],
        'as_of': None,
        # 本轮派发后台回填的列 key（#4305：评分懒加载在 #4310、代表作指标在 #4308）
        'pending_keys': pending_keys,
    }


def _manager_score_cell(score: Optional[Dict[str, Any]]) -> Optional[str]:
    """华泰综合评分事实文本：百分位 + 同类排名（#4304/#4305）。缺值/异常一律 None 显「—」。"""
    if not isinstance(score, dict) or score.get('percent') is None:
        return None
    try:
        pct = float(score['percent'])
    except (TypeError, ValueError):
        return None
    rank, peer = score.get('rank'), score.get('peer_count')
    if isinstance(rank, int) and isinstance(peer, int) and peer > 0:
        return f'同类前 {100 - pct:.0f}%（{rank}/{peer}）'
    return f'同类 {pct:.1f} 分位'


def _manager_identity_block(managers: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """身份与代表作：公司、规模、资历、在管数、最佳回报、代表作（可跳详情）。"""
    representative_row = _facts_row(
        'representative',
        '代表作',
        [(m.get('representative') or {}).get('fund_name') for m in managers],
    )
    # 代表作内链：与 values 同序，缺代表作给 None（前端仅对非空项渲染链接）
    representative_row['links'] = [
        (
            {'asset_type': 'fund', 'symbol': (m.get('representative') or {}).get('fund_code')}
            if (m.get('representative') or {}).get('fund_code')
            else None
        )
        for m in managers
    ]
    rows = [
        _facts_row('company', '基金公司', [m.get('company') for m in managers]),
        _facts_row('scale', '在管规模', [(m.get('scale_display') or {}).get('text') for m in managers]),
        _facts_row('tenure', '从业年限', [(m.get('tenure_display') or {}).get('text') for m in managers]),
        _facts_row(
            'fund_count',
            '在管基金数',
            [f'{m.get("fund_count")} 只' if m.get('fund_count') else None for m in managers],
        ),
        _facts_row(
            'best_return',
            '最佳回报',
            [(m.get('best_return_display') or {}).get('text') for m in managers],
        ),
        representative_row,
        # 华泰综合评分（上游同类百分位记录，非自算；缺快照显「—」，懒加载后台补 #4304）
        _facts_row('htbr_score', '华泰综合评分', [_manager_score_cell(m.get('htbr_score')) for m in managers]),
    ]
    return _block('identity', '身份与代表作', 'table', rows=rows)


def _manager_risk_block(managers: Sequence[Dict[str, Any]], basis: str) -> Dict[str, Any]:
    """代表作风险：同类可直比绝对值；跨类只比分位（本块不下发优/接近）。"""
    rows = []
    for key, label, unit in RISK_ROWS:
        values = [_num(((m.get('risk') or {}).get('metrics') or {}).get(key)) for m in managers]
        direction = _direction_flag(key)
        row = _table_row(key, label, unit, values, direction)
        if basis != 'absolute':
            row['verdict'] = [None] * len(values)
        rows.append(row)
    caveats = [] if basis == 'absolute' else ['跨类型时绝对值不可直比，优/接近请看「同类分位」块']
    return _block('risk', '代表作风险', 'table', rows=rows, caveats=caveats)


def _manager_percentile_block(managers: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """同类分位：代表作的同类内百分位（越大越好，样本不足给「—」）。

    旧内联「经理横向对比」区块一直有这张表；统一对比页首版丢了它，
    跨类型时用户就只剩「绝对值不可比」一条死路（§10.4 补齐）。
    """
    rows = []
    for key, label in PERCENTILE_ROWS:
        values = []
        for manager in managers:
            raw = (manager.get('peer_percentiles') or {}).get(key)
            numeric = _num(raw)
            values.append(None if numeric is None else round(numeric, 1))
        rows.append(_table_row(key, label, '%', values, 'higher'))
    return _block(
        'percentiles',
        '同类分位',
        'table',
        rows=rows,
        caveats=['同类样本不足（少于 5 只）的指标不下发分位，显示「—」'],
    )


def _manager_style_block(managers: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    rows = [
        _facts_row(
            'style_dna',
            '风格 DNA',
            [' / '.join(lb.get('label', '') for lb in (m.get('style_labels') or [])) or None for m in managers],
        ),
        _facts_row('style_drift', '风格漂移', [_drift_text(m.get('style_drift')) for m in managers]),
    ]
    return _block('style', '风格', 'table', rows=rows)


def _drift_text(drift: Optional[Dict[str, Any]]) -> Optional[str]:
    if not drift or not drift.get('available'):
        return None
    head = f'{drift.get("first_dominant") or "—"} → {drift.get("latest_dominant") or "—"}'
    return f'{head}（切换 {drift.get("switch_count") or 0} 次）'


def _manager_overlap_block(managers: Sequence[Dict[str, Any]], overlaps: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    labels = [m['name'] for m in managers]
    codes = [m['mgr_code'] for m in managers]
    index = {code: i for i, code in enumerate(codes)}
    cells: List[List[Optional[float]]] = [[None] * len(codes) for _ in codes]
    for pair in overlaps:
        i = index.get(pair.get('mgr_code_a'))
        j = index.get(pair.get('mgr_code_b'))
        if i is None or j is None or not pair.get('available'):
            continue
        value = _num(pair.get('weighted_overlap'))
        cells[i][j] = value
        cells[j][i] = value
    return _block('overlap', '代表作重仓重叠（加权重叠 %）', 'matrix', labels=labels, cells=cells)


def _manager_trend(
    db: Session,
    managers: Sequence[Dict[str, Any]],
    columns: Sequence[Dict[str, Any]],
    range_key: str,
) -> Dict[str, Any]:
    """经理走势 = 代表作基金净值代理（含「全部」区间）。

    经理本身没有净值序列（``product_trend._NO_SERIES_TYPES``），但「代表作走势」
    对横向对比有价值；用它做代理并在 caveats / 图注里写明，避免被读成经理全任期业绩。
    """
    series = []
    for manager, column in zip(managers, columns):
        fund_code = (manager.get('representative') or {}).get('fund_code')
        if not fund_code:
            continue
        try:
            points = product_compare_trend.points_for(db, str(fund_code), 'fund', range_key)
        except Exception as exc:  # noqa: BLE001 — 单条线失败不该让整块缺席
            logger.warning(f'经理代表作走势取数失败 {fund_code}：{exc}')
            continue
        if points:
            series.append({'key': column['key'], 'points': points})
    trend = _trend_block(
        range_key,
        series,
        '所选基金经理缺少代表作净值序列，暂无法画走势（经理走势以代表作基金净值代理）',
    )
    trend['proxy'] = 'representative'
    return trend


def build_manager_trend(
    db: Session,
    symbols: Sequence[str],
    range_key: str,
) -> Dict[str, Any]:
    """只算经理代表作代理走势（切换区间时不重算身份/风险/重叠块）。"""
    from app.services.manager.manager_code import bare_manager_code
    from app.services.manager.manager_compare import build_manager_compare

    data = build_manager_compare(db, list(symbols))
    token_by_code = {bare_manager_code(raw): raw for raw in symbols}
    columns = [
        {
            'key': token_by_code.get(m['mgr_code'], m['mgr_code']),
            'name': m['name'],
            'code': None,
            'type_label': m.get('company') or None,
            'representative_name': (m.get('representative') or {}).get('fund_name'),
            'badges': [],
            'asset_type': 'manager',
        }
        for m in data['managers']
    ]
    return _manager_trend(db, data['managers'], columns, range_key)


__all__ = ['assemble_manager', 'build_manager_trend']
