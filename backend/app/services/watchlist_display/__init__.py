# -*- coding: utf-8 -*-
"""自选列表的「展示行组装」包（#1606 落地，2026-12 拆包）。

WHY 独立于 `watchlist_service`
    `watchlist_service` 的职责是**查询 / 写入 / 状态机**（筛选查询、买入即入自选、
    卖出降级状态），而本包的职责是**把查询结果组装成前端要读的行**——字段别名归一、
    投顾 / 经理 / 可转债 / 指数估值 / 基金回撤 / 跨渠道关联等 enrich、持仓虚拟行构造、
    页内展示字段补算、用户列内排序。两者变化原因不同（改筛选口径 vs 改展示字段），
    故分文件而非并入 `watchlist_service`——否则只是把「1445 行的视图」改名成
    「1600 行的服务」（`conventions.md` §16.2 反对把复杂度搬家）。

WHY 拆包
    拆包前是单文件 1779 行 / 26 个顶层定义，`_build_holding_row` 一个函数就 145 行 /
    cc66（一半圈复杂度来自 40 多个 `advisor.x if advisor else None` 三元式）。按
    「数据从哪来 / 谁在用」落文件后，单文件最大 600 行、最长函数 ≤120 行：

    batch.py     `BatchContext`：一次 IN 查齐的预取上下文 + `_fetch_latest_navs`
    fields.py    展示专用 enrich（可转债 / 指数估值 / 基金回撤 / 跨渠道 / 投顾指标）
    holdings.py  持仓统计查询 + 持仓虚拟行 + 自选记录回填
    rows.py      自选行组装、自选∪持仓合并、分页 / 导出编排
    sort.py      用户列内排序白名单与纯函数

    **对调用方导入路径不变**：`from app.services import watchlist_display as display`、
    `from app.services.watchlist_display import BatchContext, apply_user_sort` 均照旧；
    本文件只做再导出，不放业务逻辑。

边界
    - 本层不碰 `g` / `request`：家庭 ID 由调用方显式传入（与 `watchlist_service` 同规），
      故可脱离请求上下文单测；
    - 只读组装：不提交事务、不写库（`enrich_*` / `list_*` / `build_*` 全为读）；
    - 对外 API 契约零变更（`conventions.md` §2.4）：字段名、嵌套结构与拆包前逐字一致。
"""

from app.services.watchlist_display.batch import (
    DRAWDOWN_FIXED_WINDOW_DAYS,
    DRAWDOWN_FIXED_WINDOW_LABEL,
    DRAWDOWN_MIN_SAMPLES,
    BatchContext,
    _fetch_latest_navs,
)
from app.services.watchlist_display.fields import (
    _apply_advisor_fields,
    _apply_advisor_fields_cached,
    _apply_bond_adjust_fields,
    _apply_bond_fields,
    _apply_bond_fields_cached,
    _apply_channel_link_fields,
    _apply_channel_link_fields_cached,
    _apply_fund_drawdown_fields,
    _apply_fund_drawdown_fields_cached,
    _apply_index_valuation_fields,
    _apply_index_valuation_fields_cached,
    apply_deferred_display_fields,
)
from app.services.watchlist_display.holdings import (
    _build_holding_row,
    _compute_avg_current_price,
    _compute_holding_stats,
    _compute_position_market_value,
    _compute_price_at_added,
    _enrich_holding_with_watchlist,
    list_holding_items,
)
from app.services.watchlist_display.rows import (
    build_all_items,
    enrich_item,
    export_items_rows,
    fill_page_display_fields,
    list_items_paginated,
)
from app.services.watchlist_display.sort import (
    USER_SORTABLE_FIELDS,
    _user_sort_metric,
    apply_user_sort,
)

__all__ = [
    'DRAWDOWN_FIXED_WINDOW_DAYS',
    'DRAWDOWN_FIXED_WINDOW_LABEL',
    'DRAWDOWN_MIN_SAMPLES',
    'USER_SORTABLE_FIELDS',
    'BatchContext',
    '_apply_advisor_fields',
    '_apply_advisor_fields_cached',
    '_apply_bond_adjust_fields',
    '_apply_bond_fields',
    '_apply_bond_fields_cached',
    '_apply_channel_link_fields',
    '_apply_channel_link_fields_cached',
    '_apply_fund_drawdown_fields',
    '_apply_fund_drawdown_fields_cached',
    '_apply_index_valuation_fields',
    '_apply_index_valuation_fields_cached',
    '_build_holding_row',
    '_compute_avg_current_price',
    '_compute_holding_stats',
    '_compute_position_market_value',
    '_compute_price_at_added',
    '_enrich_holding_with_watchlist',
    '_fetch_latest_navs',
    '_user_sort_metric',
    'apply_deferred_display_fields',
    'apply_user_sort',
    'build_all_items',
    'enrich_item',
    'export_items_rows',
    'fill_page_display_fields',
    'list_holding_items',
    'list_items_paginated',
]
