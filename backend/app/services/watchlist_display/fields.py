# -*- coding: utf-8 -*-
"""自选列表的「展示专用」enrich（可延后到分页之后补算）。

四个 enricher（可转债条款 / 指数估值 / 基金最大回撤 / 跨渠道关联）+ 投顾品类指标，
**均不在 `USER_SORTABLE_FIELDS` 白名单内**，即排序不依赖它们；而它们各自要按 symbol
查库（基金回撤还需按 fund_code 扫 `daily_worth` 近 3 年序列，是列表接口最贵的单点，
实测占总耗时 ~55%），故与「基础行组装」分文件：调用方可以只对**本页**行调用
`apply_deferred_display_fields`，而不必为全量行付出这笔开销。

每个字段组都提供 `_apply_*_fields`（逐行查库）与 `_apply_*_fields_cached`
（批量 `BatchContext`）两版，口径必须逐字一致——差异只在取数方式。
"""

from datetime import date, timedelta
from typing import Optional

from sqlalchemy import or_

from app.core.coerce import to_float_or_none as _to_float
from app.core.constants import ALLOCATION_LABELS
from app.core.symbol_utils import bare_code
from app.domains.funds.models import AdvisorHolding, AdvisorPortfolio, ChannelLink, DailyWorth
from app.domains.indices.models import IndexValuation
from app.domains.securities.models import ConvertibleBondAdjustLog, ConvertibleBondTerm
from app.services.fund_metrics import compute_max_drawdown, load_nav_points
from app.services.fund_type_names import lookup_fund_type_names
from app.services.manager_display_enrich import (
    build_manager_display,
    lookup_manager_display,
)
from app.services.watchlist_display.batch import (
    DRAWDOWN_FIXED_WINDOW_DAYS,
    DRAWDOWN_FIXED_WINDOW_LABEL,
    DRAWDOWN_MIN_SAMPLES,
    BatchContext,
)
from app.services.watchlist_display.category_fields import (
    apply_category_fields_cached,
    apply_category_fields_uncached,
)


def _bond_double_low(price: Optional[float], premium_rate: Optional[float]) -> Optional[float]:
    """双低 = 转债价格 + 转股溢价率（`premium_rate` 已是百分数，如 52.54 = 52.54%）。

    任一缺失返回 None（不拿 0 兜底）；口径与集思录「价格 + 溢价率×100」一致。
    """
    if price is None or premium_rate is None:
        return None
    return round(price + premium_rate, 2)


def _apply_bond_fields(out: dict, symbol: str, db) -> None:
    """可转债条款 enrich（#1285 消费侧 / #1393）。

    仅当 convertible_bond_terms 命中该 symbol 时填充（表未落库/非转债则一律保持
    None，前端据此显示 `—`，不渲染假数据）。
    """
    term = db.query(ConvertibleBondTerm).filter_by(symbol=symbol).first()
    if term is None:
        _apply_bond_adjust_fields(
            out,
            db.query(ConvertibleBondAdjustLog)
            .filter_by(symbol=symbol)
            .order_by(ConvertibleBondAdjustLog.shareholder_meeting_date.desc())
            .all(),
        )
        return
    out['bond_convert_price'] = _to_float(term.convert_price)
    out['bond_convert_value'] = _to_float(term.convert_value)
    out['bond_price'] = _to_float(term.price)
    out['bond_premium_rate'] = _to_float(term.premium_rate)
    out['bond_double_low'] = _bond_double_low(out['bond_price'], out['bond_premium_rate'])
    out['bond_force_redeem_price'] = _to_float(term.force_redeem_price)
    out['bond_redeem_count'] = term.redeem_count
    out['bond_redeem_required'] = term.redeem_required
    out['bond_redeem_status'] = term.redeem_status
    out['bond_rating'] = term.rating
    out['bond_maturity_date'] = term.maturity_date
    out['bond_remain_size'] = _to_float(term.remain_size)
    out['bond_issue_size'] = _to_float(term.issue_size)
    out['bond_stock_name'] = term.stock_name
    # 条款增强两列（#1400 / #2575）：正股 PB / YTM。
    # 均为**当期快照值**，未落库或本期无意义时保持 None（前端显 `—`）。
    # ytm 尤其要注意：深度价内债的 YTM 是 -500% 这类无意义数，**宁缺勿滥**。
    out['bond_stock_pb'] = _to_float(term.stock_pb)
    out['bond_ytm'] = _to_float(term.ytm)
    # 下修历史三列（#2585 PR2）——独立于条款表命中与否（下修记录与条款快照
    # 来源不同步，只查条款表会漏掉「有下修史但条款未落库」的券）。
    _apply_bond_adjust_fields(
        out,
        db.query(ConvertibleBondAdjustLog)
        .filter_by(symbol=symbol)
        .order_by(ConvertibleBondAdjustLog.shareholder_meeting_date.desc())
        .all(),
    )


