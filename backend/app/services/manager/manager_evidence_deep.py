# -*- coding: utf-8 -*-
"""P6-2 证据深化事实块：多产品矩阵 / 基金层面收益口径 / 持仓分层（#4195）。

## 回答谁的什么问题

P4 #4177 的证据维度只覆盖代表作一只基金。本模块补三块只读事实：
- `product_matrix`：在管基金逐只横向对比（任期年化、最大回撤、规模、股票仓位、机构占比、
  经理自持、费用、同类分位），明确 A/C 不合并、按独立基金代码列示；
- `fund_return_caliber`：**基金层面**持有人整体收益口径（本期加权平均净值利润率、
  盈利投资者占比、份额净值增长率、规模变动三分解）。用户账户 XIRR 归基金详情页
  「持有年化」唯一出口，不进经理报告事实层与响应；
- `holding_layers`：有效持仓 vs 疑似打新碎股、买卖与期末持仓估值单调性、
  卖出兑现盈亏率与年化换手。

## 数据纪律

- 复用既有口径：`_candidates` 的任期年化、`build_peer_quantiles` 的同类分位、
  `build_holder_structure` / `build_profit_fees` 的 P6-1 字段，不另立第二份算法；
- 缺失显式 `null + reason`，不填 0、不估算；股票仓位、加权 PB、卖出兑现盈亏率
  本地无对应源表时如实留空；
- 公开态不引入买卖口吻，疑似碎股只按披露占比阈值标注，非交易所打新账户认定。
"""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.services.manager.manager_evidence_verdicts import build_say_do_verdicts
from app.services.manager.manager_holder_financial import FEE_TYPES
from app.services.manager.manager_peer_quantile import build_peer_quantiles
from app.services.manager.manager_representative import _candidates

#: 占净值比低于此值（百分数）仅标记为「疑似打新碎股」，非打新账户认定
FRAGMENT_RATIO_THRESHOLD = 0.01
#: 矩阵最多列示几只在管基金（按基金代码升序），防止遍历式查询
MAX_MATRIX_FUNDS = 20

_EQUITY_POSITION_REASON = 'fund_asset_allocs 本地无股票仓位披露，不以重仓占比之和冒充仓位'
_MANAGER_HOLDING_REASON = '定期报告未披露该基金的基金经理自持份额区间'
_FRAGMENT_BASIS = (
    '按最新报告期前十大披露占净值比 < 0.01% 标记「疑似打新碎股」，仅用于区分有效持仓与碎股展示，非交易所打新账户认定'
)


def _num(value: Any) -> Optional[float]:
    return None if value is None else float(value)


def _iso(value: Any) -> Optional[str]:
    return value.isoformat() if hasattr(value, 'isoformat') else None


def _fee_total(db: Session, fund_code: str) -> Optional[float]:
    from app.domains.funds.models import FeeRatio  # noqa: PLC0415

    rates = (
        db.query(FeeRatio.fee_type, FeeRatio.rate)
        .filter(FeeRatio.fund_code == fund_code, FeeRatio.fee_type.in_(FEE_TYPES))
        .all()
    )
    by_type = {fee_type: float(rate) * 100.0 for fee_type, rate in rates if rate is not None}
    if len(by_type) < len(FEE_TYPES):
        return None
    return round(sum(by_type.values()), 4)


def _peer_percentile(db: Session, fund_code: str) -> Optional[float]:
    block = build_peer_quantiles(db, fund_code)
    stat = (block.get('metrics') or {}).get('annual_return') or {}
    return stat.get('percentile') if stat.get('available') else None


