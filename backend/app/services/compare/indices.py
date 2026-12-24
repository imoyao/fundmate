# -*- coding: utf-8 -*-
"""指数对比块组装（#1969）：区间收益 / 风险与位置 / 估值 / 成分权重 / 成分重叠。

口径全部复用既有真相源：``index_metrics.build_index_returns``（窗口收益与波动）、
``index_signals_service.build_index_signals``（距近 1 年高点）、
``index_valuation_lookup.latest_index_valuation``（PE / 股息率 / PE 分位）、
``index_metrics.build_index_weights``（成分与前十大权重）。

每块**按列独立降级**：某只指数取数失败 → 该列全 ``None``，其它列照常出数。
"""

from __future__ import annotations

from typing import Any, Dict, List, Sequence

from loguru import logger
from sqlalchemy.orm import Session

from app.services.compare.common import build_trend, make_row, matrix_payload, safe_block

CAVEATS = (
    '指数收益与走势为点位口径（非全收益），不含分红再投',
    '「—」表示历史不足该窗口或缺数据，不是 0',
    '估值分位样本不足或无基线时缺席，不补数',
    '逐项只按指标方向标「优 / 接近」，不给总分、不排序、不构成投资建议',
)

SOURCES = ['index_daily / index_valuations / index_weights / index_valuation_baselines']

#: 指数区间收益窗口 → 标签（顺序即前端表行顺序）
_WINDOW_ROWS = (
    ('m1', '近1月'),
    ('m3', '近3月'),
    ('ytd', '今年以来'),
    ('y1', '近1年'),
    ('y2', '近2年'),
    ('y3', '近3年'),
)


def index_columns(db: Session, codes: Sequence[str]) -> List[Dict[str, Any]]:
    from app.domains.indices.models import INDEX_PUBLISHER_LABELS, IndexCatalog

    columns: List[Dict[str, Any]] = []
    for code in codes:
        row = db.query(IndexCatalog).filter(IndexCatalog.index_code == code).first()
        if row is None:
            raise LookupError(f'指数不存在：{code}')
        publisher = INDEX_PUBLISHER_LABELS.get(row.publisher or '') if row.publisher else None
        columns.append(
            {
                'key': code,
                'name': row.name,
                'code': code,
                'type_label': publisher,
                'badges': [publisher] if publisher else [],
                'asset_type': 'index',
            }
        )
    return columns


def _fetch_all(db: Session, codes: Sequence[str]) -> Dict[str, Dict[str, Any]]:
    """四路数据按列取一次，每路失败只记日志、该列留空 dict（不 500）。"""
    from app.services import index_metrics, index_signals_service
    from app.services.index_valuation_lookup import latest_index_valuation

    fetchers = {
        'returns': lambda code: index_metrics.build_index_returns(db, code),
        'signals': lambda code: index_signals_service.build_index_signals(db, code),
        'valuation': lambda code: latest_index_valuation(db, code),
        'weights': lambda code: index_metrics.build_index_weights(db, code),
    }
    data: Dict[str, Dict[str, Any]] = {name: {} for name in fetchers}
    for code in codes:
        for name, fetch in fetchers.items():
            try:
                data[name][code] = fetch(code) or {}
            except Exception as exc:  # noqa: BLE001 — 块级降级是契约
                logger.warning(f'指数 {name} 取数失败 {code}: {exc}')
                data[name][code] = {}
    return data


def returns_block(codes: Sequence[str], data: Dict[str, Any]) -> Dict[str, Any]:
    rows = [
        make_row(
            key,
            label,
            [(data['returns'].get(c) or {}).get('returns', {}).get(key) for c in codes],
            unit='%',
            direction='higher',
        )
        for key, label in _WINDOW_ROWS
    ]
    return {
        'key': 'returns',
        'title': '区间收益',
        'layout': 'table',
        'rows': rows,
        'reason': None if any(any(r['values']) for r in rows) else '暂无指数区间收益',
    }