def _apply_bond_adjust_fields(out: dict, rows: list) -> None:
    """下修历史三列（#2585 PR2）填充：次数 / 最近下修日 / 最近一次下修的底价。

    `rows` 为该 symbol 的全部下修记录（建议按股东大会日降序）；空列表 = job
    未抓过或确无下修记录，三个字段保持 None，前端显 `—`（不用 0 兜底，
    避免「确有下修但尚未抓取」与「抓过确认为 0」两种口径在前端混淆）。
    """
    if not rows:
        return
    out['bond_adjust_count'] = len(rows)
    out['bond_last_adjust_date'] = rows[0].shareholder_meeting_date.isoformat()
    out['bond_adjust_floor_price'] = _to_float(rows[0].adjust_floor_price)


def _apply_index_valuation_fields(out: dict, symbol: str, db) -> None:
    """指数估值 enrich（#1285 消费侧「指数」品类 / #1394）。

    取该指数**最新一期**估值（历史序列留给后续的估值详情页）；表为空或该指数没有
    官方估值文件时保持 None —— 前端显示 `—`，不编造数据。
    """
    code = bare_code(symbol)
    if not code:
        return
    row = (
        db.query(IndexValuation)
        .filter(IndexValuation.index_code == code)
        .order_by(IndexValuation.trade_date.desc())
        .first()
    )
    if row is None:
        return
    out['index_pe'] = _to_float(row.pe_1)
    out['index_pe_2'] = _to_float(row.pe_2)
    out['index_dividend_yield'] = _to_float(row.dividend_yield_1)
    out['index_valuation_date'] = row.trade_date


def _apply_fund_drawdown_fields(out: dict, symbol: str, asset_type: str, db) -> None:
    """基金最大回撤 enrich（口径见设计 §3.10「存口径元数据，不只存数字」）。

    **本期口径**：固定窗口「近 3 年」，日频，基于 `daily_worth.acc_nav`（累计净值）
    自算，`basis='fixed_3y'`。

    为何不是「现任经理任期」：§3.10 对**主动权益类**要求绑定有效管理人任期，该档位
    依赖经理任期 / 历任任期业绩 / 同类排名数据（均未接入），故本期不产出
    `current_tenure` / `prev_tenure` 两档；字段与前端色板已按 basis 预留，
    数据接入后只需在此处改 `basis` 选择逻辑，算法与服务层无需改动。
    """
    # 仅场外基金：daily_worth 按 6 位基金代码存净值；货基用万份收益口径，不适用本算法
    if (asset_type or '').lower() != 'fund':
        return
    code = bare_code(symbol)
    if not code:
        return

    since = date.today() - timedelta(days=DRAWDOWN_FIXED_WINDOW_DAYS)
    rows = (
        db.query(DailyWorth)
        .filter(DailyWorth.fund_code == code, DailyWorth.date >= since)
        .order_by(DailyWorth.date)
        .all()
    )
    result = compute_max_drawdown(load_nav_points(rows))
    if result is None or result.sample_size < DRAWDOWN_MIN_SAMPLES:
        out['fund_max_drawdown_basis'] = 'insufficient'
        return

    out['fund_max_drawdown'] = round(result.max_drawdown, 2)
    out['fund_max_drawdown_basis'] = 'fixed_3y'
    out['fund_max_drawdown_window'] = DRAWDOWN_FIXED_WINDOW_LABEL
    out['fund_max_drawdown_as_of'] = result.as_of


