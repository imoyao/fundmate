# -*- coding: utf-8 -*-
"""自选 / 持仓展示的批量预取上下文（`BatchContext`）。

拆包前本模块是 `watchlist_display.py` 的 section 0-7（1779 行里的 560 行）。展示
字段的「一次 IN 查齐」策略、以及每段预取为什么必须走 `active_holdings()`，全部
集中在 `BatchContext` 里，故单独成文件；行组装与字段填充见 `holdings.py` /
`rows.py` / `fields.py`。
"""

from collections import namedtuple
from datetime import date, timedelta
from typing import Optional

from sqlalchemy import func, text

from app.core.constants import MANAGER_SYMBOL_PREFIX
from app.core.money import Money
from app.core.symbol_utils import bare_code
from app.domains.asset_metadata.models import AssetMetadata, AssetMetadataGroup, AssetMetadataTag
from app.domains.funds.models import AdvisorHolding, AdvisorPortfolio, ChannelLink, DailyWorth, Manager
from app.domains.indices.models import IndexValuation
from app.domains.positions.models import Position
from app.domains.price_history.models import PriceHistory
from app.domains.securities.models import ConvertibleBondAdjustLog, ConvertibleBondTerm
from app.domains.watchlist.models import WatchlistGroup, WatchlistItem, WatchlistItemGroup, WatchlistItemTag
from app.services.common.display_names import (
    NameMaps,
    prefetch_symbol_name_maps,
    resolve_by_chain,
)
from app.services.common.manager_symbol import is_manager_symbol, manager_symbol
from app.services.common.position_scope import active_holdings
from app.services.fund.fund_metrics import compute_max_drawdown, load_nav_points
from app.services.fund.fund_type_names import lookup_fund_type_names
from app.services.index.index_quote import fetch_index_quotes
from app.services.manager.manager_display_enrich import batch_representative_funds
from app.services.relations.channel_link_types import fetch_rows_for_symbols, select_rows
from app.services.watchlist.watchlist_service import (
    _build_quote,
)
from app.services.watchlist_display.category_fields import (
    compute_fund_return_fields,
    prefetch_category_fields,
)

# ── 基金最大回撤（#1285 消费侧「基金」品类 / 设计 §3.10）──
# 常量放在预取段：窗口与最小样本数同时决定「预取哪些净值行」和「命中后怎么算」，
# 两处必须同源（`fields._apply_fund_drawdown_fields` 从这里导入）。
DRAWDOWN_FIXED_WINDOW_DAYS = 365 * 3  # 固定窗口档：近 3 年
DRAWDOWN_FIXED_WINDOW_LABEL = '近3年'
# 样本不足（次新基金/净值稀疏）时不下发数字，只标 basis=insufficient，前端显示 `—`
DRAWDOWN_MIN_SAMPLES = 60


def _fetch_latest_navs(db, fund_codes: list) -> list:
    """批量取每支基金最近 ≤2 条有效净值行，返回 (fund_code, date, unit_nav) 元组列表。

    与逐支 `compute_latest_quote` 的 daily_worth 分支同口径（按 date 降序取 2 条、
    过滤 unit_nav 非空），但把 N 次往返压成 1 条 UNION ALL：
    每个分支走 `idx_daily_worth_code_date_unique` 的降序点查，只碰 2 行；
    窗口函数版会物化 106 支 × ~7000 行净值史（daily_worth 共 754 万行），实测 708ms。
    """
    if not fund_codes:
        return []
    ctes = []
    params: dict = {}
    for i, code in enumerate(fund_codes):
        params[f'c{i}'] = code
        # 每支基金一次索引倒序点查（idx_daily_worth_code_date_unique），只碰 2 行
        ctes.append(
            f't{i} AS (SELECT fund_code, date, unit_nav FROM daily_worth '
            f'WHERE fund_code = :c{i} AND unit_nav IS NOT NULL ORDER BY date DESC LIMIT 2)'
        )
    unions = ' UNION ALL '.join(f'SELECT * FROM t{i}' for i in range(len(fund_codes)))
    sql = text('WITH ' + ', '.join(ctes) + ' ' + unions)
    # raw SQL 不走列类型转换，date 列出来是 'YYYY-MM-DD' 字符串；消费方
    # _build_quote 要求 date 对象（返回的 trade_date 会 .isoformat()），这里统一转。
    # namedtuple 保持与 ORM 行一致的属性访问（消费方用 r.fund_code / r.date）。
    NavRow = namedtuple('NavRow', ['fund_code', 'date', 'unit_nav'])
    out = []
    for fund_code, d, unit_nav in db.execute(sql, params):
        if isinstance(d, str):
            d = date.fromisoformat(d)
        out.append(NavRow(fund_code, d, unit_nav))
    return out


