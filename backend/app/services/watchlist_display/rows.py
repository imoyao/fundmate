# -*- coding: utf-8 -*-
"""自选行的组装与列表编排（自选清单 ∪ 持仓补集）。

三层职责集中在此：
- `enrich_item`：单条自选模型 → 前端行（基础字段 + 持仓统计 + 展示专用字段）；
- `build_all_items` / `list_holding_items` 的合并与排序（与分组 count 口径一致）；
- `list_items_paginated` / `export_items_rows`：视图层下沉的编排（#1642 B 块），
  分支语义与下沉前逐字一致。

排序在**分页前**、展示字段补算在**分页后**——这是列表接口的性能关键，
分界点见 `fields.apply_deferred_display_fields` 的 docstring。
"""

from typing import Optional

from app.core.constants import TYPE_LABELS
from app.domains.positions.models import Position
from app.domains.watchlist.models import WatchlistItem
from app.domains.watchlist.schemas import WatchlistItemOut
from app.services.common.position_scope import active_holdings
from app.services.product.product_evidence import build_fund_evidence_summaries
from app.services.watchlist.watchlist_service import (
    compute_latest_quote,
    get_filtered_items_query,
    lookup_manager,
    resolve_item_display_name,
)
from app.services.watchlist_display.batch import BatchContext
from app.services.watchlist_display.fields import (
    _apply_advisor_fields,
    _apply_advisor_fields_cached,
    apply_deferred_display_fields,
)
from app.services.watchlist_display.holdings import (
    _compute_avg_current_price,
    _compute_holding_stats,
    _compute_position_market_value,
    _compute_price_at_added,
    list_holding_items,
)
from app.services.watchlist_display.sort import apply_user_sort


def _apply_identity_fields(out: dict, item: WatchlistItem, db, ctx: Optional[BatchContext]) -> None:
    """展示名 / 分组 / 标签（批量路径走 ctx 预取，兜底路径走 relationship）。"""
    if ctx:
        out['display_name'] = ctx.resolve_item_display_name(item)
        out['group_ids'] = ctx.get_group_ids(item.id)
        out['tag_ids'] = ctx.get_tag_ids(item.id)
        # 所属分组名称列表（#1332 排序用，避免前端再映射 group_ids）
        out['group_names'] = ctx.get_group_names(item.id)
        return
    # #1508 起**优先用 watchlist.name 快照**（创建时随搜索回显落库），快照缺失才走反查链。
    out['display_name'] = resolve_item_display_name(item, db)
    out['group_ids'] = [link.group_id for link in item.group_links]
    out['tag_ids'] = [link.tag_id for link in item.tag_links]
    out['group_names'] = [link.watchlist_group.name for link in item.group_links if link.watchlist_group]


def _write_quote_fields(out: dict, quote: Optional[dict], fallback_price) -> None:
    """最新价 / 涨跌幅（#1104）：行情优先，缺失才兜底到持仓快照均价。"""
    if quote:
        out['current_price'] = round(quote['close'], 4)
        out['change_pct'] = quote['change_pct']
        out['prev_close'] = quote.get('prev_close')
        out['price_as_of'] = quote['trade_date'].isoformat() if quote['trade_date'] else None
        return
    # 兜底路径下没有「上一价点」，prev_close / change_pct 留 None 由前端降级 `—`
    # （编一个出来会让「当日盈亏」变成假数字）。
    out['current_price'] = round(fallback_price, 2) if fallback_price else None
    out['change_pct'] = None
    out['prev_close'] = None
    out['price_as_of'] = None


def _write_holding_fields(out: dict, stats: Optional[dict]) -> None:
    """持仓数量 / 成本 / 浮动盈亏（无持仓时全部 None，前端显 `—`）。"""
    if stats:
        out['holding_quantity'] = stats['quantity']
        out['holding_cost_price'] = round(stats['cost_price'], 4)
        out['holding_pnl'] = round(stats['pnl'], 2)
        out['holding_pnl_percent'] = round(stats['pnl_percent'], 2)
        return
    out['holding_quantity'] = None
    out['holding_cost_price'] = None
    out['holding_pnl'] = None
    out['holding_pnl_percent'] = None


def _apply_quote_and_position(out: dict, item: WatchlistItem, db, family_id: int, ctx: Optional[BatchContext]) -> None:
    """行情 + 持仓统计段：批量路径全走 ctx，兜底路径逐 symbol 查库（同口径）。"""
    if ctx:
        quote = ctx.get_latest_quote(item.symbol)
        current_price = ctx.get_avg_current_price(item.symbol)
        position_market_value = ctx.get_position_market_value(item.symbol)
        stats = ctx.get_position_stats(item.symbol)
        price_at_added = ctx.get_price_at_added(item.symbol)
    else:
        quote = compute_latest_quote(db, item.symbol)
        current_price = _compute_avg_current_price(item.symbol, db, family_id)
        position_market_value = round(_compute_position_market_value(item.symbol, db, family_id), 2)
        stats = _compute_holding_stats(item.symbol, db, family_id)
        price_at_added = _compute_price_at_added(item, db)
    _write_quote_fields(out, quote, current_price)
    out['position_market_value'] = position_market_value
    _write_holding_fields(out, stats)
    out['price_at_added'] = price_at_added


