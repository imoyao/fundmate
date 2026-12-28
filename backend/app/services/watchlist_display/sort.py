# -*- coding: utf-8 -*-
"""用户列内排序（#991 / #1331 / #1332）。

纯函数：入参是已 enrich 的行 dict，只依赖行内字段，不碰库——与展示字段的
「可延后补算」绑定：排序白名单里的字段必须在**分页前**就已填充，故它们全部
在基础 enrich 内，展示专用 enrich（`fields.py`）不得进白名单。
"""

from loguru import logger

# 用户列内排序白名单（#991）：仅开放行字典中真实存在的数值/日期字段，
# 防止任意字段名注入排序。added_return 为派生值（前端「添加后涨幅」列），
# 由 _user_sort_metric 现算，不在本集合内。
USER_SORTABLE_FIELDS = frozenset(
    {
        # #1331：前端「代码/名称」列（product）标了 sortable:custom 却未开放白名单，
        # 导致点击排序静默失效；映射为 symbol（代码）字典序，稳定且不耦合名称本地化。
        'product',
        'created_at',
        'current_price',
        'change_pct',
        'holding_quantity',
        'holding_cost_price',
        'position_market_value',
        'holding_pnl',
        'holding_pnl_percent',
        'price_at_added',
        # #1332：#993 引入的 4 个候选列放开排序；下列字段均已在 enrich 阶段下发（见 enrich_item），
        # 排序键值由 _user_sort_metric 现算：
        # - holding_cost_price：数值，来自 positions 加权成本（_compute_holding_stats）；
        # - type_label：资产类型中文标签（字符串），单一来源 app.core.constants.TYPE_LABELS（#1171）；
        # - updated_at：ISO 字符串，字典序即时间序；
        # - groups：多值（group_ids），按首个分组 id 字典序、无分组恒排末尾（语义见 _user_sort_metric）。
        'type_label',
        'updated_at',
        'groups',
        # P6-3 #4196：利益一致性事实排序（仅已披露基金经理自持区间者有序，按区间下限降序）
        'evidence_alignment',
    }
)


def _user_sort_metric(row: dict, sort_by: str):
    """取排序键值；缺失/不可比较返回 None（恒排末尾）。"""
    if sort_by == 'product':
        # 「代码/名称」列（#1331）：按 symbol（代码）字典序排序，稳定；symbol 缺失则排末尾
        return row.get('symbol')
    if sort_by == 'groups':
        # 所属分组（多值字段，#1332）：排序语义取「首个分组」——优先 group_ids 首个
        # 元素（分组 id）字典序；若无 group_ids 则退化为首个 group_names（分组名）；
        # 无分组恒排末尾。多分组整体顺序按首个分组定，与前端展示首个分组一致。
        ids = row.get('group_ids') or []
        if ids:
            return ids[0]
        names = row.get('group_names') or []
        return names[0] if names else None
    if sort_by == 'added_return':
        # 派生列：添加后收益金额 =（现价 - 添加日收盘价）× 持有数量，
        # 与前端 addedReturnAmount 同口径；三要素缺一则无意义
        cur = row.get('current_price')
        added = row.get('price_at_added')
        qty = row.get('holding_quantity')
        if cur is None or added is None or not qty:
            return None
        try:
            return (float(cur) - float(added)) * float(qty)
        except (TypeError, ValueError):
            return None
    if sort_by == 'evidence_alignment':
        # 未披露经理自持区间的行返回 None（恒排末尾，不把「未披露」当 0）
        evidence = row.get('evidence') or {}
        if not evidence.get('alignment_disclosed'):
            return None
        return evidence.get('manager_holding_lower_wan') or 0.0
    v = row.get(sort_by)
    if v is None:
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return str(v)


def apply_user_sort(data: list, sort_by, sort_order):
    """用户列内排序（#991）。

    - 未指定 sort_by：维持原顺序（置顶优先 + 更新时间倒序）；
    - 白名单外 sort_by：维持原顺序返回，但明确告警（#1331 消除「点击无反应」式静默失败），
      便于后续新增可排序列漏登记白名单时第一时间暴露，而非毫无提示；
    - 排序稳定且置顶行仍前置：用户排序只改变同优先级内的次序，
      不破坏「置顶恒在顶部」的既有心智；
    - 值缺失（None）的行无论升降序都排在末尾，避免空值干扰阅读。
    """
    if not sort_by:
        return data
    # 白名单外字段（含前端标了排序但后端未开放）：原序返回 + 告警，避免静默失效
    if sort_by not in USER_SORTABLE_FIELDS and sort_by != 'added_return':
        logger.warning(
            'watchlist 排序忽略非白名单字段 sort_by={!r}（前端标了排序但后端未开放，'
            '如确属可排序列请在 USER_SORTABLE_FIELDS 登记）',
            sort_by,
        )
        return data
    reverse = sort_order == 'desc'

    decorated = [(_user_sort_metric(r, sort_by), r) for r in data]
    known = [(m, r) for m, r in decorated if m is not None]
    unknown = [r for m, r in decorated if m is None]
    known.sort(key=lambda t: t[0], reverse=reverse)  # 主排序：用户选的指标
    known.sort(key=lambda t: 0 if t[1].get('is_pinned') else 1)  # 次排序：置顶前置（稳定）
    return [r for _, r in known] + unknown
