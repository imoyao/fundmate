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

from sqlalchemy import func, text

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
from app.domains.stocks.models import StockValuation
from app.services.fund.fund_metrics import load_nav_points
from app.services.manager.manager_code import bare_manager_code
from app.services.manager.manager_representative import batch_manager_representatives
from app.services.stock.stock_valuation_service import _to_wind_code

#: 基金区间收益窗口（自然日）：与 ``fund_performance._PERIODS`` 的 1m / 1y / 3y 对齐
_RETURN_WINDOW_1M = 30
_RETURN_WINDOW_1Y = 365
_RETURN_WINDOW_3Y = 1095
#: 年化至少需要覆盖一年，否则短期波动被放大成无意义的年化值
_MIN_ANNUALIZE_DAYS = 365
#: 风格标签市值分桶用的三只规模指数（与 manager_holdings._SIZE_INDEX_CODES 同口径）
_SIZE_INDEX_CODES = ('000300', '000905', '000852')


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


def _load_latest_holdings_map(db, codes: list[str]) -> dict[str, tuple[str, list]]:
    """每只基金最新报告期重仓（组内优先 full，与 manager_holdings._load_latest_holdings 同口径）。"""
    from app.domains.funds.models import FundHolding
    from app.services.penetration import BASIS_FULL

    rows = (
        db.query(
            FundHolding.fund_code,
            FundHolding.report_period,
            FundHolding.holding_basis,
            FundHolding.stock_code,
            FundHolding.ratio,
        )
        .filter(FundHolding.fund_code.in_(codes))
        .all()
    )
    by_code: dict[str, list] = {}
    for r in rows:
        by_code.setdefault(r.fund_code, []).append(r)
    latest: dict[str, tuple[str, list]] = {}
    for code, items in by_code.items():
        period = max(r.report_period for r in items)
        same = [r for r in items if r.report_period == period]
        full = [r for r in same if r.holding_basis == BASIS_FULL]
        chosen = full or same
        basis = BASIS_FULL if full else (chosen[0].holding_basis or 'unknown')
        latest[code] = (basis, chosen)
    return latest


def _load_top1_industry_map(db, codes: list[str]) -> dict[str, float]:
    """每只基金 csrc 最新期第一大行业占净值比。"""
    from app.domains.funds.models import FundIndustryAlloc

    rows = (
        db.query(FundIndustryAlloc.fund_code, FundIndustryAlloc.report_period, FundIndustryAlloc.ratio)
        .filter(FundIndustryAlloc.fund_code.in_(codes), FundIndustryAlloc.scheme == 'csrc')
        .all()
    )
    by_code: dict[str, list] = {}
    for r in rows:
        by_code.setdefault(r.fund_code, []).append(r)
    out: dict[str, float] = {}
    for code, items in by_code.items():
        period = max(r.report_period for r in items)
        vals = [float(r.ratio) for r in items if r.report_period == period and r.ratio is not None]
        if vals:
            out[code] = round(max(vals), 2)
    return out


def _load_size_index_members(db, stock_codes: list[str]) -> tuple[set[str], set[str], set[str]]:
    """三只规模指数成分（300 / 500 / 1000）按持仓股定向查。"""
    from app.domains.indices.models import IndexConstituent

    if not stock_codes:
        return set(), set(), set()
    rows = (
        db.query(IndexConstituent.index_code, IndexConstituent.symbol)
        .filter(
            IndexConstituent.index_code.in_(_SIZE_INDEX_CODES),
            IndexConstituent.symbol.in_(stock_codes),
        )
        .all()
    )
    return (
        {r.symbol for r in rows if r.index_code == '000300'},
        {r.symbol for r in rows if r.index_code == '000905'},
        {r.symbol for r in rows if r.index_code == '000852'},
    )


def _size_bucket_shares(rows: list, s300: set, s905: set, s852: set) -> tuple[Optional[float], Optional[float]]:
    """市值覆盖率与沪深300 占比（与 manager_holdings._build_style_labels 同口径）。"""
    large = mid = small = other = 0.0
    for r in rows:
        if r.ratio is None or not r.stock_code:
            continue
        w = float(r.ratio)
        if r.stock_code in s300:
            large += w
        elif r.stock_code in s905:
            mid += w
        elif r.stock_code in s852:
            small += w
        else:
            other += w
    total = large + mid + small + other
    covered = large + mid + small
    return (
        round(covered / total * 100, 1) if total > 0 else None,
        round(large / covered * 100, 1) if covered > 0 else None,
    )