def enrich_item(
    item: WatchlistItem, db, family_id: int, defer_display: bool = False, ctx: Optional[BatchContext] = None
) -> dict:
    """把自选模型实例组装成前端行（基础字段 + 持仓统计 + 展示专用字段）。"""
    out = WatchlistItemOut.model_validate(item).model_dump()
    # watchlist.asset_type 历史存放大写（STOCK/ETF/...），对外统一归一为小写，
    # 与后端 asset_types 单一来源（stock/etf/fund/bond/index）及 positions 域保持一致（#1171）。
    out['asset_type'] = item.asset_type.lower() if item.asset_type else None
    # 资产类型中文标签：单一来源 app.core.constants.TYPE_LABELS（#1171 枚举一致性），
    # 供前端「资产类型」列（#1332 候选列）直接展示，免前端再映射。
    out['type_label'] = TYPE_LABELS.get(out['asset_type']) or out['asset_type'] or ''
    # 传归一后的 asset_type：裸码跨表不唯一（SH000906 的 000906 同时命中 index_catalog
    # 与 funds），指数须据此优先查 index_catalog，否则会被错标成一只场外基金名（#1497）。
    _apply_identity_fields(out, item, db, ctx)
    # 投顾组合补充信息（#1167 / #1392 投顾品类差异化指标）：平台 / 主理人 / 策略类型 +
    # 区间收益 / 回撤 / 超额 / 业绩基准 / 持仓集中度。普通标的字段一律 None，
    # 前端 product 列按需渲染第二行元信息，品类列按 appliesTo=["portfolio"] 显示。
    if ctx:
        _apply_advisor_fields_cached(out, item.symbol, ctx)
    else:
        _apply_advisor_fields(out, item.symbol, db)
    # 基金经理补充信息（#1286）：所属基金公司名。
    mgr = ctx.get_manager(item.symbol) if ctx else lookup_manager(item.symbol, db)
    out['manager_company'] = mgr.company.name if mgr and mgr.company else None
    # 展示专用字段（可转债条款 / 指数估值 / 基金最大回撤 / 跨渠道关联）：
    # 排序不依赖它们，故支持延后到分页之后补算（见 apply_deferred_display_fields）。
    if not defer_display:
        apply_deferred_display_fields(out, item.symbol, item.asset_type, db, ctx)
    _apply_quote_and_position(out, item, db, family_id, ctx)
    # 持仓状态**读时派生**（#3855）：写路径不再维护 `watchlist.status`（停用「持仓即自选」后
    # 那个列只会变陈旧），故以「当前有无活跃持仓」为准：有 ⇒ HOLDING，无 ⇒ WATCHING。
    # 与列表 `status=HOLDING` 分支（`list_holding_items` 直接读 positions）同口径。
    stats = ctx.get_position_stats(item.symbol) if ctx else _compute_holding_stats(item.symbol, db, family_id)
    out['status'] = 'HOLDING' if stats else 'WATCHING'
    return out