def _apply_channel_link_fields(out: dict, symbol: str, db) -> None:
    """跨渠道关联 enrich（#1285 设计 §3.8）：数量角标 + 浮层明细。

    `channel_links` 存**有向**关系（index→etf），但本函数按裸代码**双向查**并对任一端
    都返回「另一侧」清单：指数行看到 ETF、ETF 行看到指数，前端无需判断方向。
    无关联时不写字段（前端渲染 `—`）。
    """
    code = bare_code(symbol)
    if not code:
        return
    rows = db.query(ChannelLink).filter(or_(ChannelLink.from_symbol == code, ChannelLink.to_symbol == code)).all()
    if not rows:
        return
    links = []
    for r in rows:
        if r.from_symbol == code:
            links.append({'code': r.to_symbol, 'name': r.to_name, 'link_type': r.link_type})
        else:
            links.append({'code': r.from_symbol, 'name': r.from_name, 'link_type': r.link_type})
    out['link_count'] = len(links)
    out['links'] = links


def _apply_bond_fields_cached(out: dict, symbol: str, ctx: BatchContext) -> None:
    term = ctx.get_bond_term(symbol)
    if term is not None:
        out['bond_convert_price'] = _to_float(term.convert_price)
        out['bond_convert_value'] = _to_float(term.convert_value)
        out['bond_price'] = _to_float(term.price)
        out['bond_premium_rate'] = _to_float(term.premium_rate)
        out['bond_double_low'] = _bond_double_low(out['bond_price'], out['bond_premium_rate'])
        out['bond_force_redeem_price'] = _to_float(term.force_redeem_price)
        out['bond_redeem_count'] = term.redeem_count
        out['bond_redeem_required'] = term.redeem_required
        out['bond_redeem_status'] = term.redeem_status
        out['bond_rating'] = term.rating
        out['bond_maturity_date'] = term.maturity_date
        out['bond_remain_size'] = _to_float(term.remain_size)
        out['bond_issue_size'] = _to_float(term.issue_size)
        out['bond_stock_name'] = term.stock_name
        # 条款增强两列（#1400 / #2575）：正股 PB / YTM。
        # 均为**当期快照值**，未落库或本期无意义时保持 None（前端显 `—`）。
        # ytm 尤其要注意：深度价内债的 YTM 是 -500% 这类无意义数，**宁缺勿滥**。
        out['bond_stock_pb'] = _to_float(term.stock_pb)
        out['bond_ytm'] = _to_float(term.ytm)
    # 下修历史三列（#2585 PR2）——与条款表命中与否解耦（理由同非缓存路径）。
    agg = ctx.get_bond_adjust(symbol)
    if agg:
        out['bond_adjust_count'] = agg['count']
        out['bond_last_adjust_date'] = agg['last'].shareholder_meeting_date.isoformat()
        out['bond_adjust_floor_price'] = _to_float(agg['last'].adjust_floor_price)


def _apply_index_valuation_fields_cached(out: dict, symbol: str, ctx: BatchContext) -> None:
    row = ctx.get_index_valuation(symbol)
    if row is None:
        return
    out['index_pe'] = _to_float(row.pe_1)
    out['index_pe_2'] = _to_float(row.pe_2)
    out['index_dividend_yield'] = _to_float(row.dividend_yield_1)
    out['index_valuation_date'] = row.trade_date


def _apply_fund_drawdown_fields_cached(out: dict, symbol: str, asset_type: str, ctx: BatchContext) -> None:
    if (asset_type or '').lower() != 'fund':
        return
    dd = ctx.get_fund_drawdown(symbol)
    if not dd:
        out['fund_max_drawdown_basis'] = 'insufficient'
        return
    out['fund_max_drawdown'] = dd['max_drawdown']
    out['fund_max_drawdown_basis'] = dd['basis']
    out['fund_max_drawdown_window'] = dd['window']
    out['fund_max_drawdown_as_of'] = dd['as_of']


def _apply_fund_type_field(out: dict, symbol: str, asset_type: str, db) -> None:
    """基金小类名（`funds → fund_types`，源 CNB #1864）。

    只有基金行有意义；名录未收录 / 未同步类型时保持 `None`（前端回退 `type_label`
    大类「基金」）——**不编造**小类，也不按 6 位码形态猜（裸码跨码空间，见 core/venues）。
    """
    if (asset_type or '').lower() != 'fund':
        return
    name = lookup_fund_type_names(db, [symbol]).get(bare_code(symbol))
    if name:
        out['fund_type'] = name