def _matrix_row(db: Session, candidate: Dict[str, Any]) -> Dict[str, Any]:
    from app.domains.funds.models import (  # noqa: PLC0415
        FundHolderStructure,
        FundPeriodicReportMetrics,
        FundRiskMetrics,
        FundScaleHistory,
    )

    code = candidate['fund_code']
    risk = (
        db.query(FundRiskMetrics)
        .filter(FundRiskMetrics.fund_code == code, FundRiskMetrics.basis == 'acc_nav')
        .order_by(FundRiskMetrics.as_of.desc())
        .first()
    )
    scale = (
        db.query(FundScaleHistory)
        .filter(FundScaleHistory.fund_code == code)
        .order_by(FundScaleHistory.report_date.desc())
        .first()
    )
    holder = (
        db.query(FundHolderStructure)
        .filter(FundHolderStructure.fund_code == code)
        .order_by(FundHolderStructure.report_date.desc())
        .first()
    )
    periodic = (
        db.query(FundPeriodicReportMetrics)
        .filter(FundPeriodicReportMetrics.fund_code == code)
        .order_by(FundPeriodicReportMetrics.report_date.desc())
        .first()
    )
    manager_holding = periodic.manager_holding_range if periodic is not None else None
    fee_total = _fee_total(db, code)
    percentile = _peer_percentile(db, code)
    missing: List[str] = []
    if risk is None or risk.max_drawdown is None:
        missing.append('最大回撤暂缺')
    if scale is None or scale.net_assets is None:
        missing.append('规模暂无季报数据')
    missing.append('股票仓位未披露')
    if holder is None or holder.institution_ratio is None:
        missing.append('机构占比暂缺')
    if manager_holding is None:
        missing.append('经理自持区间未披露')
    if fee_total is None:
        missing.append('年化费率未齐全')
    if percentile is None:
        missing.append('同类分位样本不足')
    annual = _num(candidate.get('annualized_return'))
    return {
        'fund_code': code,
        'fund_name': candidate.get('fund_name') or None,
        'start_date': candidate.get('start_date'),
        'is_current': True,
        'is_co_managed': bool(candidate.get('is_co_managed')),
        # _candidates 的 annualized_return 是小数比例，矩阵统一按百分数输出
        'tenure_annual_return': None if annual is None else round(annual * 100.0, 4),
        'max_drawdown': _num(risk and risk.max_drawdown),
        'net_assets_yi': _num(scale and scale.net_assets),
        'equity_position_ratio': None,
        'institution_ratio': _num(holder and holder.institution_ratio),
        'manager_holding_range': manager_holding,
        'total_operating_fee_pct': fee_total,
        'peer_return_percentile': percentile,
        'reason': '；'.join(missing) or None,
    }


def build_product_matrix(db: Session, mgr_code: Optional[str], mgr_id: Optional[int]) -> Dict[str, Any]:
    """维度⑦：在管产品横向矩阵（A/C 不合并，按独立基金代码列示）。"""
    base: Dict[str, Any] = {
        'coverage': 'unavailable',
        'available': False,
        'basis': '在管基金按独立基金代码列示，A/C 份额不合并；任期年化沿用代表作口径；缺失项留空，不以 0 或估算值回填。',
        'unavailable_reason': '股票仓位、经理自持区间等按各期公开披露情况留空；同类池样本不足时不给分位，不以 0 或估算值回填。',
        'rows': [],
        'reason': '该经理无在管基金候选',
    }
    if not mgr_code or mgr_id is None:
        return base
    candidates = [c for c in _candidates(db, mgr_id, date.today()) if c.get('is_current')][:MAX_MATRIX_FUNDS]
    if not candidates:
        return base
    rows = [_matrix_row(db, c) for c in candidates]
    has_core = any(
        r['tenure_annual_return'] is not None or r['net_assets_yi'] is not None or r['institution_ratio'] is not None
        for r in rows
    )
    return {
        **base,
        'coverage': 'available' if has_core else 'partial',
        'available': True,
        'rows': rows,
        'reason': None,
    }


def _holder_gap_interpretation(gap_pp: Optional[float]) -> str:
    """资金加权 vs 时间加权差额的人话解读（只描述体验差异，不臆测现金流时点）。"""
    if gap_pp is None:
        return '缺少同报告期两口径数据，不给差额。'
    if gap_pp < -0.5:
        return '持有人整体资金加权收益低于份额净值增长，现金流入出时点拖累了持有人体验。'
    if gap_pp > 0.5:
        return '持有人整体资金加权收益高于份额净值增长，现金流入出时点改善了持有人体验。'
    return '两口径接近，持有人体验与净值表现基本同步。'