def _style_labels_for_fund(
    code: str,
    basis: str,
    rows: list,
    top1: Optional[float],
    s300: set,
    s905: set,
    s852: set,
) -> list[dict]:
    """单只代表作的风格标签（纯装配 + judge_style）。"""
    from app.services.manager.manager_style import FundStyleMetrics, judge_style

    ratios = sorted((float(r.ratio) for r in rows if r.ratio is not None), reverse=True)
    top10: Optional[float] = None
    if ratios and not (basis == 'top10' and len(ratios) < 10):
        top10 = round(sum(ratios[:10]), 2)
    coverage, large_share = _size_bucket_shares(rows, s300, s905, s852)
    metrics = FundStyleMetrics(
        fund_code=code,
        top10_ratio=top10,
        holding_basis=basis,
        top_industry_ratio=top1,
        size_covered_pct=coverage,
        size_large_share=large_share,
        report_period=rows[0].report_period if rows else None,
    )
    return [label.as_dict() for label in judge_style(metrics)]


def _prefetch_manager_style_labels(db, rep_codes: list[str]) -> dict[str, list[dict]]:
    """页内批量计算经理代表作的投资风格标签（#2044 纯函数判据，#4024 可选列）。

    与 ``manager_holdings._build_style_labels`` 同口径：三张源表各一次 IN 查询，
    纯内存按最新报告期（组内优先 full）装配 ``FundStyleMetrics`` 后调用 ``judge_style``；
    数据不足维度诚实缺席，无可用维度返回 ``[]``（前端显示 ``—``）。
    """
    codes = sorted({c for c in rep_codes if c})
    if not codes:
        return {}
    latest = _load_latest_holdings_map(db, codes)
    top1_map = _load_top1_industry_map(db, codes)
    stock_codes = sorted({r.stock_code for _, rows in latest.values() for r in rows if r.stock_code})
    s300, s905, s852 = _load_size_index_members(db, stock_codes)
    return {
        code: _style_labels_for_fund(code, basis, rows, top1_map.get(code), s300, s905, s852)
        for code, (basis, rows) in latest.items()
    }


def _apply_manager_score_fields(rec: dict, by_provider: dict) -> None:
    """把 htbr 综合评分与 ttfund 任职年化 / 风险指标写入 rec。"""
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


def _prefetch_manager_fields(db, symbols: list[str]) -> dict[str, dict]:
    """经理行：评分 / 年化 / 规模 / 代表作 / 风格标签（按 watchlist symbol 索引）。"""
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

    # 先按 manager 收集代表作 fund_code，再一次性批量算风格标签（#4024）。
    # 代表作本身也一次批量取（旧实现逐位 `build_manager_representative` → 每位经理一套
    # 候选 + 年化点查，8 位经理 173 条 SQL / 3.1 秒）；挑选判据不变。
    reps_by_mgr = batch_manager_representatives(db, [m.id for m in by_code.values()])
    rep_by_sym: dict[str, dict] = {}
    for sym in mgr_symbols:
        mgr = by_code.get(bare_manager_code(sym))
        if mgr is None:
            continue
        rep_by_sym[sym] = reps_by_mgr.get(mgr.id) or {}
    style_map = _prefetch_manager_style_labels(
        db, [rep.get('fund_code') for rep in rep_by_sym.values() if rep.get('fund_code')]
    )

    for sym, rep in rep_by_sym.items():
        mgr = by_code.get(bare_manager_code(sym))
        rec: dict[str, Any] = {
            'manager_scale': to_float_or_none(mgr.sum_scale),
            'manager_representative': rep,
            'manager_style_labels': style_map.get(rep.get('fund_code'), []),
        }
        _apply_manager_score_fields(rec, scores_by_code.get(bare_manager_code(sym), {}))
        out[sym] = rec
    return out


def _prefetch_fund_sharpe_peer_map(db, codes: list[str]) -> dict[str, float]:
    """页内基金「同类夏普分位」（0-100，越大越好）；同类样本 <5 或无快照的不出值。"""
    from app.services.fund.fund_risk_ranking import peer_percentiles_for

    pcts = peer_percentiles_for(db, codes)
    return {code: v for code in codes if (v := to_float_or_none((pcts.get(code) or {}).get('sharpe'))) is not None}


