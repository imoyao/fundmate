# -*- coding: utf-8 -*-
"""基金历史持仓 / 行业配置：补缺规划与明细写入（#4066 后续）。

供两处共用，**单一写入口**：

- 月度低频 job ``fund_history_holdings``（``services/sync/jobs/fund_history_holdings_job.py``）：
  先 :func:`plan_history_backfill` 查库判定「哪些基金缺哪些期」，只对缺期基金补缺失年份；
  补齐后常态零外部请求；
- 手工脚本 ``scripts/backfill_fund_history_holdings.py``（按显式 ``--codes`` / 年份范围一次回填）。

**只写明细表** ``fund_holdings`` / ``fund_industry_allocs``，绝不写 ``funds.equity_position``
标量（旧期覆盖最新期会失真；标量归每周 ``fund_position`` job）。

窗口对齐 ``manager_deep_analysis.WINDOW_YEARS = 3``：补「最新已披露报告期所在年 + 前两年」内、
基金成立锚点之后应有却缺失的季度。基金成立锚点取 ``funds.create_time`` 与
``fund_scale_history`` 最早报告日的**较早者**（两者都可能缺：create_time 覆盖 12%、
scale_history 覆盖 272/309）；两者都无时退回窗口起点。**只处理已至少有一期持仓行的基金**
（纯债等无股票敞口基金不追；新基金等每周 ``fund_position`` 写入首期后下一月再补）。
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

#: 与经理深度分析窗口一致（``manager_deep_analysis.WINDOW_YEARS``），避免补了用不上的更早历史
HISTORY_WINDOW_YEARS = 3
#: 单次调度最多处理多少只（先补缺口大/池子靠前的，剩余下月继续；控制单轮耗时与上游压力）
MAX_BACKFILL_FUNDS_PER_RUN = 50
#: 每次上游请求后的间隔秒数（逐只串行、错峰，避免撞东财限流）
REQUEST_SLEEP_SECONDS = 1.2

_QUARTER_ENDS: Dict[int, Tuple[int, int]] = {1: (3, 31), 2: (6, 30), 3: (9, 30), 4: (12, 31)}


# ── 报告期与窗口 ────────────────────────────────────────────────────────


def parse_quarter(value: Any) -> Optional[Tuple[int, int]]:
    """``'2026Q3'`` → ``(2026, 3)``；格式不对返回 ``None``。"""
    text = str(value or '').strip()
    if len(text) != 6 or text[4] != 'Q' or not text[:4].isdigit() or text[5] not in '1234':
        return None
    return (int(text[:4]), int(text[5]))


def quarter_end(period: Tuple[int, int]) -> date:
    year, quarter = period
    month, day = _QUARTER_ENDS[quarter]
    return date(year, month, day)


def window_quarters(latest_period: str, years: int = HISTORY_WINDOW_YEARS) -> List[Tuple[str, date]]:
    """生成窗口内应覆盖的报告期（含截止日）：最新期所在年向前 ``years`` 个自然年，截至最新期。"""
    latest = parse_quarter(latest_period)
    if latest is None:
        return []
    out: List[Tuple[str, date]] = []
    for year in range(latest[0] - years + 1, latest[0] + 1):
        for quarter in range(1, 5):
            if (year, quarter) > latest:
                continue
            out.append((f'{year}Q{quarter}', quarter_end((year, quarter))))
    return out


def latest_report_period(db) -> Optional[str]:
    """全库最新已披露报告期（``fund_holdings`` 与 ``fund_industry_allocs`` 取较大者）。"""
    from sqlalchemy import func

    from app.domains.funds.models import FundHolding, FundIndustryAlloc

    holding_max = db.query(func.max(FundHolding.report_period)).scalar()
    industry_max = db.query(func.max(FundIndustryAlloc.report_period)).scalar()
    values = [v for v in (holding_max, industry_max) if v]
    return max(values) if values else None


# ── 补缺规划 ────────────────────────────────────────────────────────────


def _as_date(value: Any) -> Optional[date]:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return None


def _load_period_sets(db, model, codes: Sequence[str]) -> Dict[str, Set[str]]:
    if not codes:
        return {}
    rows = db.query(model.fund_code, model.report_period).filter(model.fund_code.in_(list(codes))).distinct().all()
    out: Dict[str, Set[str]] = {}
    for code, period in rows:
        if period:
            out.setdefault(code, set()).add(period)
    return out


def _fund_anchors(db, codes: Sequence[str]) -> Dict[str, date]:
    """基金成立锚点：create_time 与 scale_history 最早报告日中较早者。"""
    from sqlalchemy import func

    from app.domains.funds.models import Fund, FundScaleHistory

    if not codes:
        return {}
    anchors: Dict[str, date] = {}
    for code, create_time in db.query(Fund.fund_code, Fund.create_time).filter(Fund.fund_code.in_(list(codes))).all():
        anchor = _as_date(create_time)
        if anchor is not None:
            anchors[code] = anchor
    scale_rows = (
        db.query(FundScaleHistory.fund_code, func.min(FundScaleHistory.report_date))
        .filter(FundScaleHistory.fund_code.in_(list(codes)))
        .group_by(FundScaleHistory.fund_code)
        .all()
    )
    for code, first_report in scale_rows:
        anchor = _as_date(first_report)
        if anchor is None:
            continue
        existed = anchors.get(code)
        if existed is None or anchor < existed:
            anchors[code] = anchor
    return anchors


def _missing_for_fund(
    window: Sequence[Tuple[str, date]],
    anchor: Optional[date],
    have_holdings: Set[str],
    have_industry: Set[str],
) -> List[str]:
    """窗口内缺失的报告期；``have_industry`` 为空（QDII 等本就无行业披露）时不强求行业。"""
    missing: List[str] = []
    for period, period_end in window:
        if anchor is not None and period_end < anchor:
            continue
        holdings_gap = period not in have_holdings
        industry_gap = bool(have_industry) and period not in have_industry
        if holdings_gap or industry_gap:
            missing.append(period)
    return missing


def plan_history_backfill(
    db,
    codes: Sequence[str],
    *,
    limit: int = MAX_BACKFILL_FUNDS_PER_RUN,
    latest_period: Optional[str] = None,
    window_years: int = HISTORY_WINDOW_YEARS,
) -> Dict[str, Any]:
    """查库判定目标池里哪些基金缺历史期次（**零外部请求**），返回待补计划。

    返回 ``{'codes': [...], 'years_by_code': {code: [year,...]},
    'missing_periods_by_code': {code: [...]}, 'deferred': n,
    'pool_size': n, 'latest_period': '...'|None}``。
    仅「已有至少一期持仓行」的基金入候选（纯债等无股票敞口不追）；按目标池顺序截断 ``limit``，
    ``deferred`` 记录被截断只数（下轮继续，不静默丢弃）。
    """
    pool = list(dict.fromkeys(str(c).strip() for c in (codes or []) if str(c).strip()))
    empty: Dict[str, Any] = {
        'codes': [],
        'years_by_code': {},
        'missing_periods_by_code': {},
        'deferred': 0,
        'pool_size': len(pool),
        'latest_period': None,
    }
    if not pool:
        return empty
    from app.domains.funds.models import FundHolding, FundIndustryAlloc

    latest = latest_period or latest_report_period(db)
    empty['latest_period'] = latest
    if not latest:
        return empty
    window = window_quarters(latest, window_years)
    if not window:
        return empty
    holdings_map = _load_period_sets(db, FundHolding, pool)
    industry_map = _load_period_sets(db, FundIndustryAlloc, pool)
    anchors = _fund_anchors(db, pool)

    candidates: List[Tuple[str, List[int], List[str]]] = []
    for code in pool:
        have_holdings = holdings_map.get(code) or set()
        if not have_holdings:
            continue
        missing = _missing_for_fund(window, anchors.get(code), have_holdings, industry_map.get(code) or set())
        if not missing:
            continue
        years = sorted({int(period[:4]) for period in missing})
        candidates.append((code, years, missing))

    deferred = max(0, len(candidates) - limit)
    picked = candidates[:limit]
    return {
        'codes': [item[0] for item in picked],
        'years_by_code': {item[0]: item[1] for item in picked},
        'missing_periods_by_code': {item[0]: item[2] for item in picked},
        'deferred': deferred,
        'pool_size': len(pool),
        'latest_period': latest,
    }


# ── 明细写入（只写两张明细表，不碰 funds 标量）──────────────────────────


def existing_periods(db, model, fund_code: str) -> Set[str]:
    """该基金在 ``model`` 表里**已有行**的报告期集合（按 ``(fund_code, report_period)`` 判）。"""
    rows = db.query(model.report_period).filter(model.fund_code == fund_code).distinct().all()
    return {p for (p,) in rows if p}


def select_missing_periods(periods, existing, overwrite: bool = False) -> List[str]:
    """待写报告期：默认只留 ``existing`` 之外的期次；``overwrite=True`` 时全部返回（保序去重）。"""
    ordered = list(dict.fromkeys(periods))
    if overwrite:
        return ordered
    return [p for p in ordered if p not in existing]


def _delete_period_rows(db, model, fund_code: str, period: str) -> None:
    """删掉该基金该报告期在该明细表里的旧行（仅 ``--overwrite`` 路径调用）。"""
    db.query(model).filter(model.fund_code == fund_code, model.report_period == period).delete(
        synchronize_session=False
    )


def _write_holdings(db, fund_code, records, periods, overwrite: bool, source: str) -> int:
    """把 ``periods`` 内的持仓期次写入 ``fund_holdings``（不 commit），返回写入行数。"""
    from app.domains.funds.models import FundHolding
    from app.services.adapters.akshare_adapter.core import holding_basis_of

    rows = 0
    cleared: Set[str] = set()
    seen_keys: Set[tuple] = set()
    for rec in records:
        period = rec['report_period']
        if period not in periods:
            continue
        holdings = rec.get('holdings') or []
        if not holdings:
            continue
        if overwrite and period not in cleared:
            _delete_period_rows(db, FundHolding, fund_code, period)
            cleared.add(period)
        basis = rec.get('holding_basis') or holding_basis_of(int(period[-1]))
        report_date = rec.get('report_date')
        for item in holdings:
            key = (period, basis, item['stock_code'])
            if key in seen_keys:
                continue
            seen_keys.add(key)
            db.add(
                FundHolding(
                    fund_code=fund_code,
                    report_period=period,
                    report_date=report_date,
                    holding_basis=basis,
                    stock_code=item['stock_code'],
                    stock_name=item.get('stock_name'),
                    ratio=item.get('ratio'),
                    shares=item.get('shares'),
                    market_value=item.get('market_value'),
                    rank=item.get('rank'),
                    source=source,
                )
            )
            rows += 1
    return rows


def _write_industry(db, fund_code, records, periods, overwrite: bool, source: str) -> int:
    """把 ``periods`` 内的行业期次写入 ``fund_industry_allocs``（不 commit），返回写入行数。"""
    from app.domains.funds.models import FundIndustryAlloc

    rows = 0
    cleared: Set[str] = set()
    seen_keys: Set[tuple] = set()
    for rec in records:
        period = rec['report_period']
        if period not in periods:
            continue
        items = rec.get('items') or []
        if not items:
            continue
        if overwrite and period not in cleared:
            _delete_period_rows(db, FundIndustryAlloc, fund_code, period)
            cleared.add(period)
        report_date = rec.get('report_date')
        for item in items:
            key = (period, item['industry_code'])
            if key in seen_keys:
                continue
            seen_keys.add(key)
            db.add(
                FundIndustryAlloc(
                    fund_code=fund_code,
                    report_period=period,
                    report_date=report_date,
                    industry_code=item['industry_code'],
                    industry_name=item.get('industry_name'),
                    scheme=item.get('scheme'),
                    ratio=item.get('ratio'),
                    source=source,
                )
            )
            rows += 1
    return rows


def persist_history(db, fund_code, holdings_records, industry_records, overwrite: bool = False) -> dict:
    """把一只基金的多期持仓 / 行业配置写入两张明细表（不 commit、**不碰 ``funds`` 标量**）。"""
    from app.domains.funds.models import FundHolding, FundIndustryAlloc
    from app.services.sync.jobs.fund_position_job import HOLDING_SOURCE, INDUSTRY_SOURCE

    holding_periods = select_missing_periods(
        [r['report_period'] for r in holdings_records],
        existing_periods(db, FundHolding, fund_code),
        overwrite,
    )
    industry_periods = select_missing_periods(
        [r['report_period'] for r in industry_records],
        existing_periods(db, FundIndustryAlloc, fund_code),
        overwrite,
    )
    holding_rows = _write_holdings(db, fund_code, holdings_records, set(holding_periods), overwrite, HOLDING_SOURCE)
    industry_rows = _write_industry(db, fund_code, industry_records, set(industry_periods), overwrite, INDUSTRY_SOURCE)
    return {
        'holdings_periods': holding_periods,
        'holdings_rows': holding_rows,
        'industry_periods': industry_periods,
        'industry_rows': industry_rows,
    }