def _apply_fund_type_field_cached(out: dict, symbol: str, asset_type: str, ctx: BatchContext) -> None:
    if (asset_type or '').lower() != 'fund':
        return
    name = ctx.get_fund_type(symbol)
    if name:
        out['fund_type'] = name


def _apply_manager_display_fields(out: dict, symbol: str, asset_type: str, db) -> None:
    """经理行走查版：代表作 / 从业年限 / 任职年化（源 CNB #1864）。

    非经理行一律跳过（字段保持缺省，前端不渲染该区块）。
    """
    if (asset_type or '').lower() != 'manager':
        return
    out.update(lookup_manager_display(db, symbol))


def _apply_manager_display_fields_cached(out: dict, symbol: str, asset_type: str, ctx: BatchContext) -> None:
    if (asset_type or '').lower() != 'manager':
        return
    mgr = ctx.get_manager(symbol)
    reps = ctx.get_manager_reps(symbol)
    out.update(build_manager_display(mgr, reps))


def _apply_channel_link_fields_cached(out: dict, symbol: str, ctx: BatchContext) -> None:
    rows = ctx.get_channel_links(symbol)
    if not rows:
        return
    code = bare_code(symbol)
    links = []
    for r in rows:
        if r.from_symbol == code:
            links.append({'code': r.to_symbol, 'name': r.to_name, 'link_type': r.link_type})
        else:
            links.append({'code': r.from_symbol, 'name': r.from_name, 'link_type': r.link_type})
    out['link_count'] = len(links)
    out['links'] = links


# ── 投顾品类差异化指标（#1167 / #1392 / #1468）──
# 三处调用方（逐行查库 / 批量 ctx / 持仓虚拟行）曾各抄一份 12 个指标的元组与
# 30 行赋值，改一个字段要改三处；收口到 `_write_advisor_fields` 一份字段表。
_ADVISOR_METRIC_KEYS = (
    'return_1d',
    'return_1w',
    'return_1m',
    'return_1q',
    'return_6m',
    'return_1y',
    'return_ytd',
    'return_since_incep',
    'max_drawdown',
    'excess_return',
    # #1468 且慢组合补充指标（GetStrategyDetails 实时抓取）
    'volatility',
    'sharpe_ratio',
)
# 非数值的元信息字段（命中投顾再覆盖，非投顾保持 None 以便前端 key 齐全）
_ADVISOR_TEXT_KEYS = (
    'advisor_platform',
    'advisor_host',
    'advisor_strategy_type',
    'advisor_org_name',
    'advisor_benchmark',
    'advisor_allocation',
    'advisor_allocation_label',
    'advisor_product_type',
    'advisor_strategy_summary',
    'advisor_nav',
    'advisor_nav_date',
    'advisor_source_url',
)


def _write_advisor_fields(out: dict, advisor, ratios, missing_holding_count=None) -> None:
    """把投顾元信息 / 区间指标 / 持仓集中度写进 out。

    ``advisor is None`` 时全部字段置缺省值（等价于「非投顾标的」，前端据此渲染 `—`）；
    ``ratios`` 为 ``advisor_holdings.after_ratio`` 列表（空 → 持仓数 0、集中度 None）。
    ``missing_holding_count`` 只为兼容持仓虚拟行的历史口径（无投顾时给 0 而非 None）。
    """
    for key in _ADVISOR_METRIC_KEYS:
        out[key] = None
    for key in _ADVISOR_TEXT_KEYS:
        out[key] = None
    out['advisor_holding_count'] = missing_holding_count
    out['advisor_concentration'] = None
    if advisor is None:
        return
    out['advisor_platform'] = advisor.platform
    out['advisor_host'] = advisor.host
    out['advisor_strategy_type'] = advisor.strategy_type
    out['advisor_org_name'] = advisor.org_name
    for key in _ADVISOR_METRIC_KEYS:
        out[key] = _to_float(getattr(advisor, key))
    out['advisor_benchmark'] = advisor.benchmark
    # 配置目标（五笔钱）：key 与中文标签都给，前端免于手抄一份词表
    alloc = advisor.allocation
    out['advisor_allocation'] = alloc
    out['advisor_allocation_label'] = ALLOCATION_LABELS.get(alloc, alloc) if alloc else None
    out['advisor_product_type'] = advisor.product_type
    out['advisor_strategy_summary'] = advisor.strategy_summary
    out['advisor_nav'] = _to_float(advisor.nav)
    out['advisor_nav_date'] = advisor.nav_date.isoformat() if advisor.nav_date else None
    out['advisor_source_url'] = advisor.source_url
    # 持仓集中度：HHI = Σ(占比%²)，越高越集中；同时给持仓基金数（信息密度）
    if ratios:
        out['advisor_holding_count'] = len(ratios)
        out['advisor_concentration'] = round(sum(r * r for r in ratios), 1)
    else:
        out['advisor_holding_count'] = 0
        out['advisor_concentration'] = None