def _prefetch_fund_tenure_returns(db, start_by_code: dict[str, str]) -> dict[str, float]:
    """页内批量计算基金现任经理任期年化（%，两点口径，与 manager_representative._annualized 同源）。

    ``start_by_code`` 为 ``{fund_code: 现任经理最早任期起点}``；只取起点后首个净值点与
    最新末个净值点，各走 ``daily_worth(fund_code, date)`` 唯一索引的 ``order_by + limit 1``；
    累计净值优先、缺失回退单位净值，覆盖不足 ``_MIN_ANNUALIZE_DAYS`` 天或净值缺失不出值。
    """
    pairs = [(code, start) for code, start in start_by_code.items() if start is not None]
    if not pairs:
        return {}
    # 单条 CTE + 相关子查询，每只基金两次索引点查（lo = ≥start 首点；hi = 末点），
    # 与 batch.py::_prefetch_watchlist_items 的 price_at_added 同构，无 N+1。
    params: dict = {}
    values_sql = []
    for i, (code, start_iso) in enumerate(pairs):
        params[f'c{i}'] = code
        params[f'd{i}'] = start_iso
        values_sql.append(f'(:c{i}, :d{i})')
    sql = text(
        'WITH c(fund_code, start_d) AS (VALUES ' + ','.join(values_sql) + ') '
        'SELECT c.fund_code AS code, '
        '(SELECT date FROM daily_worth WHERE fund_code = c.fund_code '
        '  AND date >= c.start_d ORDER BY date ASC LIMIT 1) AS lo_date, '
        '(SELECT acc_nav FROM daily_worth WHERE fund_code = c.fund_code '
        '  AND date >= c.start_d ORDER BY date ASC LIMIT 1) AS lo_acc, '
        '(SELECT unit_nav FROM daily_worth WHERE fund_code = c.fund_code '
        '  AND date >= c.start_d ORDER BY date ASC LIMIT 1) AS lo_unit, '
        '(SELECT date FROM daily_worth WHERE fund_code = c.fund_code '
        '  ORDER BY date DESC LIMIT 1) AS hi_date, '
        '(SELECT acc_nav FROM daily_worth WHERE fund_code = c.fund_code '
        '  ORDER BY date DESC LIMIT 1) AS hi_acc, '
        '(SELECT unit_nav FROM daily_worth WHERE fund_code = c.fund_code '
        '  ORDER BY date DESC LIMIT 1) AS hi_unit '
        'FROM c'
    )
    out: dict[str, float] = {}
    for r in db.execute(sql, params):
        d0 = date.fromisoformat(r.lo_date) if isinstance(r.lo_date, str) else r.lo_date
        d1 = date.fromisoformat(r.hi_date) if isinstance(r.hi_date, str) else r.hi_date
        if d0 is None or d1 is None or (d1 - d0).days < _MIN_ANNUALIZE_DAYS:
            continue
        # 首末任一点 acc_nav 缺失即整体回退 unit_nav（与 _annualized 一致，不混用口径）
        if r.lo_acc is not None and r.hi_acc is not None:
            from_nav, to_nav = to_float_or_none(r.lo_acc), to_float_or_none(r.hi_acc)
        else:
            from_nav, to_nav = to_float_or_none(r.lo_unit), to_float_or_none(r.hi_unit)
        if from_nav is None or to_nav is None or from_nav <= 0:
            continue
        value = (to_nav / from_nav) ** (365.0 / (d1 - d0).days) - 1.0
        if value != value or abs(value) == float('inf'):
            continue
        out[r.code] = round(value * 100, 2)
    return out


def _fund_managers_map(db, fund_ids: list[int]) -> dict[int, list[dict]]:
    """每只基金的关联经理（在任优先，其次按姓名稳定排序）。"""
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
        items.sort(key=lambda x: (not x['is_current'], x['name'] or '', x['code']))
    return managers_by_fund


def _fund_tenure_start_map(db, funds: list) -> dict[str, str]:
    """每只基金现任经理最早任期起点（ISO 日期，供两点净值口径批量算年化）。"""
    id_to_code = {f.id: f.fund_code for f in funds}
    out: dict[str, str] = {}
    for fund_id, start in (
        db.query(ManagerTenure.fund_id, func.min(ManagerTenure.start_date))
        .filter(ManagerTenure.fund_id.in_(list(id_to_code)), ManagerTenure.current.is_(True))
        .group_by(ManagerTenure.fund_id)
        .all()
    ):
        code = id_to_code.get(fund_id)
        if code and start is not None:
            out[code] = start.isoformat() if isinstance(start, date) else start
    return out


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
    managers_by_fund = _fund_managers_map(db, fund_ids)
    tenure_map = _prefetch_fund_tenure_returns(db, _fund_tenure_start_map(db, funds))
    peer_map = _prefetch_fund_sharpe_peer_map(db, [f.fund_code for f in funds])
    for fund in funds:
        out[fund.fund_code] = {
            'fund_sharpe_peer_percentile': peer_map.get(fund.fund_code),
            'fund_manager_tenure_return': tenure_map.get(fund.fund_code),
            'fund_managers': managers_by_fund.get(fund.id, []),
            'fund_scale': to_float_or_none(fund.scale),
            'fund_company': companies.get(fund.company_id),
            'fund_morningstar_rating': fund.morningstar_rating,
            'fund_dominant_style': fund.dominant_style,
            'fund_equity_position': to_float_or_none(fund.equity_position),
        }
    return out