def build_all_items(
    db,
    family_id,
    venue=None,
    search=None,
    tag_ids_str=None,
    favorite=False,
    group_id=None,
    defer_display=False,
    lite=False,
):
    """「全部」分组数据：自选清单 ∪ 真实持仓补集（同一 symbol 自选记录优先，去重）。

    语义（与分组 count 口径一致，保证「全部 N 条」与分组数字吻合）：
    - 自选条目走 get_filtered_items_query（不传 status），保留置顶排序字段；
    - 补集虚拟行仅当无附加筛选（tag/关注/分组）时追加——附加筛选的语义是
      「自选内的资产」子集，与持仓全集无交集，补行会引入「筛选不到却展示」的条目；
    - 排序：置顶优先，其次持仓市值降序（自选行与虚拟行统一口径）。
    """
    params = {
        'status': None,
        'venue': venue,
        'market': None,
        'group_id': group_id,
        'search': search,
        'favorite': favorite,
        'symbol': None,
        'tag_ids_str': tag_ids_str,
        'tag_id': None,
    }
    query, _ = get_filtered_items_query(db, family_id, **params)
    items = query.order_by(WatchlistItem.is_pinned.desc(), WatchlistItem.updated_at.desc()).all()

    # 收集所有 symbol（自选 + 持仓补集），创建 BatchContext
    all_symbols = [item.symbol for item in items]
    if not (tag_ids_str or favorite or group_id):
        holding_rows_raw = (
            active_holdings(db.query(Position.symbol)).filter(Position.family_id == family_id).distinct().all()
        )
        for (sym,) in holding_rows_raw:
            if sym not in all_symbols:
                all_symbols.append(sym)
    # need_display_fields：仅当「完整 enrich 且不延后」（导出路径）才在建 ctx 时预取
    # 展示字段；列表路径 defer_display=True，展示字段由 fill_page_display_fields 的
    # 页级 ctx 补算（只覆盖本页 ≤per_page 行，避免为全量行预取 3 年净值序列）。
    ctx = BatchContext(db, family_id, all_symbols, need_display_fields=not lite and not defer_display)

    data = [enrich_item(item, db, family_id, defer_display=defer_display, ctx=ctx) for item in items]

    if not (tag_ids_str or favorite or group_id):
        holding_rows = list_holding_items(
            db, family_id, venue=venue, search=search, defer_display=defer_display, lite=lite, ctx=ctx
        )
        watch_symbols = {item['symbol'] for item in data}
        for row in holding_rows:
            if row['symbol'] in watch_symbols:
                continue
            data.append(row)

    data.sort(key=lambda r: (not r['is_pinned'], -(r['position_market_value'] or 0)))
    return data


def _inject_evidence(data: list, db) -> list:
    """批量注入 P6-3 基金证据摘要（一次查询覆盖本批基金代码，避免逐行 N+1）。"""
    codes = [r['symbol'] for r in data if r.get('asset_type') == 'fund' and r.get('symbol') and 'evidence' not in r]
    if not codes:
        return data
    summaries = build_fund_evidence_summaries(db, codes)
    for row in data:
        if 'evidence' in row:
            continue
        row['evidence'] = summaries.get(row.get('symbol')) if row.get('asset_type') == 'fund' else None
    return data


def _finalize_page(data: list, params: dict, db, family_id: int) -> tuple[list, int]:
    """利益一致性筛选/排序 → 用户列排序 → 分页 → 页内展示字段补算。"""
    alignment = params.get('alignment_only') or params['sort_by'] == 'evidence_alignment'
    if alignment:
        _inject_evidence(data, db)
        if params.get('alignment_only'):
            data = [r for r in data if (r.get('evidence') or {}).get('alignment_disclosed')]
    data = apply_user_sort(data, params['sort_by'], params['sort_order'])
    total = len(data)
    per_page = max(min(params['per_page'] or 20, 200), 1)
    offset = (max(params['page'] or 1, 1) - 1) * per_page
    return fill_page_display_fields(data[offset : offset + per_page], db, params['fields'] == 'lite', family_id), total


def fill_page_display_fields(page_data: list, db, lite: bool, family_id: int) -> list:
    """对**已分页**的页内行补算展示专用字段（`fields=lite` 时跳过）。

    放在分页之后是本接口的性能关键：展示专用 enrich 按 symbol 查库，基金回撤还要扫
    3 年 `daily_worth` 序列，实测占本接口总耗时约 55%（全量 164 行 vs 页内 20 行，
    相差一个数量级）。排序不依赖这些字段（均未进 `USER_SORTABLE_FIELDS`），故可安全延后。

    展示字段用**页级** BatchContext 补算：预取只覆盖本页 symbol（≤ per_page 个），
    不复用全量行的 base ctx——base ctx 在列表路径不预取展示字段（见
    need_display_fields=False 的各分支），避免为 158 行预取 3 年净值序列。
    """
    if lite:
        return page_data
    page_symbols: list[str] = []
    seen = set()
    for row in page_data:
        s = row.get('symbol')
        if s and s not in seen:
            seen.add(s)
            page_symbols.append(s)
    if not page_symbols:
        return page_data
    # need_base_fields=False：只跑展示段（8a-8d），不为页内 20 行重复预取
    # 基础字段（行情/持仓聚合等已在列表分支的 base ctx 里做过）
    ctx = BatchContext(db, family_id, page_symbols, need_display_fields=True, need_base_fields=False)
    for row in page_data:
        symbol = row.get('symbol')
        if not symbol:
            continue
        apply_deferred_display_fields(row, symbol, row.get('asset_type') or '', db, ctx)
    return _inject_evidence(page_data, db)