def _apply_advisor_fields(out: dict, symbol: str, db) -> None:
    """投顾品类差异化指标 enrich（#1392，逐行查库版）。

    命中 AdvisorPortfolio（按 code=symbol）时补充：平台/主理人/策略类型（#1167）+ 区间收益
    （return_1w/1m/1y/ytd/since_incep，来自天天 SYL_* 实测映射）+ 最大回撤/超额/业绩基准
    （API 不直接提供时为空）+ 持仓集中度（HHI = Σ占比²，由 advisor_holdings.after_ratio 现算）。
    非投顾标的（advisor 为 None）时上述字段一律置 None —— 前端品类列据此渲染 `—`，不编造。
    """
    advisor = db.query(AdvisorPortfolio).filter_by(code=symbol).first()
    ratios = None
    if advisor is not None:
        ratios = [
            float(r[0])
            for r in db.query(AdvisorHolding.after_ratio).filter_by(portfolio_id=advisor.id).all()
            if r[0] is not None
        ]
    _write_advisor_fields(out, advisor, ratios)


def _apply_advisor_fields_cached(out: dict, symbol: str, ctx: BatchContext) -> None:
    """批量 ctx 版（数据已由 `BatchContext._prefetch_advisors` 一次查齐）。"""
    advisor = ctx.get_advisor(symbol)
    ratios = ctx.get_advisor_ratios(symbol) if advisor is not None else None
    _write_advisor_fields(out, advisor, ratios)


def apply_deferred_display_fields(
    out: dict, symbol: str, asset_type: str, db, ctx: Optional[BatchContext] = None
) -> None:
    """「展示专用」enrich 统一入口（可延后到分页之后补算）。

    这四个 enricher 只填充**展示**字段（可转债条款 / 指数估值 / 基金最大回撤 /
    跨渠道关联），**均不在 `USER_SORTABLE_FIELDS` 白名单内**，即排序不依赖它们；
    而它们各自要按 symbol 查库（基金回撤还需按 fund_code 扫 `daily_worth` 近 3 年序列，
    是本接口最贵的单点，实测占总耗时 ~55%）。

    `list_items` 因此先用 `defer_display=True` 建全量行 → 排序 → 分页 → 只对本页补算，
    避免「页大小 20 却为 164 行全部算回撤」的浪费；`fields=lite` 则完全跳过
    （供前端仅取汇总口径的全量拉取使用，见 useWatchlistData.fetchAllItems）。

    ⚠️ 新增**展示专用**字段请加在此处，并确认未登记进 `USER_SORTABLE_FIELDS`；
    若新增字段需要参与排序，则不能延后，必须留在基础 enrich 内。
    """
    if ctx and ctx.need_display_fields:
        _apply_bond_fields_cached(out, symbol, ctx)
        _apply_index_valuation_fields_cached(out, symbol, ctx)
        _apply_fund_drawdown_fields_cached(out, symbol, asset_type, ctx)
        _apply_channel_link_fields_cached(out, symbol, ctx)
        _apply_fund_type_field_cached(out, symbol, asset_type, ctx)
        _apply_manager_display_fields_cached(out, symbol, asset_type, ctx)
        apply_category_fields_cached(out, symbol, asset_type, ctx)
    else:
        # 回退到逐行查库（兼容旧调用 / export_items_rows 等不传 ctx 的场景）
        _apply_bond_fields(out, symbol, db)
        _apply_index_valuation_fields(out, symbol, db)
        _apply_fund_drawdown_fields(out, symbol, asset_type, db)
        _apply_channel_link_fields(out, symbol, db)
        _apply_fund_type_field(out, symbol, asset_type, db)
        _apply_manager_display_fields(out, symbol, asset_type, db)
        apply_category_fields_uncached(out, symbol, asset_type, db)
