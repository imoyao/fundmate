# -*- coding: utf-8 -*-
"""自选品类视图统一表的「展示专用」字段（#4022）。

品类视图（按单一 ``asset_type`` 筛选）需要展示该品类的核心指标，而原有
``watchlist_display/fields.py`` 只覆盖可转债条款 / 指数估值 / 基金回撤 / 经理旧展示
字段。本模块补齐：

- 经理：华泰综合评分（``manager_score`` htbr overall）、天天任职年化与在管基金数
  （``manager_score`` ttfund）、近3年回撤 / 夏普 / 波动率（同一 ttfund payload 的
  ``risk_metrics``，复用已预取行、零额外查询）、在管规模、权威代表作；
- 基金：基金经理关联（``fund_managers`` + 在任标记）、规模 / 基金公司 / 晨星评级 /
  风格 / 股票仓位、同类夏普分位（``fund_risk_ranking.peer_percentiles_for`` 页内批量，
  列设置默认隐藏可选列）；区间与年化收益由 ``compute_fund_return_fields`` 复用近 3 年
  ``daily_worth`` 预取结果计算；
- 可转债新字段（价格 / 转股价值 / 剩余规模 / 正股 / 双低）在 ``fields.py`` 的条款
  快照路径写入，本模块不重复处理。

全部为展示专用字段：**不新增上游抓取、不进排序白名单**，由页级 ``BatchContext``
只对当前页 symbol 批量预取（与 ``fill_page_display_fields`` 同一时机）。
缺失一律 ``None``，前端渲染 ``—``。
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Optional

from sqlalchemy import func

from app.core.coerce import to_float_or_none
from app.core.constants import MANAGER_SYMBOL_PREFIX
from app.core.symbol_utils import bare_code
from app.core.time_utils import today_shanghai
from app.domains.funds.models import (
    DailyWorth,
    Fund,
    FundCompany,
    FundManager,
    Manager,
    ManagerScore,
    ManagerTenure,
)
from app.services.fund_metrics import load_nav_points
from app.services.manager.manager_code import bare_manager_code
from app.services.manager.manager_representative import build_manager_representative

#: 基金区间收益窗口（自然日）：与 ``fund_performance._PERIODS`` 的 1m / 1y / 3y 对齐
_RETURN_WINDOW_1M = 30
_RETURN_WINDOW_1Y = 365
_RETURN_WINDOW_3Y = 1095
#: 年化至少需要覆盖一年，否则短期波动被放大成无意义的年化值
_MIN_ANNUALIZE_DAYS = 365


def _is_manager_symbol(symbol: Optional[str]) -> bool:
    return (symbol or '').strip()[: len(MANAGER_SYMBOL_PREFIX)].upper() == MANAGER_SYMBOL_PREFIX


def _payload_dict(row: ManagerScore) -> dict:
    payload = row.payload_json
    return payload if isinstance(payload, dict) else {}


def _overall_dimension(payload: dict) -> Optional[dict]:
    """华泰综合评分（上游第 7 条独立记录，不是前端加权总分）。"""
    dimensions = payload.get('dimensions')
    if not isinstance(dimensions, list):
        return None
    for item in dimensions:
        if isinstance(item, dict) and item.get('key') == 'overall':
            return item
    return None


def _ttfund_risk_year3(payload: dict, metric: str) -> Optional[float]:
    """天天 ``risk_metrics.<metric>.year_3.value``（回撤为正数幅度%，与经理详情页一致）。"""
    risk = payload.get('risk_metrics')
    if not isinstance(risk, dict):
        return None
    block = risk.get(metric)
    if not isinstance(block, dict):
        return None
    cell = block.get('year_3')
    return to_float_or_none(cell.get('value')) if isinstance(cell, dict) else None


def _prefetch_manager_fields(db, symbols: list[str]) -> dict[str, dict]:
    """经理行：评分 / 年化 / 规模 / 代表作（按 watchlist symbol 索引）。"""
    out: dict[str, dict] = {}
    mgr_symbols = [s for s in symbols if _is_manager_symbol(s)]
    if not mgr_symbols:
        return out
    codes = {bare_manager_code(s) for s in mgr_symbols if bare_manager_code(s)}
    if not codes:
        return out
    managers = db.query(Manager).filter(func.lower(Manager.mgr_code).in_(codes)).all()
    by_code = {(m.mgr_code or '').lower(): m for m in managers}
    scores = db.query(ManagerScore).filter(func.lower(ManagerScore.mgr_code).in_(codes)).all()
    scores_by_code: dict[str, dict[str, ManagerScore]] = {}
    for row in scores:
        scores_by_code.setdefault((row.mgr_code or '').lower(), {})[row.provider] = row

    for sym in mgr_symbols:
        code = bare_manager_code(sym)
        mgr = by_code.get(code)
        if mgr is None:
            continue
        rec: dict[str, Any] = {
            'manager_scale': to_float_or_none(mgr.sum_scale),
            'manager_representative': build_manager_representative(db, mgr.id),
        }
        by_provider = scores_by_code.get(code, {})
        htbr = by_provider.get('htbr')
        if htbr is not None:
            payload = _payload_dict(htbr)
            overall = _overall_dimension(payload)
            if overall:
                rec['manager_score_percent'] = to_float_or_none(overall.get('percent'))
                rec['manager_score_rank'] = overall.get('rank')
                rec['manager_score_peer_count'] = overall.get('peer_count')
                rec['manager_score_as_of'] = htbr.as_of or payload.get('as_of')
        ttfund = by_provider.get('ttfund')
        if ttfund is not None:
            payload = _payload_dict(ttfund)
            performance = payload.get('performance') if isinstance(payload.get('performance'), dict) else {}
            profile = payload.get('profile') if isinstance(payload.get('profile'), dict) else {}
            rec['manager_annualized_return'] = to_float_or_none(performance.get('annualized_return'))
            rec['manager_fund_count'] = profile.get('current_fund_count')
            rec['manager_max_drawdown_3y'] = _ttfund_risk_year3(payload, 'max_drawdown')
            rec['manager_sharpe_3y'] = _ttfund_risk_year3(payload, 'sharpe')
            rec['manager_volatility_3y'] = _ttfund_risk_year3(payload, 'volatility')
        out[sym] = rec
    return out


def _prefetch_fund_sharpe_peer_map(db, codes: list[str]) -> dict[str, float]:
    """页内基金「同类夏普分位」（0-100，越大越好）；同类样本 <5 或无快照的不出值。"""
    from app.services.fund_risk_ranking import peer_percentiles_for

    pcts = peer_percentiles_for(db, codes)
    return {code: v for code in codes if (v := to_float_or_none((pcts.get(code) or {}).get('sharpe'))) is not None}


def _prefetch_fund_fields(db, symbols: list[str]) -> dict[str, dict]:
    """基金行：经理关联 / 规模 / 公司 / 评级 / 风格 / 仓位（按裸基金码索引）。"""
    out: dict[str, dict] = {}
    codes = sorted({bare_code(s) for s in symbols if bare_code(s)})
    if not codes:
        return out
    funds = db.query(Fund).filter(Fund.fund_code.in_(codes)).all()
    if not funds:
        return out
    fund_ids = [f.id for f in funds]
    company_ids = sorted({f.company_id for f in funds if f.company_id})
    companies = (
        dict(db.query(FundCompany.id, FundCompany.name).filter(FundCompany.id.in_(company_ids)).all())
        if company_ids
        else {}
    )

    managers_by_fund: dict[int, list[dict]] = {}
    for fund_id, mgr_code, name in (
        db.query(FundManager.fund_id, Manager.mgr_code, Manager.name)
        .join(Manager, Manager.id == FundManager.mgr_id)
        .filter(FundManager.fund_id.in_(fund_ids))
        .all()
    ):
        managers_by_fund.setdefault(fund_id, []).append(
            {'code': (mgr_code or '').lower(), 'name': name, 'is_current': False}
        )
    current_by_fund: dict[int, set[str]] = {}
    for fund_id, mgr_code in (
        db.query(ManagerTenure.fund_id, Manager.mgr_code)
        .join(Manager, Manager.id == ManagerTenure.mgr_id)
        .filter(ManagerTenure.fund_id.in_(fund_ids), ManagerTenure.current.is_(True))
        .all()
    ):
        current_by_fund.setdefault(fund_id, set()).add((mgr_code or '').lower())
    for fund_id, items in managers_by_fund.items():
        current = current_by_fund.get(fund_id, set())
        for item in items:
            item['is_current'] = item['code'] in current
        # 在任优先，其次按姓名稳定排序
        items.sort(key=lambda x: (not x['is_current'], x['name'] or '', x['code']))

    peer_map = _prefetch_fund_sharpe_peer_map(db, [f.fund_code for f in funds])
    for fund in funds:
        out[fund.fund_code] = {
            'fund_sharpe_peer_percentile': peer_map.get(fund.fund_code),
            'fund_managers': managers_by_fund.get(fund.id, []),
            'fund_scale': to_float_or_none(fund.scale),
            'fund_company': companies.get(fund.company_id),
            'fund_morningstar_rating': fund.morningstar_rating,
            'fund_dominant_style': fund.dominant_style,
            'fund_equity_position': to_float_or_none(fund.equity_position),
        }
    return out


def prefetch_category_fields(db, symbols: list[str]) -> dict[str, dict]:
    """页内批量预取入口（``BatchContext`` 调用一次）。"""
    return {
        'manager': _prefetch_manager_fields(db, symbols),
        'fund': _prefetch_fund_fields(db, symbols),
    }


# ── 基金区间收益 / 年化（复用 3 年 daily_worth 预取行）──


def _interval_return(points: list[tuple[date, float]], start_date: date) -> Optional[float]:
    """区间收益率（%）：起点取 ≥ start_date 的首个有效点，终点取序列末点。"""
    if len(points) < 2:
        return None
    start_idx = next((i for i, (d, _) in enumerate(points) if d >= start_date), 0)
    nav_start = points[start_idx][1]
    nav_end = points[-1][1]
    if nav_start is None or nav_end is None or nav_start <= 0:
        return None
    return round((nav_end / nav_start - 1) * 100, 2)


def _annualized_return(points: list[tuple[date, float]], since: date) -> Optional[float]:
    """最长近 3 年窗口年化（%）；覆盖不足 365 天不出值（不拿短期年化冒充）。"""
    window = [(d, n) for d, n in points if d >= since]
    if len(window) < 2:
        return None
    d0, n0 = window[0]
    d1, n1 = window[-1]
    days = (d1 - d0).days
    if days < _MIN_ANNUALIZE_DAYS or n0 <= 0:
        return None
    value = (n1 / n0) ** (365.0 / days) - 1.0
    if value != value or abs(value) == float('inf'):
        return None
    return round(value * 100, 2)


def compute_fund_return_fields(rows: list, today: Optional[date] = None) -> dict[str, Optional[float]]:
    """由近 3 年 ``daily_worth`` 行（需含 date/acc_nav/unit_nav）计算区间与年化收益。

    与 ``fund_performance._interval_return`` 同口径（累计净值优先、缺失回退单位净值）。
    """
    points = [(d, float(nav)) for d, nav in load_nav_points(rows) if nav is not None and float(nav) > 0]
    if len(points) < 2:
        return {}
    base = today or today_shanghai()
    return {
        'fund_return_1m': _interval_return(points, base - timedelta(days=_RETURN_WINDOW_1M)),
        'fund_return_1y': _interval_return(points, base - timedelta(days=_RETURN_WINDOW_1Y)),
        'fund_return_3y': _interval_return(points, base - timedelta(days=_RETURN_WINDOW_3Y)),
        'fund_return_ytd': _interval_return(points, date(base.year, 1, 1)),
        'fund_annualized_3y': _annualized_return(points, base - timedelta(days=_RETURN_WINDOW_3Y)),
    }


# ── 字段写入 ──


def _apply_from_data(out: dict, symbol: str, asset_type: str, data: dict[str, dict], returns: dict) -> None:
    kind = (asset_type or '').lower()
    if kind == 'manager':
        rec = (data.get('manager') or {}).get(symbol)
        if rec:
            out.update(rec)
        return
    if kind == 'fund':
        code = bare_code(symbol)
        rec = (data.get('fund') or {}).get(code)
        if rec:
            out.update(rec)
        if returns:
            out.update(returns)


def apply_category_fields_cached(out: dict, symbol: str, asset_type: str, ctx) -> None:
    """批量 ctx 版：数据已由 ``BatchContext._prefetch_display_fields`` 预取。"""
    _apply_from_data(out, symbol, asset_type, ctx.get_category_fields(), ctx.get_fund_return(symbol))


def apply_category_fields_uncached(out: dict, symbol: str, asset_type: str, db) -> None:
    """逐行查库回退版（导出等不走 ctx 的路径）。"""
    kind = (asset_type or '').lower()
    if kind not in ('manager', 'fund'):
        return
    data = prefetch_category_fields(db, [symbol])
    returns: dict = {}
    if kind == 'fund':
        code = bare_code(symbol)
        if code:
            since = today_shanghai() - timedelta(days=_RETURN_WINDOW_3Y)
            rows = (
                db.query(DailyWorth.fund_code, DailyWorth.date, DailyWorth.acc_nav, DailyWorth.unit_nav)
                .filter(DailyWorth.fund_code == code, DailyWorth.date >= since)
                .order_by(DailyWorth.date)
                .all()
            )
            returns = compute_fund_return_fields(rows)
    _apply_from_data(out, symbol, asset_type, data, returns)
