# -*- coding: utf-8 -*-
"""持仓侧的展示数据：统计查询 + 持仓虚拟行构造。

自选行（`rows.py`）的数据源是 watchlist 表，持仓分组的数据源是 positions 表：
一个 symbol 可能多账户多行，先按 symbol 聚合、再与自选记录合并（`_enrich_holding_with_watchlist`）。
这里的「当前持仓」查询**一律**经 `common.position_scope.active_holdings()`——E账户
`shadow` 镜像行与已清仓 `cleared` 行都不得进统计（`scripts/guard_watchlist_active_scope.py`
静态拦截漏改）。

逐行版（`_compute_*`，无 BatchContext）与批量版（`ctx.get_*`）必须同口径：前者供
单条 enrich / 兜底路径，后者供列表一次预取，二者只差取数方式。
"""

from typing import Optional

from sqlalchemy import func

from app.core.constants import TYPE_LABELS
from app.core.money import Money
from app.domains.funds.models import AdvisorHolding, AdvisorPortfolio
from app.domains.positions.models import Position
from app.domains.price_history.models import PriceHistory
from app.domains.watchlist.models import WatchlistItem
from app.services.asset.asset_identity import canonical_identity, identity_string
from app.services.common.position_scope import active_holdings
from app.services.watchlist.watchlist_service import compute_latest_quote, lookup_manager, resolve_display_name
from app.services.watchlist_display.batch import BatchContext
from app.services.watchlist_display.fields import _write_advisor_fields, apply_deferred_display_fields


def _compute_holding_stats(symbol, db, family_id: int) -> dict | None:
    """按 symbol 汇总真实持仓（positions，当前 family）：数量/加权成本/浮动盈亏。

    positions.quantity 以最小单位存储（0.0001 份），avg_price/current_price 以 0.0001元 存储，
    换算统一走 Money（min_unit_to_shares / price_units_to_yuan）。
    """
    row = (
        active_holdings(
            db.query(
                func.sum(Position.quantity).label('qty_units'),
                func.sum(Position.quantity * Position.avg_price).label('cost_raw'),
                func.sum(Position.quantity * Position.current_price).label('value_raw'),
            )
        )
        .filter(
            Position.symbol == symbol,
            Position.family_id == family_id,
        )
        .first()
    )
    if not row or not row.qty_units:
        return None
    quantity = Money.min_unit_to_shares(row.qty_units)  # 最小单位 → 份
    # quantity(×10000) × avg_price(×10000) = ×1e8，multiply_price_quantity ÷1e6 得 分，cents_to_yuan ÷100 得 元
    cost_yuan = Money.cents_to_yuan(Money.multiply_price_quantity(row.cost_raw, 1))
    value_yuan = Money.cents_to_yuan(Money.multiply_price_quantity(row.value_raw, 1))
    cost_price = cost_yuan / quantity if quantity else 0.0  # 加权成本均价（元/份）
    pnl = value_yuan - cost_yuan
    pnl_percent = (pnl / cost_yuan * 100) if cost_yuan else 0.0
    return {'quantity': quantity, 'cost_price': cost_price, 'pnl': pnl, 'pnl_percent': pnl_percent}


def _compute_price_at_added(item: WatchlistItem, db) -> float | None:
    """添加自选日行情：price_history 中 ≤ created_at 的最近一个交易日收盘价（元）。

    数据依赖 price_history 回填覆盖率；早于历史数据起始点或基金未覆盖时返回 None，
    前端对应「添加后涨幅/收益」列降级显示 --（见设计文档「局限」）。
    """
    created = item.created_at.date() if item.created_at else None
    if not created:
        return None
    row = (
        db.query(PriceHistory.close)
        .filter(PriceHistory.symbol == item.symbol, PriceHistory.trade_date <= created)
        .order_by(PriceHistory.trade_date.desc())
        .first()
    )
    return round(row[0], 4) if row and row[0] is not None else None


