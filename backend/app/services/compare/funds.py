# -*- coding: utf-8 -*-
"""基金对比块组装（#1969）：区间收益 / 风险 / 费率 / 资料 / 重仓重叠。

口径全部复用既有真相源：``fund_performance.build_fund_performance``（区间收益）、
``fund_compare._risk_snapshot`` + ``peer_percentiles_for``（风险与同类分位）、
``FundService.get_fund_fee_rates`` + ``fund_fee_ledger.build_fee_ledger``（费率）、
``holding_overlap._pair_detail``（两两重仓重叠，口径不混算）。
"""

from __future__ import annotations

from typing import Any, Dict, List, Sequence

from loguru import logger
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
    '「—」表示口径不一致、样本不足或算不出，不是 0',
    '同类基金才直比绝对值；跨基金类型只比同类分位',
    '逐项只按指标方向标「优 / 接近」，不给总分、不排序、不构成投资建议',
)

SOURCES = ['daily_worth / fund_risk_metrics / fee_ratios / fund_holdings']


def fund_columns(db: Session, codes: Sequence[str]) -> List[Dict[str, Any]]:
    from app.domains.funds.models import Fund

    columns: List[Dict[str, Any]] = []
    for code in codes:
        fund = db.query(Fund).filter(Fund.fund_code == code).first()
        if fund is None:
            raise LookupError(f'基金不存在：{code}')
        badges: List[str] = []
        if fund.morningstar_rating:
            badges.append(f'晨星{int(fund.morningstar_rating)}星')
        if fund.dominant_style:
            badges.append(fund.dominant_style)
        columns.append(
            {
                'key': code,
                'name': fund.name,
                'code': code,
                'type_label': getattr(getattr(fund, 'fund_type', None), 'name', None),
                'badges': badges,
                'asset_type': 'fund',
            }
        )
    return columns


def _fund_perfs(db: Session, codes: Sequence[str]) -> Dict[str, Any]:
    from app.services.fund_performance import build_fund_performance

    out: Dict[str, Any] = {}
    for code in codes:
        try:
            out[code] = build_fund_performance(db, code) or {}
        except Exception as exc:  # noqa: BLE001 — 单只缺数不该拖垮整页
            logger.warning(f'基金业绩取数失败 {code}: {exc}')
            out[code] = {}
    return out


def _fund_snaps(db: Session, codes: Sequence[str]) -> Dict[str, Any]:
    from app.services.fund_compare import _risk_snapshot

    return {code: _risk_snapshot(db, code) for code in codes}


def _peer_percentiles(db: Session, codes: Sequence[str]) -> Dict[str, Dict[str, float]]:
    from app.services.fund_risk_ranking import peer_percentiles_for

    try:
        return peer_percentiles_for(db, list(codes)) or {}
    except Exception as exc:  # noqa: BLE001 — 分位是加分项，失败不拖垮整页
        logger.warning(f'同类分位计算失败: {exc}')
        return {}


def _same_type(snaps: Sequence[Any]) -> bool:
    types = [(snap or {}).get('fund_type_id') for snap in snaps]
    known = [t for t in types if t is not None]
    return len(known) == len(types) and len(set(known)) == 1


def returns_block(codes: Sequence[str], perfs: Dict[str, Any]) -> Dict[str, Any]:
    """区间收益：各列 intervals 按 key 对齐（某列缺该档 → null，不补 0）。"""
    order: List[str] = []
    labels: Dict[str, str] = {}
    for code in codes:
        for item in perfs.get(code, {}).get('intervals') or []:
            key = item.get('key')
            if key and key not in labels:
                labels[key] = item.get('label') or key
                order.append(key)
    rows = []
    for key in order:
        values = []
        for code in codes:
            value = None
            for item in perfs.get(code, {}).get('intervals') or []:
                if item.get('key') == key:
                    value = item.get('value')
                    break
            values.append(value)
        rows.append(make_row(key, labels[key], values, unit='%', direction='higher'))
    return {
        'key': 'returns',
        'title': '区间收益',
        'layout': 'table',
        'rows': rows,
        'reason': None if rows else '暂无区间收益数据',
    }