def risk_block(codes: Sequence[str], data: Dict[str, Any]) -> Dict[str, Any]:
    """年化波动（越小越好）+ 距近 1 年高点（越接近 0 越好，回撤为负）。"""
    rows = [
        make_row(
            'volatility_y1',
            '年化波动率',
            [(data['returns'].get(c) or {}).get('volatility_y1') for c in codes],
            unit='%',
            direction='lower',
        ),
        make_row(
            'drawdown_from_high_pct',
            '距近1年高点',
            [
                ((data['signals'].get(c) or {}).get('drawdown_position') or {}).get('drawdown_from_high_pct')
                for c in codes
            ],
            unit='%',
            direction='higher',
        ),
    ]
    return {'rows': rows, 'reason': None if any(any(r['values']) for r in rows) else '暂无指数风险指标'}


def valuation_block(codes: Sequence[str], data: Dict[str, Any]) -> Dict[str, Any]:
    """PE(TTM) / 股息率 / PE 近年分位（PE 与分位越低越便宜）。"""
    rows = [
        make_row('pe', '市盈率 PE', [(data['valuation'].get(c) or {}).get('pe') for c in codes], direction='lower'),
        make_row(
            'dividend_yield',
            '股息率',
            [(data['valuation'].get(c) or {}).get('dividend_yield') for c in codes],
            unit='%',
            direction='higher',
        ),
        make_row(
            'pe_percentile',
            'PE 近年分位',
            [(data['valuation'].get(c) or {}).get('pe_percentile') for c in codes],
            unit='%',
            direction='lower',
        ),
    ]
    return {'rows': rows, 'reason': None if any(any(r['values']) for r in rows) else '暂无估值数据'}


def constituent_block(codes: Sequence[str], data: Dict[str, Any]) -> Dict[str, Any]:
    """成分股数 / 前十大权重合计（集中度，非方向性指标，不标优劣）。"""
    rows = [
        make_row(
            'constituent_count',
            '成分股数',
            [(data['weights'].get(c) or {}).get('constituent_count') or None for c in codes],
            unit='只',
        ),
        make_row(
            'top10_weight',
            '前十大权重合计',
            [(data['weights'].get(c) or {}).get('top10_weight') for c in codes],
            unit='%',
        ),
    ]
    return {'rows': rows, 'reason': None if any(any(r['values']) for r in rows) else '暂无成分权重数据'}


def overlap_block(codes: Sequence[str], columns: Sequence[Dict[str, Any]], data: Dict[str, Any]) -> Dict[str, Any]:
    """前十大权重成分的 jaccard 重叠（%）：越高越重合。"""
    sets: Dict[str, set] = {}
    for code in codes:
        top = (data['weights'].get(code) or {}).get('top10') or []
        sets[code] = {str(item.get('stock_code')) for item in top if item.get('stock_code')}
    pairs: Dict[Any, float] = {}
    for i in range(len(codes)):
        for j in range(i + 1, len(codes)):
            left, right = sets[codes[i]], sets[codes[j]]
            union = left | right
            if not union:
                continue
            pairs[(i, j)] = pairs[(j, i)] = round(len(left & right) / len(union) * 100, 1)
    labels = [col['name'] for col in columns]
    if not pairs:
        return {'labels': labels, 'cells': [], 'reason': '暂无成分权重数据，无法比较重叠'}
    return matrix_payload(labels, pairs)


def build_index_compare(db: Session, codes: Sequence[str], range_key: str) -> Dict[str, Any]:
    columns = index_columns(db, codes)
    data = _fetch_all(db, codes)
    blocks: List[Dict[str, Any]] = [
        returns_block(codes, data),
        safe_block('risk', '风险与位置', 'table', lambda: risk_block(codes, data)),
        safe_block('valuation', '估值', 'table', lambda: valuation_block(codes, data)),
        safe_block('constituent', '成分与权重', 'table', lambda: constituent_block(codes, data)),
        safe_block('overlap', '成分重叠', 'matrix', lambda: overlap_block(codes, columns, data)),
    ]
    as_of = max(((data['returns'].get(c) or {}).get('as_of') or '' for c in codes), default='') or None
    return {
        'columns': columns,
        'basis': 'absolute',
        'as_of': as_of,
        'trend': build_trend(db, [(c, c, 'index') for c in codes], range_key),
        'blocks': blocks,
        'caveats': list(CAVEATS),
        'sources': list(SOURCES),
    }