def _compute_position_market_value(symbol, db, family_id: int):
    """计算持仓市值（元）。

    positions.quantity 存最小单位（0.0001 份）、current_price 存 0.0001元，
    裸乘结果是最小单位·0.0001元，须经 Money.multiply_price_quantity 换算回元（÷1e6 转分、/100 转元）。
    """
    value = (
        active_holdings(db.query(func.sum(Position.quantity * Position.current_price)))
        .filter(
            Position.symbol == symbol,
            Position.family_id == family_id,
        )
        .scalar()
    )
    if not value:
        return 0.0
    return Money.cents_to_yuan(Money.multiply_price_quantity(value, 1))


def _compute_avg_current_price(symbol, db, family_id: int):
    """计算持仓平均市价（元），用于自选行展示。

    current_price 以 0.0001元 存储，对外换算回元（禁止裸除 float）。
    """
    avg_price_units = (
        active_holdings(db.query(func.avg(Position.current_price)))
        .filter(
            Position.symbol == symbol,
            Position.family_id == family_id,
        )
        .scalar()
    )
    return Money.price_units_to_yuan(avg_price_units) if avg_price_units else 0.0


def _row_venue(venue_map: dict, symbol: str, asset_type) -> str:
    """行所属场所：优先自选记录里的 venue，缺失时按资产类型推断。"""
    return venue_map.get(symbol) or ('OTC' if asset_type == 'fund' else 'EXCHANGE')


def _matches_holding_filters(symbol, asset_type, pos_name, row_venue: str, venue, search, db) -> bool:
    """venue / search 过滤（两遍扫描同用，保证「先收集 symbol」与「后建行」口径一致）。"""
    if venue and row_venue != venue:
        return False
    if not search:
        return True
    s = search.lower()
    display = (pos_name or '') or resolve_display_name(symbol, db, asset_type)
    return s in symbol.lower() or s in (display or '').lower()


def _iter_holding_rows(rows, venue_map: dict, venue, search, db):
    """按 symbol 去重 + 过滤，逐个产出 (symbol, asset_type, market, row_venue)。

    一个 symbol 可能多账户多行：先 distinct 再按 symbol 取首行（market 取首行的）。
    """
    seen = set()
    for symbol, asset_type, market, pos_name in rows:
        if symbol in seen:
            continue  # 同一 symbol 多账户行已聚合，跳过重复
        seen.add(symbol)
        row_venue = _row_venue(venue_map, symbol, asset_type)
        if not _matches_holding_filters(symbol, asset_type, pos_name, row_venue, venue, search, db):
            continue
        yield symbol, asset_type, market, row_venue


def _parse_tag_ids(tag_ids_str: Optional[str]) -> set[int]:
    """逗号分隔标签 id → 集合；与 get_filtered_items_query 同口径（任一命中即通过）。"""
    if not tag_ids_str:
        return set()
    try:
        return {int(tid.strip()) for tid in tag_ids_str.split(',') if tid.strip()}
    except ValueError:
        raise ValueError('tag_ids 参数格式错误')