def fee_block(db: Session, codes: Sequence[str]) -> Dict[str, Any]:
    """费率：管理费 / 托管费 / 销售服务费 / 合计年化（%），越小越好。"""
    from app.services.fund_fee_ledger import build_fee_ledger
    from app.services.fund_service import FundService

    costs: Dict[str, Dict[str, Any]] = {}
    for code in codes:
        rates = FundService.get_fund_fee_rates(db, code) or {}
        costs[code] = build_fee_ledger(db, code, rates).get('annual_cost') or {}
    spec = (
        ('management_fee_pct', '管理费'),
        ('custody_fee_pct', '托管费'),
        ('sales_service_fee_pct', '销售服务费'),
        ('total_annual_rate_pct', '合计年化'),
    )
    rows = [
        make_row(field, label, [costs[code].get(field) for code in codes], unit='%', direction='lower')
        for field, label in spec
    ]
    return {'rows': rows, 'reason': None if any(any(r['values']) for r in rows) else '暂无费率数据'}


def profile_block(codes: Sequence[str], funds: Dict[str, Any]) -> Dict[str, Any]:
    """基础资料：成立日 / 规模（亿元）/ 晨星评级（非方向性指标，不标优劣）。"""
    rows = [
        make_row(
            'inception',
            '成立日',
            [funds[c].create_time.isoformat() if funds[c].create_time else None for c in codes],
        ),
        make_row(
            'scale',
            '基金规模',
            [float(funds[c].scale) if funds[c].scale is not None else None for c in codes],
            unit='亿元',
        ),
        make_row(
            'morningstar_rating',
            '晨星评级',
            [int(funds[c].morningstar_rating) if funds[c].morningstar_rating else None for c in codes],
            unit='星',
        ),
    ]
    return {'rows': rows, 'reason': None if any(any(r['values']) for r in rows) else '暂无资料数据'}


def overlap_block(db: Session, codes: Sequence[str], columns: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """重仓重叠矩阵：两两 ``weighted_overlap``（百分点，口径不混算）。"""
    from app.services.holding_overlap import _Fund, _load_fund_details, _pair_detail

    funds = [_Fund(fund_code=c, symbol=c, name=col['name'], market_value_cents=0) for c, col in zip(codes, columns)]
    _load_fund_details(db, funds)
    pairs = {}
    for i in range(len(funds)):
        for j in range(i + 1, len(funds)):
            a, b = funds[i], funds[j]
            if a.basis is None or b.basis is None or a.basis != b.basis:
                continue
            detail = _pair_detail(a, b)
            pairs[(i, j)] = pairs[(j, i)] = detail['weighted_overlap']
    labels = [col['name'] for col in columns]
    if not any(v is not None for v in pairs.values()):
        return {'labels': labels, 'cells': [], 'reason': '暂无可比的重仓披露（缺披露或口径不同）'}
    return matrix_payload(labels, pairs)


def build_fund_compare(db: Session, codes: Sequence[str], range_key: str) -> Dict[str, Any]:
    """基金对比：列 + 五块 + 走势（跨类型自动切 percentile 口径）。"""
    from app.domains.funds.models import Fund

    columns = fund_columns(db, codes)
    funds = {code: db.query(Fund).filter(Fund.fund_code == code).first() for code in codes}
    perfs = _fund_perfs(db, codes)
    snaps = _fund_snaps(db, codes)
    pcts = _peer_percentiles(db, codes)
    basis = 'absolute' if _same_type([snaps[c] for c in codes]) else 'percentile'

    blocks: List[Dict[str, Any]] = [
        returns_block(codes, perfs),
        safe_block(
            'risk',
            '风险指标',
            'table',
            lambda: risk_block(
                codes,
                RISK_ROWS,
                lambda code, metric: (
                    (pcts.get(code) or {}).get(metric)
                    if basis == 'percentile'
                    else ((snaps.get(code) or {}).get('metrics') or {}).get(metric)
                ),
                basis,
                '风险指标',
            ),
        ),
        safe_block('fee', '费率', 'table', lambda: fee_block(db, codes)),
        safe_block('profile', '基础资料', 'table', lambda: profile_block(codes, funds)),
        safe_block('overlap', '重仓重叠', 'matrix', lambda: overlap_block(db, codes, columns)),
    ]
    as_of = max((perfs.get(c, {}).get('as_of') or '' for c in codes), default='') or None
    return {
        'columns': columns,
        'basis': basis,
        'as_of': as_of,
        'trend': build_trend(db, [(c, c, 'fund') for c in codes], range_key),
        'blocks': blocks,
        'caveats': list(CAVEATS),
        'sources': list(SOURCES),
    }
