# -*- coding: utf-8 -*-
"""P6-3 深度证据全系统复用：单一真相源（#4196）。

## 回答谁的什么问题

P6-1（#4194）/ P6-2（#4195） expanded 了经理深度报告的事实层，但基金详情页、
经理详情页、自选页与探索榜单看不到同一批高价值字段。本模块**不另立第二份算法**：
- 基金层面明细复用 `manager_holder_financial.build_holder_structure` /
  `build_profit_fees` 与 `manager_evidence_deep.build_holding_layers` /
  `build_fund_return_caliber` /
  `build_product_matrix`；
- 轻量摘要 `build_fund_evidence_summaries` 供自选行、速览抽屉、探索榜单批量取数，
  一次查询覆盖该批基金代码，避免逐行 N+1；
- 所有缺失一律显式 `null + reason`，不估算、不填 0、不打分推荐，公开态不引入买卖口吻。

## 口径边界（别混用）

- `weighted_minus_time_pp` = 「本期加权平均净值利润率（基金层面资金加权近似） −
  份额净值增长率（时间加权）」，单位百分点；只有两者均披露时才给值，否则 `null + reason`。
  用户账户 XIRR 是第三块独立口径，不在此模块内计算（见 P6-2 设计）；
- `evidence_completeness` 是**数据完备度**（`covered / total` 与缺失清单），
  不是投资评分，也不代表业绩好坏；
- `alignment_disclosed` 只表示「定期报告已披露基金经理自持份额区间」这一客观事实，
  不据此推导「利益一致」的评价结论；「利益一致性」筛选/排序仅按该事实与区间下限排序；
- 职业生涯时间轴与跨公司段复用 P7（#4197）`manager_career_service` 单一真相源，
  不把当前在管任期冒充完整职业生涯；无任职段回填时显式 `null + reason`。
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy.orm import Session

from app.services.manager.manager_evidence_deep import (
    build_fund_return_caliber,
    build_holding_layers,
    build_product_matrix,
)
from app.services.manager.manager_holder_financial import build_holder_structure, build_profit_fees

#: 完备度可观测的四项事实（均来自半年报/年报正文与 F10 持有人结构）
COMPLETENESS_FIELDS = (
    ('institution_ratio', '机构占比'),
    ('manager_holding_range', '经理自持区间'),
    ('profitable_investor_ratio', '盈利投资者占比'),
    ('weighted_avg_nav_profit_rate', '本期加权平均净值利润率'),
)

_EVIDENCE_BASIS = '基金层面公开披露口径（定期报告正文与 F10 持有人结构），与用户账户已实现盈亏 / XIRR 分母不同，不混用'
_COMPLETENESS_BASIS = '证据完备度 = 四项定期报告事实的已披露数 / 4，只描述数据覆盖，不是投资评分或建议'
_ALIGNMENT_BASIS = (
    '「利益一致性」仅作事实筛选与排序：已披露基金经理自持份额区间者优先、区间下限高者在前；'
    '未披露者显式标注「未披露」，不推断利益是否一致'
)


def _num(value: Any) -> Optional[float]:
    return None if value is None else float(value)


def _latest_by_fund(db: Session, model, codes: List[str]) -> Dict[str, Any]:
    """按基金代码取每只基金最新一条报告期记录（同日唯一键，按 report_date 倒序）。"""
    if not codes:
        return {}
    rows = db.query(model).filter(model.fund_code.in_(codes)).order_by(model.report_date.desc()).all()
    seen: Dict[str, Any] = {}
    for row in rows:
        if row.fund_code not in seen:
            seen[row.fund_code] = row
    return seen


def _completeness(summary: Dict[str, Any]) -> Dict[str, Any]:
    missing = [label for key, label in COMPLETENESS_FIELDS if summary.get(key) is None]
    covered = len(COMPLETENESS_FIELDS) - len(missing)
    return {
        'covered': covered,
        'total': len(COMPLETENESS_FIELDS),
        'coverage': 'available' if covered == len(COMPLETENESS_FIELDS) else ('partial' if covered else 'unavailable'),
        'missing': missing,
        'basis': _COMPLETENESS_BASIS,
        'reason': None if covered else '本地无定期报告正文扩展指标，四项证据均未披露',
    }


def build_fund_evidence_summaries(db: Session, fund_codes: Iterable[str]) -> Dict[str, Dict[str, Any]]:
    """批量取自选行 / 速览抽屉 / 探索榜单所需的基金证据摘要（一次查询两种源表）。"""
    from app.domains.funds.models import FundHolderStructure, FundPeriodicReportMetrics  # noqa: PLC0415

    codes = sorted({c for c in fund_codes if c})
    if not codes:
        return {}
    periodic = _latest_by_fund(db, FundPeriodicReportMetrics, codes)
    holders = _latest_by_fund(db, FundHolderStructure, codes)
    out: Dict[str, Dict[str, Any]] = {}
    for code in codes:
        p = periodic.get(code)
        h = holders.get(code)
        institution = None if p is None else p.institution_share_ratio
        if institution is None and h is not None:
            institution = h.institution_ratio
        weighted = None if p is None else p.weighted_avg_nav_profit_rate
        nav_growth = None if p is None else p.nav_growth_rate
        gap = None
        gap_reason = None
        if weighted is None or nav_growth is None:
            gap_reason = '本期加权平均净值利润率与份额净值增长率需同期披露，缺其一不给资金加权差'
        else:
            gap = round(float(weighted) - float(nav_growth), 4)
        row: Dict[str, Any] = {
            'coverage': 'unavailable',
            'available': False,
            'period': None,
            'institution_ratio': _num(institution),
            'manager_holding_range': None if p is None else p.manager_holding_range,
            'manager_holding_lower_wan': None if p is None else _num(p.manager_holding_lower_wan),
            'profitable_investor_ratio': None if p is None else _num(p.profitable_investor_ratio),
            'weighted_avg_nav_profit_rate': _num(weighted),
            'nav_growth_rate': _num(nav_growth),
            'weighted_minus_time_pp': gap,
            'weighted_gap_reason': gap_reason,
            'alignment_disclosed': bool(p is not None and p.manager_holding_range),
            'basis': _EVIDENCE_BASIS,
            'alignment_basis': _ALIGNMENT_BASIS,
            'reason': None,
        }
        row['evidence_completeness'] = _completeness(row)
        row['available'] = row['evidence_completeness']['covered'] > 0
        row['coverage'] = row['evidence_completeness']['coverage']
        period = getattr(p, 'report_date', None) or getattr(h, 'report_date', None)
        if row['institution_ratio'] is None and row['manager_holding_range'] is None:
            row['reason'] = '本地无该基金的定期报告正文扩展指标 / F10 持有人结构数据'
        row['period'] = period.isoformat() if hasattr(period, 'isoformat') else None
        out[code] = row
    return out


def build_fund_evidence_summary(db: Session, fund_code: Optional[str]) -> Dict[str, Any]:
    """单只基金的证据摘要；无代码时返回显式 unavailable。"""
    if not fund_code:
        return {
            'coverage': 'unavailable',
            'available': False,
            'period': None,
            'institution_ratio': None,
            'manager_holding_range': None,
            'manager_holding_lower_wan': None,
            'profitable_investor_ratio': None,
            'weighted_avg_nav_profit_rate': None,
            'nav_growth_rate': None,
            'weighted_minus_time_pp': None,
            'weighted_gap_reason': '无基金代码',
            'alignment_disclosed': False,
            'evidence_completeness': {
                'covered': 0,
                'total': len(COMPLETENESS_FIELDS),
                'coverage': 'unavailable',
                'missing': [label for _, label in COMPLETENESS_FIELDS],
                'basis': _COMPLETENESS_BASIS,
                'reason': '无基金代码',
            },
            'basis': _EVIDENCE_BASIS,
            'alignment_basis': _ALIGNMENT_BASIS,
            'reason': '无基金代码',
        }
    return build_fund_evidence_summaries(db, [fund_code]).get(fund_code) or {}


def _institution_trend(db: Session, fund_code: str, limit: int = 6) -> List[Dict[str, Any]]:
    """机构占比按报告期对齐的最近若干期趋势（periodic 优先、F10 cyrjg 兜底）。"""
    from app.domains.funds.models import FundHolderStructure, FundPeriodicReportMetrics  # noqa: PLC0415

    p_rows = (
        db.query(FundPeriodicReportMetrics)
        .filter(FundPeriodicReportMetrics.fund_code == fund_code)
        .order_by(FundPeriodicReportMetrics.report_date.desc())
        .limit(limit)
        .all()
    )
    h_rows = (
        db.query(FundHolderStructure)
        .filter(FundHolderStructure.fund_code == fund_code)
        .order_by(FundHolderStructure.report_date.desc())
        .limit(limit)
        .all()
    )
    by_date: Dict[Any, Dict[str, Any]] = {}
    for row in h_rows:
        by_date[row.report_date] = {
            'period': row.report_date.isoformat(),
            'institution_ratio': _num(row.institution_ratio),
            'retail_ratio': _num(row.retail_ratio),
            'source': 'f10_cyrjg',
        }
    for row in p_rows:
        inst = row.institution_share_ratio
        retail = row.retail_share_ratio
        if inst is None and row.report_date in by_date:
            continue
        by_date[row.report_date] = {
            'period': row.report_date.isoformat(),
            'institution_ratio': _num(inst),
            'retail_ratio': _num(retail),
            'source': 'periodic_report_metrics',
        }
    return [by_date[d] for d in sorted(by_date, reverse=True)[:limit]]


def build_fund_holder_profit(db: Session, fund_code: Optional[str]) -> Dict[str, Any]:
    """基金详情页「持有人与利润」模块（与用户账户累计收益明确区分口径）。"""
    summary = build_fund_evidence_summary(db, fund_code)
    if not fund_code:
        return {
            **summary,
            'holder_structure': None,
            'profit_fees': None,
            'fund_return_caliber': None,
            'holding_layers': None,
            'institution_trend': [],
            'account_caliber_note': _EVIDENCE_BASIS,
        }
    from app.services.manager.manager_evidence_on_demand import (  # noqa: PLC0415
        ensure_identity_maintenance,
        ensure_periodic_report,
    )

    ensure_periodic_report(db, fund_code)
    ensure_identity_maintenance(db)
    holder = build_holder_structure(db, fund_code)
    profit = build_profit_fees(db, fund_code)
    fact = {'holder_structure': holder, 'profit_fees': profit}
    return {
        **summary,
        'holder_structure': holder,
        'profit_fees': profit,
        'fund_return_caliber': build_fund_return_caliber(fact),
        'holding_layers': build_holding_layers(db, fund_code, profit),
        'institution_trend': _institution_trend(db, fund_code),
        'account_caliber_note': (
            '本模块为基金层面公开披露口径（持有人结构与定期报告利润/费用/换手）；'
            '「累计收益」为用户账户已实现盈亏、账户 XIRR 为个人现金流口径，三者分母不同，不混用'
        ),
    }


def build_manager_evidence_reuse(db: Session, mgr_code: Optional[str]) -> Dict[str, Any]:
    """经理详情页复用块：在管产品矩阵 + 代表作自持 + P7 职业生涯时间轴与跨公司段。"""
    from app.domains.funds.models import Manager  # noqa: PLC0415
    from app.services.manager.manager_code import bare_manager_code  # noqa: PLC0415
    from app.services.manager.manager_representative import _candidates  # noqa: PLC0415

    code = bare_manager_code(mgr_code) if mgr_code else None
    from app.services.manager.manager_evidence_on_demand import (  # noqa: PLC0415
        ensure_identity_maintenance,
        ensure_manager_history,
    )

    ensure_manager_history(db, code or '')
    ensure_identity_maintenance(db)
    mgr = db.query(Manager).filter(Manager.mgr_code == code).first() if code else None
    matrix = build_product_matrix(db, code, mgr.id if mgr else None)
    rep_holding = None
    rep_fund_code = None
    if mgr is not None:
        from datetime import date  # noqa: PLC0415

        candidates = [c for c in _candidates(db, mgr.id, date.today()) if c.get('is_current')]
        if candidates:
            rep_fund_code = candidates[0].get('fund_code')
            rep_holding = build_holder_structure(db, rep_fund_code).get('manager_holding')
    from app.services.manager.manager_career_service import build_career_fact_blocks  # noqa: PLC0415

    career = (
        build_career_fact_blocks(db, code)
        if code
        else {
            'career_timeline': {
                'coverage': 'unavailable',
                'window': '5y',
                'include_history': True,
                'identity_status': 'unconfirmed',
                'segments': [],
                'gaps': [],
                'breakpoints': [],
                'company_bands': [],
                'benchmark_code': '885001.WI',
                'reason': '缺少经理编码',
            },
            'cross_company': {
                'coverage': 'unavailable',
                'company_count': 0,
                'company_names': [],
                'stint_count': 0,
                'covered_years': 0.0,
                'gap_count': 0,
                'annualized_dispersion_pp': None,
                'narrative': '无经理编码，无法汇总跨公司任职事实',
                'disclaimer': '跨公司稳定性仅为可核验任职事实汇总，不是投资评分或建议',
            },
            'career_window': {
                'coverage': 'unavailable',
                'default': '5y',
                'options': ['3y', '5y', 'all'],
                'benchmark_code': '885001.WI',
            },
        }
    )
    return {
        'coverage': 'available' if matrix.get('available') or rep_holding else 'unavailable',
        'available': bool(matrix.get('available') or rep_holding),
        'basis': '在管产品指标矩阵与代表作经理自持区间复用经理深度报告 P6-1/P6-2 事实层，不另立算法',
        'reason': None if (matrix.get('available') or rep_holding) else '该经理无在管产品矩阵或自持区间披露',
        'product_matrix': matrix,
        'representative_fund_code': rep_fund_code,
        'representative_holding': rep_holding,
        **career,
    }


__all__ = [
    'COMPLETENESS_FIELDS',
    'build_fund_evidence_summaries',
    'build_fund_evidence_summary',
    'build_fund_holder_profit',
    'build_manager_evidence_reuse',
]