def list_holding_items(
    db,
    family_id,
    venue=None,
    search=None,
    asset_types=None,
    tag_ids_str=None,
    defer_display=False,
    lite=False,
    ctx: Optional[BatchContext] = None,
):
    """持仓分组列表：返回 positions 表全部 active 持仓的虚拟行（按 symbol 聚合）。

    与 watchlist.status 快照解耦：一个 symbol 可能多账户多行，distinct 后按 symbol 聚合；
    每行 id=None 表示「无自选记录」，前端据此禁用置顶/关注/标签/移除等行操作。
    tag_ids_str 过滤挂在自选记录上的标签；持仓虚拟行经 _enrich_holding_with_watchlist
    回填 tag_ids 后按同一集合过滤，口径与「全部」分组的标签筛选一致。
    """
    tag_id_set = _parse_tag_ids(tag_ids_str)
    rows = (
        active_holdings(db.query(Position.symbol, Position.asset_type, Position.market, Position.name))
        .filter(Position.family_id == family_id)
        .distinct()
        .all()
    )
    # family 维度 symbol→venue 映射：优先取自选记录里的 venue，缺失时按资产类型推断
    venue_map = dict(
        db.query(WatchlistItem.symbol, WatchlistItem.venue).filter(WatchlistItem.family_id == family_id).all()
    )
    # 先算「去重 + 过滤」后的目标行；symbol 清单用于建 ctx，行本身用于建虚拟行
    selected = list(_iter_holding_rows(rows, venue_map, venue, search, db))
    all_symbols = [symbol for symbol, _asset_type, _market, _venue in selected]

    # 创建或复用 BatchContext。need_display_fields 同 build_all_items 的口径：
    # 仅「完整 enrich 且不延后」（导出路径）才预取展示字段；列表路径的展示字段
    # 由 fill_page_display_fields 的页级 ctx 补算。
    if ctx is None:
        ctx = BatchContext(db, family_id, all_symbols, need_display_fields=not lite and not defer_display)

    data = [
        _enrich_holding_with_watchlist(
            _build_holding_row(
                symbol,
                db,
                family_id,
                market=market,
                asset_type=asset_type,
                venue=row_venue,
                defer_display=defer_display,
                ctx=ctx,
            ),
            db,
            family_id,
            ctx=ctx,
        )
        for symbol, asset_type, market, row_venue in selected
    ]
    if tag_id_set:
        # 标签存在自选记录上，而非 positions；此处按回填后**展示的** tag_ids 过滤，
        # 与用户在列表里看到的标签一致，也避免与 ctx 的 symbol 匹配口径产生分歧。
        data = [r for r in data if tag_id_set.intersection(r.get('tag_ids') or [])]
    if asset_types:
        type_set = {t.strip().lower() for t in asset_types.split(',') if t.strip()}
        if type_set:
            data = [r for r in data if (r.get('asset_type') or '').lower() in type_set]
    data.sort(key=lambda r: r['position_market_value'] or 0, reverse=True)
    return data


def _resolve_holding_pos(symbol, db, family_id: int, ctx: Optional[BatchContext]):
    """代表持仓行：批量路径取 ctx 已查齐的 meta 列，兜底路径逐 symbol 取首行。"""
    if ctx:
        return ctx.get_position_meta(symbol)
    return (
        active_holdings(db.query(Position))
        .filter(
            Position.symbol == symbol,
            Position.family_id == family_id,
        )
        .first()
    )


def _resolve_holding_display_name(symbol, pos, asset_type, db, ctx: Optional[BatchContext]) -> str:
    """展示名：持仓行快照优先，缺失再走反查链（链序见 BatchContext.resolve_display_name）。"""
    snapshot = pos.name if pos and pos.name else None
    if ctx:
        # 传 asset_type：#1497 裸码跨表不唯一，指数须优先 index_catalog
        return snapshot or ctx.resolve_display_name(symbol, asset_type)
    return snapshot or resolve_display_name(symbol, db, asset_type)


def _holding_price_snapshot(symbol, db, family_id: int, ctx: Optional[BatchContext]) -> tuple:
    """返回 (current_price, stats, position_market_value, quote)，口径与 enrich_item 同源。"""
    if ctx:
        return (
            ctx.get_avg_current_price(symbol),
            ctx.get_position_stats(symbol),
            ctx.get_position_market_value(symbol),
            ctx.get_latest_quote(symbol),
        )
    return (
        _compute_avg_current_price(symbol, db, family_id),
        _compute_holding_stats(symbol, db, family_id),
        _compute_position_market_value(symbol, db, family_id),
        # 无 ctx 的兜底路径：与 enrich_item 的 else 分支同源（逐 symbol 静态行情）
        compute_latest_quote(db, symbol),
    )


def _advisor_ratios_for(symbol, advisor, db, ctx: Optional[BatchContext]) -> Optional[list]:
    """投顾持仓占比列表：ctx 命中直接取，兜底路径按 portfolio_id 查一次。"""
    if advisor is None:
        return None
    if ctx:
        return ctx.get_advisor_ratios(symbol)
    return [
        float(r[0])
        for r in db.query(AdvisorHolding.after_ratio).filter_by(portfolio_id=advisor.id).all()
        if r[0] is not None
    ]


