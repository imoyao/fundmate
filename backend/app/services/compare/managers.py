# -*- coding: utf-8 -*-
"""基金经理对比块组装（#1969）：把 ``manager_compare`` 的出参换成「行 × 列」信封。

口径一行不改：直接调 ``manager.manager_compare.build_manager_compare``（它已经聚合了
代表作 / 风格 DNA / 风格漂移 / 风险快照 / 同类分位 / 重仓重叠），本模块只做
**形状转译**（``managers[]`` / ``overlaps[]`` → ``columns`` / ``blocks[]``）。
"""

from __future__ import annotations

from typing import Any, Dict, List, Sequence

from sqlalchemy.orm import Session

from app.services.compare.common import (
    RISK_ROWS,
    build_trend,
    make_row,
    matrix_payload,
    risk_block,
    safe_block,
)

CAVEATS = (
    '同一只基金的多位共管经理共享同一份代表作业绩与持仓，对比结果会重合',
    '重仓重叠度只在两边披露口径相同时计算（季报前十大 / 半年报全量不混算）',
    '「—」表示该项缺数据或算不出，不是 0，也不代表该项更差',
    '逐项只按指标方向标「优 / 接近」，不给总分、不排序、不构成投资建议',
)

SOURCES = ['managers / fund_managers / fund_holdings / fund_risk_metrics / fund_style_exposures']


def manager_columns(managers: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [
        {
            'key': col['mgr_code'],
            'name': col['name'],
            'code': col['mgr_code'],
            'type_label': col.get('company'),
            'badges': [b for b in [col.get('company'), col.get('mgr_type')] if b],
            'asset_type': 'manager',
        }
        for col in managers
    ]


def _tenure_years(col: Dict[str, Any]) -> Any:
    display = col.get('tenure_display') or {}
    value = display.get('years')
    return float(value) if isinstance(value, (int, float)) else None


def profile_block(managers: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    rows = [
        make_row('tenure_years', '从业年限', [_tenure_years(c) for c in managers], unit='年'),
        make_row('sum_scale', '在管规模', [c.get('sum_scale') for c in managers], unit='亿元'),
        make_row('fund_count', '在管基金数', [c.get('fund_count') for c in managers], unit='只'),
    ]
    return {'rows': rows, 'reason': None if any(any(r['values']) for r in rows) else '暂无经理资料'}


def drift_block(managers: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    rows = [
        make_row(
            'switch_count',
            '主导风格切换次数',
            [(c.get('style_drift') or {}).get('switch_count') for c in managers],
            unit='次',
        )
    ]
    return {'rows': rows, 'reason': None if any(any(r['values']) for r in rows) else '暂无风格序列'}


def overlap_block(payload: Dict[str, Any], columns: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    index = {col['key']: i for i, col in enumerate(columns)}
    pairs: Dict[Any, Any] = {}
    for row in payload.get('overlaps') or []:
        i = index.get(row.get('mgr_code_a'))
        j = index.get(row.get('mgr_code_b'))
        if i is None or j is None or not row.get('available'):
            continue
        pairs[(i, j)] = pairs[(j, i)] = row.get('weighted_overlap')
    labels = [col['name'] for col in columns]
    if not pairs:
        return {'labels': labels, 'cells': [], 'reason': '代表作缺重仓披露或口径不同，无法比较重叠'}
    return matrix_payload(labels, pairs)


def build_manager_compare(db: Session, codes: Sequence[str], range_key: str) -> Dict[str, Any]:
    """经理对比：信封转译（人数闸门 / 归一 / 404 全在 ``build_manager_compare`` 内）。"""
    from app.services.manager.manager_compare import build_manager_compare as build_manager_payload

    payload = build_manager_payload(db, list(codes))
    managers = payload.get('managers') or []
    columns = manager_columns(managers)
    basis = payload.get('comparison_basis') or 'absolute'
    risk = risk_block(
        [c['mgr_code'] for c in managers],
        RISK_ROWS,
        lambda mgr_code, metric: _risk_value(managers, mgr_code, metric, basis),
        basis,
        '代表作业绩风险',
    )
    blocks: List[Dict[str, Any]] = [
        safe_block('profile', '身份资料', 'table', lambda: profile_block(managers)),
        {'key': 'risk', 'title': risk['title'], 'layout': 'table', 'rows': risk['rows'], 'reason': risk['reason']},
        safe_block('style_drift', '风格漂移', 'table', lambda: drift_block(managers)),
        safe_block('overlap', '代表作重仓重叠', 'matrix', lambda: overlap_block(payload, columns)),
    ]
    trend_items = [
        (col['mgr_code'], (col.get('representative') or {})['fund_code'], 'fund')
        for col in managers
        if (col.get('representative') or {}).get('fund_code')
    ]
    as_of = max(((col.get('risk') or {}).get('as_of') or '' for col in managers), default='') or None
    return {
        'columns': columns,
        'basis': basis,
        'as_of': as_of,
        'trend': build_trend(db, trend_items, range_key) if trend_items else None,
        'blocks': blocks,
        'caveats': list(CAVEATS),
        'sources': list(SOURCES),
    }


def _risk_value(managers: Sequence[Dict[str, Any]], mgr_code: str, metric: str, basis: str) -> Any:
    col = next((c for c in managers if c['mgr_code'] == mgr_code), None)
    if col is None:
        return None
    if basis == 'percentile':
        return (col.get('peer_percentiles') or {}).get(metric)
    return ((col.get('risk') or {}).get('metrics') or {}).get(metric)