def _prefetch_stock_fields(db, symbols: list[str]) -> dict[str, dict]:
    """个股行（#4035）：按 Wind 代码取最新交易日一行 PE/PB + 近 5 年分位。"""
    wind_codes = sorted({_to_wind_code(s) for s in symbols if _to_wind_code(s)})
    if not wind_codes:
        return {}
    rows = (
        db.query(StockValuation)
        .filter(StockValuation.wind_code.in_(wind_codes))
        .order_by(StockValuation.trade_date.desc())
        .all()
    )
    out: dict[str, dict] = {}
    for row in rows:
        if row.wind_code in out:
            continue  # 已按 trade_date 倒序，首行即最新交易日
        out[row.wind_code] = {
            'stock_pe': to_float_or_none(row.pe),
            'stock_pb': to_float_or_none(row.pb),
            'stock_pe_percentile': to_float_or_none(row.pe_percentile),
            'stock_pb_percentile': to_float_or_none(row.pb_percentile),
            'stock_valuation_date': str(row.trade_date) if row.trade_date else None,
        }
    return out


def prefetch_category_fields(db, symbols: list[str]) -> dict[str, dict]:
    """页内批量预取入口（``BatchContext`` 调用一次）。"""
    return {
        'manager': _prefetch_manager_fields(db, symbols),
        'fund': _prefetch_fund_fields(db, symbols),
        'stock': _prefetch_stock_fields(db, symbols),
    }


# ── 基金区间收益 / 年化（复用 3 年 daily_worth 预取行）──


def _interval_return(points: list[tuple[date, float]], start_date: date) -> Optional[float]:
    """区间收益率（%）：起点取 ≥ start_date 的首个有效点，终点取序列末点。

    **起点落在末点之后时返回 None，不退化到首点**（与 `fund_performance._interval_return`
    同修，2027-01）：数据陈旧时窗口起点晚于最新净值，退化取首点会把整段序列涨幅
    当成该窗口收益，多个窗口复读同一个数字。
    """
    if len(points) < 2:
        return None
    start_idx = next((i for i, (d, _) in enumerate(points) if d >= start_date), None)
    if start_idx is None:
        return None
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


def compute_fund_return_fields(rows: list) -> dict[str, Optional[float]]:
    """由近 3 年 ``daily_worth`` 行（需含 date/acc_nav/unit_nav）计算区间与年化收益。

    与 ``fund_performance._interval_return`` 同口径（累计净值优先、缺失回退单位净值）。

    窗口**锚定序列末点（最新净值日）**而非 wall-clock 今天：数据陈旧时拿今天做基准，
    每个窗口的起点都会落在末点之后（→ 全 None）；锚在末点，窗口之间仍可互相比较，
    且与 `fund_risk_metrics._shape_gain_ready` 的 `as_of` 截断语义一致。
    """
    points = [(d, float(nav)) for d, nav in load_nav_points(rows) if nav is not None and float(nav) > 0]
    if len(points) < 2:
        return {}
    base = points[-1][0]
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
        return
    if kind == 'stock':
        wind_code = _to_wind_code(symbol)
        rec = (data.get('stock') or {}).get(wind_code) if wind_code else None
        if rec:
            out.update(rec)


def apply_category_fields_cached(out: dict, symbol: str, asset_type: str, ctx) -> None:
    """批量 ctx 版：数据已由 ``BatchContext._prefetch_display_fields`` 预取。"""
    _apply_from_data(out, symbol, asset_type, ctx.get_category_fields(), ctx.get_fund_return(symbol))


def apply_category_fields_uncached(out: dict, symbol: str, asset_type: str, db) -> None:
    """逐行查库回退版（导出等不走 ctx 的路径）。"""
    kind = (asset_type or '').lower()
    if kind not in ('manager', 'fund', 'stock'):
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