def _holding_row_base(
    *,
    symbol,
    market,
    asset_type,
    venue,
    display_name,
    current_price,
    stats,
    position_market_value,
    quote,
) -> dict:
    """持仓虚拟行的基础字段（不含投顾块与 manager_company，由调用方补齐）。"""
    change_pct = quote['change_pct'] if quote else None
    # 当日盈亏分母（#2640）：与 enrich_item 同源，缺 quote 时为 None（前端渲染 `—`）
    prev_close = quote.get('prev_close') if quote else None
    return {
        'id': None,
        'symbol': symbol,
        'market': market,
        'asset_type': (asset_type or '').lower() or None,
        'type_label': TYPE_LABELS.get((asset_type or '').lower()) or (asset_type or '').lower() or '',
        'venue': venue,
        'status': 'HOLDING',
        'favorite': False,
        'favorite_at': None,
        'is_pinned': False,
        'pinned_at': None,
        'add_reason': None,
        'notes': None,
        'cost_price': None,
        'quantity': None,
        'created_at': None,
        'updated_at': None,
        'display_name': display_name,
        'group_ids': [],
        'group_names': [],
        'tag_ids': [],
        'current_price': round(current_price, 2) if current_price else None,
        # 当日/最新行情涨跌幅：与 enrich_item 同源（ctx.get_latest_quote /
        # compute_latest_quote 的最新两价点变化），见 #2211；此前写死 None 导致
        # 持仓分组整列渲染 --。价格点不足时仍为 None → 前端 --。
        'change_pct': change_pct,
        'prev_close': prev_close,
        'position_market_value': round(position_market_value, 2),
        'holding_quantity': stats['quantity'] if stats else None,
        'holding_cost_price': round(stats['cost_price'], 4) if stats else None,
        'holding_pnl': round(stats['pnl'], 2) if stats else None,
        'holding_pnl_percent': round(stats['pnl_percent'], 2) if stats else None,
        # 与 origin/dev 口径一致：price_at_added 是「自选条目」概念（添加日收盘价），
        # 持仓虚拟行恒 None——即使该 symbol 有自选记录也不回填（_enrich_holding_with_watchlist
        # 同样不覆盖此字段）
        'price_at_added': None,
    }


def _build_holding_row(
    symbol,
    db,
    family_id,
    market=None,
    asset_type=None,
    venue=None,
    defer_display: bool = False,
    ctx: Optional[BatchContext] = None,
):
    """构造持仓虚拟行 dict，字段对齐 WatchlistItemOut/enrich_item 输出（前端直接复用）。

    id=None 是虚拟行约定：该 symbol 可能不在自选表，行操作（置顶/关注/标签/移除）一律禁用。
    """
    pos = _resolve_holding_pos(symbol, db, family_id, ctx)
    market = market or (pos.market if pos else None)
    asset_type = asset_type or (pos.asset_type if pos else None)
    venue = venue or ('OTC' if asset_type == 'fund' else 'EXCHANGE')
    display_name = _resolve_holding_display_name(symbol, pos, asset_type, db, ctx)
    # 投顾组合元信息：与 enrich_item 同步，避免虚拟行（持仓聚合无 id 的行）漏字段
    advisor = ctx.get_advisor(symbol) if ctx else db.query(AdvisorPortfolio).filter_by(code=symbol).first()
    mgr = ctx.get_manager(symbol) if ctx else lookup_manager(symbol, db)

    current_price, stats, position_market_value, quote = _holding_price_snapshot(symbol, db, family_id, ctx)
    row = _holding_row_base(
        symbol=symbol,
        market=market,
        asset_type=asset_type,
        venue=venue,
        display_name=display_name,
        current_price=current_price,
        stats=stats,
        position_market_value=position_market_value,
        quote=quote,
    )
    # 投顾字段：与 _apply_advisor_fields 同一字段表（`_write_advisor_fields`）；
    # 虚拟行历史上对「非投顾标的」给 holding_count=0（而非 None），差异由
    # missing_holding_count 保留，前端渲染不受影响。
    _write_advisor_fields(row, advisor, _advisor_ratios_for(symbol, advisor, db, ctx), missing_holding_count=0)
    # 基金经理所属公司（与 enrich_item 同源；非经理为 None）。
    # 复用上方已取的 mgr，避免同一行重复查库（141 行即 141 次多余查询）。
    row['manager_company'] = mgr.company.name if mgr and mgr.company else None
    # 展示专用字段（可转债条款 / 指数估值 / 基金最大回撤 / 跨渠道关联）：支持延后补算
    if not defer_display:
        apply_deferred_display_fields(row, symbol, asset_type, db, ctx)
    return row


