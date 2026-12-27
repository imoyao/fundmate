# -*- coding: utf-8 -*-
"""经理事实层 P0 维度①：持仓明细与行业集中度（#4165）。

## 回答什么问题

给 LM 判断层/报告页提供「可见的证据密度」：前十大重仓、行业分布与集中度
（CR3 / CR5 / HHI）、相邻两期重仓重合度（换手代理）、重仓相对基准的同期偏离。
此前事实包只有 `holdings` 穿透块（逐只同期涨幅 + 近六期集中度趋势），
没有行业集中度与换手代理——LM 只能复述净值统计。

## 口径纪律（每一条都对应真实数据形态）

1. **持仓与行业各取「各自最新报告期」**：东财持仓与行业配置的更新并不同步，
   硬对齐到同一期会让其中一维凭空缺失。两块各自标注 `report_period` / `report_date`。
2. **行业分类体系不混算**：`fund_industry_allocs.scheme` 有 `csrc`（A 股证监会门类）与
   `gics`（港股等 GICS 板块）两套，同一期优先 `csrc`，无 `csrc` 才整期取 `gics`
   并如实标注 `scheme`——绝不做「csrc 缺一半拿 gics 补」的拼接。
3. **CR3 / CR5 / HHI 的分母是「已披露行业合计」**（不是 100% 净值）：
   季报行业配置只覆盖股票部分，占净值比合计天然 < 100%。先用合计归一成份额再算，
   并在 `basis` 里写明。HHI = Σ(份额²)，0~1；CRn = 前 n 大行业份额合计 ×100。
4. **重仓重合度按「每期占净值比最大的 10 只」比**：`top10` 与 `full` 两种披露口径下
   「最大的十只」含义相同，故跨口径可比；每期只数与披露口径随结果一起给出。
5. **基准偏离复用 `holdings` 穿透块的逐只同期超额**（不在本模块重算第二份收益），
   按占净值比加权；无行情覆盖时如实 `available=False`，不填 0。

缺数据一律显式 `null` + `reason` + `coverage`，不臆造。
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence

from sqlalchemy.orm import Session

#: 前十大重仓只数（展示与重合度比较都用它）
TOP_N = 10
#: 相邻两期重仓重合度的比较期数（最新 vs 上一期）
BASIS_NOTE = '前十大按占净值比降序；行业为最新报告期分类披露；重合度分母为两期前十大只数的较大者'

#: 分类体系的中文名（避免魔法字符串散落）
_SCHEME_LABELS = {'csrc': '证监会门类', 'gics': 'GICS 板块'}


def _iso(value: Any) -> Optional[str]:
    if value is None:
        return None
    return value.isoformat() if hasattr(value, 'isoformat') else str(value)[:10]


def _latest_periods(db: Session, fund_code: str, limit: int = 2) -> List[str]:
    """该基金最近的若干报告期（降序）。Q 字符串（如 2026Q3）字典序即时间序。"""
    from app.domains.funds.models import FundHolding  # noqa: PLC0415

    rows = (
        db.query(FundHolding.report_period)
        .filter(FundHolding.fund_code == fund_code)
        .distinct()
        .order_by(FundHolding.report_period.desc())
        .limit(limit)
        .all()
    )
    return [p for (p,) in rows if p]


def _load_period(db: Session, fund_code: str, period: str) -> Dict[str, Any]:
    """取某一报告期的全部持仓行。`basis` 取该期众数（同表唯一约束下同期限一种）。"""
    from app.domains.funds.models import FundHolding  # noqa: PLC0415

    rows = (
        db.query(
            FundHolding.report_date,
            FundHolding.holding_basis,
            FundHolding.stock_code,
            FundHolding.stock_name,
            FundHolding.ratio,
            FundHolding.rank,
        )
        .filter(FundHolding.fund_code == fund_code, FundHolding.report_period == period)
        .order_by(FundHolding.ratio.desc(), FundHolding.rank.asc())
        .all()
    )
    parsed = [
        {
            'stock_code': code,
            'stock_name': name,
            'ratio_in_nv': None if ratio is None else round(float(ratio), 2),
            'rank': rank,
        }
        for _date, _basis, code, name, ratio, rank in rows
    ]
    report_date = rows[0][0] if rows else None
    basis = rows[0][1] if rows else None
    return {'period': period, 'report_date': report_date, 'basis': basis, 'rows': parsed}


def _top_rows(rows: Sequence[Mapping[str, Any]], n: int = TOP_N) -> List[Dict[str, Any]]:
    """按占净值比降序取前 n 只（占比缺的行排最后，再按 rank 升序）。"""
    ordered = sorted(
        rows,
        key=lambda r: (
            r['ratio_in_nv'] is None,
            -(r['ratio_in_nv'] or 0.0),
            r['rank'] if r['rank'] is not None else 999,
        ),
    )
    return list(ordered[:n])


def _holdings_block(latest: Mapping[str, Any]) -> Dict[str, Any]:
    top = _top_rows(latest['rows'])
    ratios = [r['ratio_in_nv'] for r in top if r['ratio_in_nv'] is not None]
    return {
        'period': latest['period'],
        'report_date': _iso(latest['report_date']),
        'holding_basis': latest['basis'],
        'stock_count': len(latest['rows']),
        'top_holdings': top,
        'top10_ratio': round(sum(ratios), 2) if ratios else None,
    }


def _industry_chosen(rows):
    """挑出最新期、按 csrc 优先（无则整期 gics）且带占净值比的行。"""
    latest_period = max(r[0] for r in rows)
    same_period = [r for r in rows if r[0] == latest_period]
    scheme = 'csrc' if any(r[2] == 'csrc' for r in same_period) else same_period[0][2]
    chosen = [r for r in same_period if r[2] == scheme and r[5] is not None]
    return latest_period, scheme, chosen


def _industry_block(db: Session, fund_code: str) -> Dict[str, Any]:
    """行业分布 + CR3 / CR5 / HHI。同一最新期优先 csrc、无 csrc 才整期取 gics。"""
    from app.domains.funds.models import FundIndustryAlloc  # noqa: PLC0415

    rows = (
        db.query(
            FundIndustryAlloc.report_period,
            FundIndustryAlloc.report_date,
            FundIndustryAlloc.scheme,
            FundIndustryAlloc.industry_code,
            FundIndustryAlloc.industry_name,
            FundIndustryAlloc.ratio,
        )
        .filter(FundIndustryAlloc.fund_code == fund_code)
        .all()
    )
    if not rows:
        return {'available': False, 'reason': '该基金无行业配置披露', 'scheme': None}
    latest_period, scheme, chosen = _industry_chosen(rows)
    if not chosen:
        return {
            'available': False,
            'reason': f'{latest_period} 行业配置行均无占净值比（scheme={scheme}）',
            'scheme': scheme,
            'report_period': latest_period,
        }
    items = [
        {'industry_code': code, 'industry_name': name, 'ratio_in_nv': round(float(ratio), 2)}
        for _p, _d, _s, code, name, ratio in chosen
    ]
    items.sort(key=lambda x: x['ratio_in_nv'], reverse=True)
    total = sum(i['ratio_in_nv'] for i in items)
    if total <= 0:
        return {'available': False, 'reason': f'{latest_period} 行业配置占净值比合计为 0，无法计算集中度'}
    shares = [i['ratio_in_nv'] / total for i in items]
    report_date = next((r[1] for r in chosen if r[1] is not None), None)
    return {
        'available': True,
        'report_period': latest_period,
        'report_date': _iso(report_date),
        'scheme': scheme,
        'scheme_label': _SCHEME_LABELS.get(scheme, scheme),
        'disclosed_total_ratio': round(total, 2),
        'items': items,
        'top_industry': items[0],
        'cr3': round(sum(shares[:3]) * 100, 2),
        'cr5': round(sum(shares[:5]) * 100, 2),
        'hhi': round(sum(s * s for s in shares), 4),
        'reason': None,
    }


def _overlap_block(latest: Mapping[str, Any], prev: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    """相邻两期前十大重仓重合度（换手代理）。"""
    latest_top = _top_rows(latest['rows'])
    latest_codes = {r['stock_code'] for r in latest_top if r['stock_code']}
    if prev is None:
        return {
            'available': False,
            'overlap_count': None,
            'overlap_ratio': None,
            'latest_period': latest['period'],
            'prev_period': None,
            'latest_count': len(latest_codes),
            'prev_count': None,
            'reason': '该基金仅一期持仓披露，无法比较相邻两期',
        }
    prev_codes = {r['stock_code'] for r in _top_rows(prev['rows']) if r['stock_code']}
    overlap = latest_codes & prev_codes
    denom = max(len(latest_codes), len(prev_codes))
    return {
        'available': bool(denom),
        'latest_period': latest['period'],
        'prev_period': prev['period'],
        'latest_count': len(latest_codes),
        'prev_count': len(prev_codes),
        'overlap_count': len(overlap),
        'overlap_ratio': round(len(overlap) / denom * 100, 1) if denom else None,
        'basis_latest': latest['basis'],
        'basis_prev': prev['basis'],
        'note': '每期各取占净值比最大的 10 只比较；分母为两期只数的较大者',
        'reason': None if denom else '两期前十大均无代码，无法比较',
    }


def _benchmark_deviation(penetration: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    """重仓相对基准的同期偏离（复用 holdings 穿透块的逐只超额，按占净值比加权）。"""
    if not penetration or not penetration.get('available'):
        return {
            'available': False,
            'weighted_excess_pct': None,
            'simple_avg_excess_pct': None,
            'covered': 0,
            'total': len((penetration or {}).get('items') or []),
            'reason': (penetration or {}).get('reason') or '持仓穿透块不可用，无法计算基准偏离',
        }
    items = penetration.get('items') or []
    covered = [i for i in items if (i.get('quote') or {}).get('available')]
    if not covered:
        return {
            'available': False,
            'weighted_excess_pct': None,
            'simple_avg_excess_pct': None,
            'covered': 0,
            'total': len(items),
            'reason': '本地无重仓股日线，无法计算相对基准偏离',
        }
    excesses = [float(i['quote']['excess_pct']) for i in covered]
    weights = [float(i.get('ratio_in_nv') or 0.0) for i in covered]
    total_w = sum(weights)
    weighted = sum(w * e for w, e in zip(weights, excesses)) / total_w if total_w > 0 else None
    return {
        'available': True,
        'weighted_excess_pct': round(weighted, 2) if weighted is not None else None,
        'simple_avg_excess_pct': round(sum(excesses) / len(excesses), 2),
        'covered': len(covered),
        'total': len(items),
        'basis': '逐只同期涨幅减基准（共同交易日对齐），按占净值比加权；仅覆盖本地有日线的个股',
        'reason': None,
    }


def build_holdings_detail(
    db: Session,
    fund_code: Optional[str],
    penetration: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """组装 `holdings_detail` 块（维度①）。无基金/无披露时 `coverage=unavailable`。"""
    base: Dict[str, Any] = {
        'fund_code': fund_code,
        'coverage': 'unavailable',
        'available': False,
        'basis_note': BASIS_NOTE,
        'holdings': None,
        'industry': None,
        'overlap': None,
        'benchmark_deviation': None,
        'reason': None,
    }
    if not fund_code:
        return {**base, 'reason': '无可分析的在管基金'}
    periods = _latest_periods(db, fund_code, limit=2)
    if not periods:
        return {**base, 'reason': '该基金无持仓披露'}
    latest = _load_period(db, fund_code, periods[0])
    prev = _load_period(db, fund_code, periods[1]) if len(periods) > 1 else None
    if not latest['rows']:
        return {**base, 'reason': '最新报告期持仓行为空'}

    holdings = _holdings_block(latest)
    industry = _industry_block(db, fund_code)
    overlap = _overlap_block(latest, prev)
    benchmark = _benchmark_deviation(penetration)
    partial = not (industry.get('available') and overlap.get('available') and benchmark.get('available'))
    return {
        **base,
        'coverage': 'partial' if partial else 'available',
        'available': True,
        'holdings': holdings,
        'industry': industry,
        'overlap': overlap,
        'benchmark_deviation': benchmark,
        'reason': None,
    }


__all__ = [
    'BASIS_NOTE',
    'TOP_N',
    'build_holdings_detail',
]