def list_items_paginated(db, family_id: int, params: dict) -> tuple[list, int]:
    """`list_items` 接口的核心编排（#1642 B 块，从视图层下沉）。

    入参 ``params`` 为视图已解析的查询参数 dict（与下沉前逐字段一致）；本函数按
    ``status`` 分支取数、用户排序、分页并补展示字段，**分支语义与下沉前逐字一致**：

    - ``HOLDING``：全部真实持仓虚拟行（不走 ``watchlist.status`` 快照），``defer_display=True``；
    - 无 status 且无查找型参数：自选 ∪ 持仓补集（``build_all_items``），``defer_display=True``；
    - 其余：``get_filtered_items_query`` 筛选 → 按置顶/更新时间排序 → enrich。

    ``build_all_items`` / ``get_filtered_items_query`` 抛 ``ValueError`` 时透传，由视图转 400。
    返回 ``(page_data, total)``：已分页并补完展示字段的行列表 + 总数。
    """
    lite = params['fields'] == 'lite'
    if params['status'] == 'HOLDING':
        # base ctx：只预取基础字段（行情/持仓聚合等，enrich 阶段消费）；
        # 展示字段由 fill_page_display_fields 的页级 ctx 补算（只覆盖本页 ≤20 行）
        holding_symbols_rows = (
            active_holdings(db.query(Position.symbol)).filter(Position.family_id == family_id).distinct().all()
        )
        holding_symbols = [s for (s,) in holding_symbols_rows]
        ctx = BatchContext(db, family_id, holding_symbols, need_display_fields=False)

        data = list_holding_items(
            db,
            family_id,
            venue=params['venue'],
            search=params['search'],
            asset_types=params['asset_types'],
            tag_ids_str=params['tag_ids_str'],
            defer_display=True,
            lite=lite,
            ctx=ctx,
        )
        return _finalize_page(data, params, db, family_id)
    if not params['status'] and not (params['symbol'] or params['market'] or params['tag_id'] or params['asset_types']):
        data = build_all_items(
            db,
            family_id,
            venue=params['venue'],
            search=params['search'],
            tag_ids_str=params['tag_ids_str'],
            favorite=params['favorite'],
            group_id=params['group_id'],
            defer_display=True,
            lite=lite,
        )
        return _finalize_page(data, params, db, family_id)
    query, _total = get_filtered_items_query(
        db,
        family_id,
        status=params['status'],
        venue=params['venue'],
        market=params['market'],
        group_id=params['group_id'],
        search=params['search'],
        favorite=params['favorite'],
        symbol=params['symbol'],
        tag_ids_str=params['tag_ids_str'],
        tag_id=params['tag_id'],
        asset_types=params['asset_types'],
    )
    items = query.order_by(WatchlistItem.is_pinned.desc(), WatchlistItem.updated_at.desc()).all()

    # 收集 symbols 创建 base ctx（仅基础字段；展示字段由页级 ctx 补算）
    all_symbols = [item.symbol for item in items]
    ctx = BatchContext(db, family_id, all_symbols, need_display_fields=False)

    data = [enrich_item(item, db, family_id, defer_display=True, ctx=ctx) for item in items]
    return _finalize_page(data, params, db, family_id)


def export_items_rows(db, family_id: int, params: dict) -> list:
    """`export_items` 接口的数据取数（#1642 B 块，从视图层下沉）。

    与 ``list_items`` 同口径（HOLDING / 全部 / 筛选）取**全量**行（导出不分页），返回已
    enrich 的行列表供视图组装 CSV。**分支语义与下沉前逐字一致**：HOLDING 与「全部」分支
    不带 ``defer_display``（导出走完整 enrich）；筛选分支透传 ``**params`` 给
    ``get_filtered_items_query``（与下沉前 ``**params`` 一致）。``ValueError`` 透传由视图转 400。
    """
    if params['status'] == 'HOLDING':
        return list_holding_items(
            db,
            family_id,
            venue=params['venue'],
            search=params['search'],
            asset_types=params['asset_types'],
            tag_ids_str=params['tag_ids_str'],
        )
    if not params['status'] and not (params['symbol'] or params['market'] or params['tag_id'] or params['asset_types']):
        return build_all_items(
            db,
            family_id,
            venue=params['venue'],
            search=params['search'],
            tag_ids_str=params['tag_ids_str'],
            favorite=params['favorite'],
            group_id=params['group_id'],
        )
    query, _total = get_filtered_items_query(
        db,
        family_id,
        status=params['status'],
        venue=params['venue'],
        market=params['market'],
        group_id=params['group_id'],
        search=params['search'],
        favorite=params['favorite'],
        symbol=params['symbol'],
        tag_ids_str=params['tag_ids_str'],
        tag_id=params['tag_id'],
        asset_types=params['asset_types'],
    )
    items = query.all()
    all_symbols = [item.symbol for item in items]
    ctx = BatchContext(db, family_id, all_symbols, need_display_fields=True)
    return [enrich_item(item, db, family_id, defer_display=False, ctx=ctx) for item in items]