def build_fund_return_caliber(fact: Dict[str, Any]) -> Dict[str, Any]:
    """维度⑧：基金层面收益口径卡片（组合 P6-1 事实，并派生两口径差额与解读）。"""
    holder = fact.get('holder_structure') or {}
    profit = fact.get('profit_fees') or {}
    weighted = profit.get('weighted_avg_nav_profit_rate')
    nav_growth = profit.get('nav_growth_rate')
    profitable = holder.get('profitable_investor_ratio')
    scale = profit.get('scale_decomposition')
    available = any(v is not None for v in (weighted, nav_growth, profitable, scale))
    coverage = 'available' if None not in (weighted, nav_growth) else ('partial' if available else 'unavailable')
    gap_pp = None if None in (weighted, nav_growth) else round(float(weighted) - float(nav_growth), 2)
    return {
        'coverage': coverage,
        'available': available,
        'scope': 'fund_holders',
        'period': profit.get('period') or holder.get('period'),
        'weighted_avg_nav_profit_rate': weighted,
        'nav_growth_rate': nav_growth,
        'holder_return_gap_pp': gap_pp,
        'holder_return_gap_interpretation': _holder_gap_interpretation(gap_pp),
        'profitable_investor_ratio': profitable,
        'scale_decomposition': scale,
        'basis': (
            '基金层面持有人整体口径：本期加权平均净值利润率（资金加权近似）与份额净值增长率（时间加权）'
            '分列；差额为同一报告期两口径之差（百分点），仅反映本期体验差异，不代表跨期资金加权年化。'
            '盈利投资者占比、规模三分解同源定期报告正文。'
        ),
        'reason': None if available else '本地无基金层面资金加权 / 时间加权 / 盈利投资者占比数据',
    }


def build_holding_layers(db: Session, fund_code: Optional[str], profit_fees: Dict[str, Any]) -> Dict[str, Any]:
    """维度⑨：持仓分层与交易纪律（估值单调性与卖出兑现盈亏率无源显式留空）。"""
    discipline = (profit_fees or {}).get('trading_discipline') or {}
    total_cost = (profit_fees or {}).get('annualized_total_cost') or {}
    base: Dict[str, Any] = {
        'coverage': 'unavailable',
        'available': False,
        'basis': _FRAGMENT_BASIS,
        'period': None,
        'effective_count': None,
        'fragment_count': None,
        'fragments': [],
        'weighted_pb': discipline.get('weighted_pb'),
        'sell_realized_pnl_rate': discipline.get('sell_realized_pnl_rate'),
        'annualized_side_turnover_pct': discipline.get('annualized_side_turnover_pct'),
        'annualized_total_cost_pct': (profit_fees or {}).get('annualized_total_cost_pct'),
        'annualized_total_cost_reason': total_cost.get('reason'),
        'valuation_monotonicity': None,
        'reason': '本地无前十大持仓明细',
        'unavailable_reason': discipline.get('unavailable_reason'),
        'field_reasons': discipline.get('field_reasons'),
    }
    if not fund_code:
        return base
    from app.domains.funds.models import FundHolding  # noqa: PLC0415

    latest = (
        db.query(FundHolding)
        .filter(FundHolding.fund_code == fund_code)
        .order_by(FundHolding.report_period.desc())
        .first()
    )
    if latest is None:
        return base
    rows = (
        db.query(FundHolding)
        .filter(FundHolding.fund_code == fund_code, FundHolding.report_period == latest.report_period)
        .all()
    )
    fragments = [
        {
            'stock_code': r.stock_code,
            'stock_name': r.stock_name,
            'ratio_in_nv': _num(r.ratio),
        }
        for r in rows
        if r.ratio is not None and float(r.ratio) < FRAGMENT_RATIO_THRESHOLD
    ]
    return {
        **base,
        'coverage': 'available' if rows else 'unavailable',
        'available': bool(rows),
        'period': latest.report_period,
        'effective_count': len(rows) - len(fragments),
        'fragment_count': len(fragments),
        'fragments': fragments,
        'reason': None if rows else '最新报告期无持仓明细',
        'valuation_monotonicity': None,
    }


def build_evidence_deep(
    db: Session, mgr_code: Optional[str], mgr_id: Optional[int], fact: Dict[str, Any]
) -> Dict[str, Any]:
    """组装 P6-2 的四个新事实块（六维度键名保持不变）。"""
    fund_code = (fact.get('subject') or {}).get('fund_code')
    profit = fact.get('profit_fees') or {}
    return {
        'product_matrix': build_product_matrix(db, mgr_code, mgr_id),
        'fund_return_caliber': build_fund_return_caliber(fact),
        'say_do_verdicts': build_say_do_verdicts(db, mgr_code, fact.get('evidence_anchors') or {}),
        'holding_layers': build_holding_layers(db, fund_code, profit),
    }


__all__ = [
    'FRAGMENT_RATIO_THRESHOLD',
    'MAX_MATRIX_FUNDS',
    'build_evidence_deep',
    'build_fund_return_caliber',
    'build_holding_layers',
    'build_product_matrix',
]