def _enrich_holding_with_watchlist(row: dict, db, family_id: int, ctx: Optional[BatchContext] = None) -> dict:
    """持仓虚拟行回填**可编辑字段**：资产元数据（#3855）优先，其次真实自选记录。

    两套数据的归属不同，故分开取：
    - 资产元数据（`asset_metadata`）：按业务键归属，**不要求有自选行**——#3855 停用
      「持仓即自选」后，持仓的笔记 / 标签 / 分组 / 特别关注由它承载；
    - 自选行（`watchlist`）：按 item_id 归属，切换期仍在（双读的兜底与回滚基础）。

    另外下发 `metadata_key`（业务键字符串）：前端据此在**没有自选行**时也能编辑，
    不再受 `row.id != null` 闸门限制。
    """
    symbol = row['symbol']
    row = dict(row)
    # 业务键四段按**唯一口径**归一（`services/asset/asset_identity`）：持仓行落库的 market 可能是空串，
    # 而元数据表里存的是归一后的值——直接用行上的原值拼 key 会让前端 PUT 到另一个键上（重复行）。
    identity = canonical_identity(symbol, row.get('market'), row.get('venue'), row.get('asset_type'))
    row['metadata_key'] = identity_string(identity)
    row['metadata_identity'] = {
        'symbol': identity[0],
        'market': identity[1],
        'venue': identity[2],
        'asset_type': identity[3],
    }

    metadata = ctx.get_metadata(symbol) if ctx else None
    if metadata is not None:
        row['favorite'] = metadata.favorite
        row['favorite_at'] = metadata.favorite_at
        row['is_pinned'] = metadata.is_pinned
        row['pinned_at'] = metadata.pinned_at
        row['add_reason'] = metadata.add_reason
        row['notes'] = metadata.notes
        row['next_review_date'] = metadata.next_review_date
        row['group_ids'] = ctx.get_metadata_group_ids(symbol)
        row['group_names'] = ctx.get_metadata_group_names(symbol)
        row['tag_ids'] = ctx.get_metadata_tag_ids(symbol)

    item = None
    if ctx:
        item = ctx.get_watchlist_item(symbol)
    else:
        market = row.get('market')
        venue = row.get('venue')
        item = db.query(WatchlistItem).filter_by(symbol=symbol, market=market, venue=venue, family_id=family_id).first()
        if item is None:
            item = db.query(WatchlistItem).filter_by(symbol=symbol, family_id=family_id).first()
    if item is None:
        # 没有自选行也不再直接返回：元数据（若有）已在上方回填
        return row
    row['id'] = item.id
    if metadata is None:
        # 元数据缺位时才回落到自选行字段（迁移前 / 未复制到的行）
        if ctx:
            row['group_ids'] = ctx.get_group_ids(item.id)
            row['group_names'] = ctx.get_group_names(item.id)
            row['tag_ids'] = ctx.get_tag_ids(item.id)
        else:
            row['group_ids'] = [g.group_id for g in item.group_links]
            row['group_names'] = [g.watchlist_group.name for g in item.group_links]
            row['tag_ids'] = [t.tag_id for t in item.tag_links]
        row['notes'] = item.notes
        row['is_pinned'] = item.is_pinned
        row['pinned_at'] = item.pinned_at
        row['favorite'] = item.favorite
        row['favorite_at'] = item.favorite_at
        row['add_reason'] = item.add_reason
    row['cost_price'] = item.cost_price
    row['quantity'] = item.quantity
    row['status'] = 'HOLDING'  # 持仓分组恒为 HOLDING
    return row