class BatchContext:
    """批量预取上下文：一次性把 enrich 所需的所有 per-symbol 数据按 IN 查齐。

    设计目标：把「158 行 × 8+ 查询」压缩为「~8 条 IN 查询」，与行数无关。
    用法：
        ctx = BatchContext(db, family_id, symbols, need_display_fields=not lite)
        # 后续 enrich_item / _build_holding_row / _enrich_holding_with_watchlist 传 ctx
    """

    def __init__(
        self,
        db,
        family_id: int,
        symbols: list[str],
        need_display_fields: bool = False,
        need_base_fields: bool = True,
    ):
        self.db = db
        self.family_id = family_id
        self.symbols = [s for s in symbols if s]
        self.need_display_fields = need_display_fields
        # need_base_fields=False：只预取展示字段（页级展示 ctx 用，见
        # fill_page_display_fields）——展示段与基础段无数据依赖，可单独跑
        self.need_base_fields = need_base_fields

        # 以下字典均以 symbol 为 key
        self._position_stats: dict[str, dict] = {}
        self._position_market_value: dict[str, float] = {}
        self._avg_current_price: dict[str, float] = {}
        self._position_meta: dict[str, object] = {}
        self._latest_quote: dict[str, dict] = {}
        self._price_at_added: dict[str, Optional[float]] = {}
        self._advisor: dict[str, AdvisorPortfolio] = {}
        self._advisor_ratios: dict[str, list[float]] = {}
        self._manager: dict[str, object] = {}
        # 基金小类名（funds → fund_types，裸码键）；未收录的不出键（#1864）
        self._fund_types: dict[str, str] = {}
        # 经理代表作基金名（symbol → [基金名]）；一次 IN 查询取齐（#1864）
        self._manager_reps: dict[str, list[str]] = {}
        self._watchlist_item: dict[str, WatchlistItem] = {}
        # 展示名反查链的名称映射（Security / 可转债 / Fund / IndexCatalog），替代逐行查库
        self._security_names: dict[str, str] = {}
        self._bond_names: dict[str, str] = {}
        self._fund_names: dict[str, str] = {}
        self._index_names: dict[str, str] = {}
        # 反查链的共享载体（与 `services.display_names.resolve_by_chain` 单一口径）
        self._name_maps = NameMaps()
        # 分组 / 标签链接（以 item.id 为 key），替代逐 item 的 relationship 懒加载
        self._group_links: dict[int, list[int]] = {}
        self._tag_links: dict[int, list[int]] = {}
        self._group_names: dict[int, str] = {}
        # 资产元数据（#3855）：以 symbol 为 key（业务键归属，与自选行无关）
        self._metadata: dict[str, AssetMetadata] = {}
        self._metadata_group_links: dict[str, list[int]] = {}
        self._metadata_tag_links: dict[str, list[int]] = {}
        # display fields（仅 need_display_fields=True 时填充）
        self._bond_terms: dict[str, ConvertibleBondTerm] = {}
        # 下修历史聚合（#2585 PR2）：symbol → {'count': 条数, 'last': 最近一条记录}
        self._bond_adjust: dict[str, dict] = {}
        self._index_valuations: dict[str, IndexValuation] = {}
        self._fund_drawdowns: dict[str, dict] = {}
        self._channel_links: list[ChannelLink] = []
        # 品类视图统一表（#4022）：经理/基金核心指标 + 基金区间收益（裸码键）
        self._category_fields: dict = {}
        self._fund_returns: dict[str, dict] = {}

        self._prefetch_all()

    def _prefetch_all(self):
        if not self.symbols:
            return
        if not self.need_base_fields:
            # 页级展示 ctx：只跑展示段（与基础段无数据依赖），提前返回
            if self.need_display_fields:
                self._prefetch_display_fields()
            return
        self._prefetch_positions()

        self._prefetch_avg_price()

        self._prefetch_position_meta()

        self._prefetch_quotes()

        items = self._prefetch_watchlist_items()

        self._prefetch_group_tag_links(items)

        self._prefetch_asset_metadata()

        self._prefetch_advisors()

        self._prefetch_managers()

        self._prefetch_names()

        # 8. 展示专用字段（仅 need_display_fields 时；实现抽成独立方法，
        #    供页级展示 ctx 在 need_base_fields=False 时单独执行）
        if self.need_display_fields:
            self._prefetch_display_fields()

    def _prefetch_positions(self):
        # 1. positions 聚合统计（qty_units, cost_raw, value_raw）
        # 「当前持仓」口径统一走 `position_scope.active_holdings()`：E账户 `shadow`
        # 镜像行只是对账用快照，`cleared` 是已清仓保留行，二者都不能进
        # holding_quantity / position_market_value / holding_cost_price。曾漏掉这一条，
        # 导致 023887 在自选页显示 84,282.0222 份 / ¥59,720.99（active + 两条 shadow），
        # 而详情页只有 42,850.4322 份 / ¥28,949.76。
        # 本模块所有「当前持仓」查询一律经 active_holdings() 包装，由
        # scripts/guard_watchlist_active_scope.py 静态拦截「改了一半」。
        pos_rows = (
            active_holdings(
                self.db.query(
                    Position.symbol,
                    func.sum(Position.quantity).label('qty_units'),
                    func.sum(Position.quantity * Position.avg_price).label('cost_raw'),
                    func.sum(Position.quantity * Position.current_price).label('value_raw'),
                )
            )
            .filter(
                Position.symbol.in_(self.symbols),
                Position.family_id == self.family_id,
            )
            .group_by(Position.symbol)
            .all()
        )
        for r in pos_rows:
            qty_units = r.qty_units
            if not qty_units:
                continue
            qty = Money.min_unit_to_shares(qty_units)
            cost_yuan = Money.cents_to_yuan(Money.multiply_price_quantity(r.cost_raw, 1))
            value_yuan = Money.cents_to_yuan(Money.multiply_price_quantity(r.value_raw, 1))
            cost_price = cost_yuan / qty if qty else 0.0
            pnl = value_yuan - cost_yuan
            pnl_pct = (pnl / cost_yuan * 100) if cost_yuan else 0.0
            self._position_stats[r.symbol] = {
                'quantity': qty,
                'cost_price': cost_price,
                'pnl': pnl,
                'pnl_percent': pnl_pct,
            }
            self._position_market_value[r.symbol] = round(value_yuan, 2)

    def _prefetch_avg_price(self):
        # 2. 平均市价（同样只取 active：shadow 行的 current_price 是导入时的旧净值，
        #    混进均价会把兜底路径的展示价一起带偏）
        avg_rows = (
            active_holdings(self.db.query(Position.symbol, func.avg(Position.current_price)))
            .filter(
                Position.symbol.in_(self.symbols),
                Position.family_id == self.family_id,
            )
            .group_by(Position.symbol)
            .all()
        )
        for sym, avg_units in avg_rows:
            if avg_units:
                self._avg_current_price[sym] = Money.price_units_to_yuan(avg_units)

    def _prefetch_position_meta(self):
        # 3. 代表持仓行（market / asset_type / name）：替代 _build_holding_row 里
        #    逐 symbol 的 `Position...first()`。order_by(id) 取首行，与 .first() 的
        #    「任意一行」语义一致（SQLite 默认按 rowid 返回，id 升序即首行）。
        meta_rows = (
            active_holdings(self.db.query(Position.symbol, Position.market, Position.asset_type, Position.name))
            .filter(
                Position.symbol.in_(self.symbols),
                Position.family_id == self.family_id,
            )
            .order_by(Position.id)
            .all()
        )
        for r in meta_rows:
            self._position_meta.setdefault(r.symbol, r)

    def _prefetch_quotes(self):
        # 4. 最新行情：窗口函数一次取每 symbol 最近 2 根，替代逐 symbol 的
        #    compute_latest_quote（每次 1~2 条查询 × 158 行 = 主要残留 N+1）。
        rn = (
            func.row_number()
            .over(partition_by=PriceHistory.symbol, order_by=PriceHistory.trade_date.desc())
            .label('rn')
        )
        ph_sub = (
            self.db.query(PriceHistory.symbol, PriceHistory.trade_date, PriceHistory.close, rn)
            .filter(PriceHistory.symbol.in_(self.symbols), PriceHistory.close.isnot(None))
            .subquery()
        )
        ph_rows = self.db.query(ph_sub.c.symbol, ph_sub.c.trade_date, ph_sub.c.close).filter(ph_sub.c.rn <= 2).all()
        by_sym: dict[str, list] = {}
        for r in ph_rows:
            by_sym.setdefault(r.symbol, []).append(r)
        for sym, rows in by_sym.items():
            rows.sort(key=lambda r: r.trade_date, reverse=True)
            q = _build_quote(rows[0].trade_date, rows[0].close, rows[1].close if len(rows) > 1 else None)
            if q:
                self._latest_quote[sym] = q
        # 4b. 场外基金兜底：6 位纯数字代码且 price_history 无有效行情时查 daily_worth
        #     （与 compute_latest_quote 的分支顺序一致：先场内、再净值）。
        #     每支基金用 (fund_code, date) 唯一索引做「降序 LIMIT 2」点查再 UNION ALL：
        #     daily_worth 有 754 万行（每支基金 ~7000 天净值史），窗口函数会把 106 支
        #     × 7000 行全部物化排序，实测单条 708ms（2026-10-11 profiling），点查版 ~3ms。
        nav_syms = [s for s in self.symbols if s and len(s) == 6 and s.isdigit() and s not in self._latest_quote]
        if nav_syms:
            dw_rows = _fetch_latest_navs(self.db, nav_syms)
            nav_by: dict[str, list] = {}
            for r in dw_rows:
                nav_by.setdefault(r.fund_code, []).append(r)
            for code, rows in nav_by.items():
                rows.sort(key=lambda r: r.date, reverse=True)
                q = _build_quote(rows[0].date, rows[0].unit_nav, rows[1].unit_nav if len(rows) > 1 else None)
                if q:
                    self._latest_quote[code] = q
        # 4c. 指数兜底（#3817 P3）：自选 symbol（SH000300 / CSI930950 / 881001）与
        #     index_daily 原生形态（000300.SH / 930950.CSI / 881001.WI）不同形，
        #     上面两段都查不到 → 万得指数行最新价恒 `—`。候选映射口径唯一在 index_quote。
        rest = [s for s in self.symbols if s not in self._latest_quote]
        if rest:
            self._latest_quote.update(fetch_index_quotes(self.db, rest))

    def _prefetch_watchlist_items(self):
        # 5. WatchlistItem（自选记录 + 添加日价格 cutoff）
        items = (
            self.db.query(WatchlistItem)
            .filter(WatchlistItem.symbol.in_(self.symbols), WatchlistItem.family_id == self.family_id)
            .all()
        )
        for item in items:
            self._watchlist_item[item.symbol] = item
        # 添加日价格：单条 CTE + 相关子查询（每 cutoff 一次索引 LIMIT 1），替代逐 item 查库。
        # 语义与 _compute_price_at_added 逐字一致：≤ created 的最近一行 close（可为 NULL → None）。
        cutoff_pairs = []
        for item in items:
            created = item.created_at.date() if item.created_at else None
            if created:
                cutoff_pairs.append((item.symbol, created.isoformat()))
        if cutoff_pairs:
            params = {}
            values_sql = []
            for i, (sym, created_iso) in enumerate(cutoff_pairs):
                params[f's{i}'] = sym
                params[f'd{i}'] = created_iso
                values_sql.append(f'(:s{i}, :d{i})')
            sql = text(
                'WITH c(symbol, created) AS (VALUES ' + ','.join(values_sql) + ') '
                'SELECT c.symbol AS sym, ('
                'SELECT p.close FROM price_history p '
                'WHERE p.symbol = c.symbol AND p.trade_date <= c.created '
                'ORDER BY p.trade_date DESC LIMIT 1) AS close FROM c'
            )
            for r in self.db.execute(sql, params):
                if r.close is not None:
                    self._price_at_added[r.sym] = round(float(r.close), 4)
        return items

    def _prefetch_group_tag_links(self, items: list):
        # 5b. 分组 / 标签链接 + 分组名：替代逐 item 的 group_links / tag_links
        #     relationship 懒加载（每 item 2 条查询 × 158 行）。
        item_ids = [it.id for it in items]
        if item_ids:
            for item_id, group_id in (
                self.db.query(WatchlistItemGroup.item_id, WatchlistItemGroup.group_id)
                .filter(WatchlistItemGroup.item_id.in_(item_ids))
                .all()
            ):
                self._group_links.setdefault(item_id, []).append(group_id)
            for item_id, tag_id in (
                self.db.query(WatchlistItemTag.item_id, WatchlistItemTag.tag_id)
                .filter(WatchlistItemTag.item_id.in_(item_ids))
                .all()
            ):
                self._tag_links.setdefault(item_id, []).append(tag_id)
            group_ids = [g for links in self._group_links.values() for g in links]
            if group_ids:
                for gid, gname in (
                    self.db.query(WatchlistGroup.id, WatchlistGroup.name).filter(WatchlistGroup.id.in_(group_ids)).all()
                ):
                    self._group_names[gid] = gname

    def _prefetch_advisors(self):
        # 5. AdvisorPortfolio + AdvisorHolding（持仓占比一次 IN 取齐，按组合分组，不逐只查）
        advisors = self.db.query(AdvisorPortfolio).filter(AdvisorPortfolio.code.in_(self.symbols)).all()
        if not advisors:
            return
        for adv in advisors:
            self._advisor[adv.code] = adv
        ratios_by_portfolio: dict[int, list[float]] = {}
        for portfolio_id, ratio in (
            self.db.query(AdvisorHolding.portfolio_id, AdvisorHolding.after_ratio)
            .filter(AdvisorHolding.portfolio_id.in_([adv.id for adv in advisors]))
            .all()
        ):
            if ratio is not None:
                ratios_by_portfolio.setdefault(portfolio_id, []).append(float(ratio))
        for adv in advisors:
            ratios = ratios_by_portfolio.get(adv.id)
            if ratios:
                self._advisor_ratios[adv.code] = ratios

    def _prefetch_managers(self):
        # 6. Manager（watchlist symbol 为 MGR_<mgr_code>，需去前缀）。
        # #4060：新写入统一小写、历史行仍可能是大写，故字典键与读取都按
        # `manager_symbol` 归一，大小写混存命中同一位经理。
        manager_codes = []
        for sym in self.symbols:
            if is_manager_symbol(sym):
                manager_codes.append(manager_symbol(sym)[len(MANAGER_SYMBOL_PREFIX) :])
        if manager_codes:
            managers = self.db.query(Manager).filter(func.lower(Manager.mgr_code).in_(manager_codes)).all()
            for m in managers:
                self._manager[manager_symbol(m.mgr_code)] = m
            self._manager_reps = batch_representative_funds(self.db, self._manager)

    def _prefetch_names(self):
        # 7. 展示名反查链的名称映射（Security / 可转债 / Fund / IndexCatalog）：
        #    一次性按 IN 查齐，由 ctx.resolve_display_name 按**同一优先级链**纯内存组装。
        #    链与预取口径已抽到 `services/common/display_names`（提醒中心等批量名字解析共用一份）。
        name_maps = prefetch_symbol_name_maps(self.db, self.symbols)
        self._security_names = name_maps.security
        self._bond_names = name_maps.bond
        self._fund_names = name_maps.fund
        self._index_names = name_maps.index
        self._name_maps.security = name_maps.security
        self._name_maps.bond = name_maps.bond
        self._name_maps.fund = name_maps.fund
        self._name_maps.index = name_maps.index
        # 经理 / 投顾在本段之前已预取（_prefetch_all 的顺序保证），一并钉进共享载体
        self._sync_name_maps()

    def _prefetch_fund_types(self):
        # 7'. 基金小类名（股票型 / 混合型 / 指数型…）：自选行只下发 type_label 大类「基金」，
        #     抽屉里要看小类。单条 IN 查询，未收录的不出键（前端回退大类标签）。
        self._fund_types = lookup_fund_type_names(self.db, self.symbols)

    def _prefetch_display_fields(self):
        """展示专用字段预取（section 8，独立成段）。

        与基础段（持仓聚合/行情等）无数据依赖，可单独执行：页级展示 ctx
        （fill_page_display_fields，need_base_fields=False）只跑本段，
        不为 20 行页面重复预取全部 158 行的基础字段。

        五段（8a 可转债条款 / 8a' 下修历史 / 8b 指数估值 / 8c 基金回撤 / 8d 跨渠道关联）
        各自独立成方法：一段失败或后续要加段时，不必在读 95 行的直线代码里定位。
        """
        bare_codes = [bare_code(s) for s in self.symbols if bare_code(s)]
        # 基金小类名 / 经理展示字段：与「展示专用字段」同属**不参与排序**的补算，
        # 页级展示 ctx（need_base_fields=False）也必须预取——否则它们恒为空（#1864）。
        self._prefetch_fund_types()
        if not self._manager:
            self._prefetch_managers()
        self._prefetch_bond_terms()
        self._prefetch_bond_adjustments()
        self._prefetch_index_valuations(bare_codes)
        self._prefetch_fund_drawdowns()
        self._prefetch_channel_links(bare_codes)
        self._category_fields = prefetch_category_fields(self.db, self.symbols)

    def _prefetch_bond_terms(self):
        # 8a. 可转债条款
        bond_rows = self.db.query(ConvertibleBondTerm).filter(ConvertibleBondTerm.symbol.in_(self.symbols)).all()
        for b in bond_rows:
            self._bond_terms[b.symbol] = b

    def _prefetch_bond_adjustments(self):
        # 8a'. 下修历史聚合（#2585 PR2）：一次 IN 查询取全部记录，内存按 symbol 聚合
        #      为「次数 + 最近一条」。按股东大会日降序扫，首个即最近一次（下修底价
        #      随每股净资产逐次变化，展示口径固定取最近一次）。
        adj_rows = (
            self.db.query(ConvertibleBondAdjustLog)
            .filter(ConvertibleBondAdjustLog.symbol.in_(self.symbols))
            .order_by(ConvertibleBondAdjustLog.shareholder_meeting_date.desc())
            .all()
        )
        for r in adj_rows:
            agg = self._bond_adjust.setdefault(r.symbol, {'count': 0, 'last': None})
            agg['count'] += 1
            if agg['last'] is None:
                agg['last'] = r

    def _prefetch_index_valuations(self, bare_codes: list):
        # 8b. 指数估值
        if not bare_codes:
            return
        idx_rows = (
            self.db.query(IndexValuation)
            .filter(IndexValuation.index_code.in_(bare_codes))
            .order_by(IndexValuation.trade_date.desc())
            .all()
        )
        seen = set()
        for row in idx_rows:
            if row.index_code not in seen:
                self._index_valuations[row.index_code] = row
                seen.add(row.index_code)

    def _prefetch_fund_drawdowns(self):
        # 8c. 基金回撤（近 3 年 daily_worth）。口径与 _apply_fund_drawdown_fields
        #     一致：按 asset_type=='fund' 识别基金——真实 symbol 是 6 位裸码
        #     （'001414'），与股票同形，**不能按 'OF.'/'fund_' 前缀猜**（早期版本
        #     按前缀过滤，在真实数据上恒为空 → 全部误报 insufficient）。
        #     从 watchlist + positions 两表反查 asset_type（两条 IN 点查）；
        #     行级 gate 仍以行自身 asset_type 为准，这里按并集多算无害，
        #     少算会让基金行误报 insufficient。
        wl_types = dict(
            self.db.query(WatchlistItem.symbol, WatchlistItem.asset_type)
            .filter(WatchlistItem.family_id == self.family_id, WatchlistItem.symbol.in_(self.symbols))
            .all()
        )
        pos_types = dict(
            self.db.query(Position.symbol, Position.asset_type)
            .filter(Position.family_id == self.family_id, Position.symbol.in_(self.symbols))
            .all()
        )
        fund_syms = {s for s, t in wl_types.items() if (t or '').lower() == 'fund'}
        fund_syms |= {s for s, t in pos_types.items() if (t or '').lower() == 'fund'}
        bare_fund_codes = sorted({c for c in (bare_code(s) for s in fund_syms) if c})
        if not bare_fund_codes:
            return
        since = date.today() - timedelta(days=DRAWDOWN_FIXED_WINDOW_DAYS)
        # 只取计算所需 4 列（load_nav_points 按属性名取值，列元组同样满足），
        # 比整实体少构造 DailyWorth ORM 对象（每基金 ~1095 行/3 年）
        nav_rows = (
            self.db.query(DailyWorth.fund_code, DailyWorth.date, DailyWorth.acc_nav, DailyWorth.unit_nav)
            .filter(DailyWorth.fund_code.in_(bare_fund_codes), DailyWorth.date >= since)
            .order_by(DailyWorth.fund_code, DailyWorth.date)
            .all()
        )
        by_code = {}
        for r in nav_rows:
            by_code.setdefault(r.fund_code, []).append(r)
        for code, rows in by_code.items():
            result = compute_max_drawdown(load_nav_points(rows))
            if result and result.sample_size >= DRAWDOWN_MIN_SAMPLES:
                self._fund_drawdowns[code] = {
                    'max_drawdown': round(result.max_drawdown, 2),
                    'basis': 'fixed_3y',
                    'window': DRAWDOWN_FIXED_WINDOW_LABEL,
                    'as_of': result.as_of,
                }
            # 复用同一批 3 年净值行计算区间 / 年化收益（#4022），不再查第二遍
            returns = compute_fund_return_fields(rows)
            if returns:
                self._fund_returns[code] = returns

    def _prefetch_channel_links(self, bare_codes: list):
        # 8d. 跨渠道关联（#2504：取数在 channel_link_types；按品类筛侧别在 collect_links）
        self._channel_links = fetch_rows_for_symbols(self.db, self.symbols, bare_codes)

    # —— 取数接口（enrich 函数调用）——
    def get_position_stats(self, symbol: str) -> Optional[dict]:
        return self._position_stats.get(symbol)

    def get_position_market_value(self, symbol: str) -> float:
        return self._position_market_value.get(symbol, 0.0)

    def get_avg_current_price(self, symbol: str) -> float:
        return self._avg_current_price.get(symbol, 0.0)

    def get_latest_quote(self, symbol: str) -> Optional[dict]:
        return self._latest_quote.get(symbol)

    def get_price_at_added(self, symbol: str) -> Optional[float]:
        return self._price_at_added.get(symbol)

    def get_advisor(self, symbol: str) -> Optional[AdvisorPortfolio]:
        return self._advisor.get(symbol)

    def get_advisor_ratios(self, symbol: str) -> Optional[list[float]]:
        return self._advisor_ratios.get(symbol)

    def get_manager(self, symbol: str) -> Optional[object]:
        return self._manager.get(manager_symbol(symbol))

    def get_manager_reps(self, symbol: str) -> list[str]:
        return self._manager_reps.get(manager_symbol(symbol), [])

    def get_fund_type(self, symbol: str) -> Optional[str]:
        code = bare_code(symbol)
        return self._fund_types.get(code) if code else None

    def get_watchlist_item(self, symbol: str) -> Optional[WatchlistItem]:
        return self._watchlist_item.get(symbol)

    def get_position_meta(self, symbol: str):
        """代表持仓行（symbol/market/asset_type/name 列），_build_holding_row 构造虚拟行用。"""
        return self._position_meta.get(symbol)

    def _prefetch_asset_metadata(self):
        """5c. 资产元数据（#3855）：按 symbol 一次 IN 查齐 + 关联表一次查齐。

        与自选行的分组/标签链接**分开**两套（元数据按业务键归属，自选行按 item_id）：
        切换期两份都在，读侧由 `holdings._enrich_holding_with_watchlist` 决定谁优先。
        """
        if not self.symbols:
            return
        rows = (
            self.db.query(AssetMetadata)
            .filter(AssetMetadata.symbol.in_(self.symbols), AssetMetadata.family_id == self.family_id)
            .all()
        )
        if not rows:
            return
        for row in rows:
            self._metadata[row.symbol] = row
        metadata_ids = [row.id for row in rows]
        for metadata_id, group_id in (
            self.db.query(AssetMetadataGroup.metadata_id, AssetMetadataGroup.group_id)
            .filter(AssetMetadataGroup.metadata_id.in_(metadata_ids))
            .all()
        ):
            self._metadata_group_links.setdefault(metadata_id, []).append(group_id)
        for metadata_id, tag_id in (
            self.db.query(AssetMetadataTag.metadata_id, AssetMetadataTag.tag_id)
            .filter(AssetMetadataTag.metadata_id.in_(metadata_ids))
            .all()
        ):
            self._metadata_tag_links.setdefault(metadata_id, []).append(tag_id)
        # 分组名：元数据可能挂了一个自选行没挂的分组，缺名会让前端显示成 id
        extra_group_ids = [g for links in self._metadata_group_links.values() for g in links]
        missing = [gid for gid in dict.fromkeys(extra_group_ids) if gid not in self._group_names]
        if missing:
            for gid, gname in self.db.query(WatchlistGroup.id, WatchlistGroup.name).filter(
                WatchlistGroup.id.in_(missing)
            ):
                self._group_names[gid] = gname

    def get_metadata(self, symbol: str) -> Optional[AssetMetadata]:
        """该 symbol 的元数据行（不存在返回 None；业务键归属，与自选行无关）。"""
        return self._metadata.get(symbol)

    def get_metadata_group_ids(self, symbol: str) -> list[int]:
        row = self._metadata.get(symbol)
        if row is None:
            return []
        return list(self._metadata_group_links.get(row.id, []))

    def get_metadata_tag_ids(self, symbol: str) -> list[int]:
        row = self._metadata.get(symbol)
        if row is None:
            return []
        return list(self._metadata_tag_links.get(row.id, []))

    def get_metadata_group_names(self, symbol: str) -> list[str]:
        return [self._group_names[g] for g in self.get_metadata_group_ids(symbol) if g in self._group_names]

    def get_group_ids(self, item_id: int) -> list[int]:
        return list(self._group_links.get(item_id, []))

    def get_tag_ids(self, item_id: int) -> list[int]:
        return list(self._tag_links.get(item_id, []))

    def get_group_names(self, item_id: int) -> list[str]:
        return [self._group_names[g] for g in self._group_links.get(item_id, []) if g in self._group_names]

    def resolve_display_name(self, symbol: str, asset_type: Optional[str] = None) -> str:
        """展示名反查链的**批量版**——口径单一真相源在 `services.display_names.resolve_by_chain`
        （与 `watchlist_service.resolve_display_name` 同序，改链序只改那一处）。
        """
        return resolve_by_chain(self._name_maps, symbol, asset_type)

    def _sync_name_maps(self) -> None:
        """把本 ctx 已预取的字典钉进共享载体（含 `_advisor` / `_manager`，值是 ORM 对象）。"""
        self._name_maps.advisor = {k: (v.name or '') for k, v in self._advisor.items() if getattr(v, 'name', None)}
        self._name_maps.manager = {k: (v.name or '') for k, v in self._manager.items() if getattr(v, 'name', None)}

    def resolve_item_display_name(self, item: WatchlistItem) -> str:
        """快照优先版展示名（#1508）——与 watchlist_service.resolve_item_display_name 同语义。"""
        snap = (getattr(item, 'name', None) or '').strip()
        if snap:
            return snap
        return self.resolve_display_name(item.symbol, item.asset_type)

    # display fields
    def get_bond_term(self, symbol: str) -> Optional[ConvertibleBondTerm]:
        return self._bond_terms.get(symbol)

    def get_bond_adjust(self, symbol: str) -> Optional[dict]:
        """下修历史聚合（#2585）：{'count': 条数, 'last': 最近一条记录}，未抓过为 None。"""
        return self._bond_adjust.get(symbol)

    def get_index_valuation(self, symbol: str) -> Optional[IndexValuation]:
        code = bare_code(symbol)
        return self._index_valuations.get(code) if code else None

    def get_fund_drawdown(self, symbol: str) -> Optional[dict]:
        code = bare_code(symbol)
        return self._fund_drawdowns.get(code) if code else None

    def get_channel_links(self, symbol: str, asset_type: str = '') -> list[ChannelLink]:
        """预取行里属于本标的（按 `asset_type` 定侧别）的关联行。"""
        return [row for row, _side, _role in select_rows(self._channel_links, symbol, asset_type)]

    def get_category_fields(self) -> dict:
        """品类视图统一表的批量预取结果（#4022）：{'manager': {...}, 'fund': {...}}。"""
        return self._category_fields

    def get_fund_return(self, symbol: str) -> dict:
        """基金区间 / 年化收益（裸码键，复用 3 年净值预取，见 category_fields）。"""
        code = bare_code(symbol)
        return self._fund_returns.get(code, {}) if code else {}
