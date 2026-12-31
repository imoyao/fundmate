# -*- coding: utf-8 -*-
"""清仓后涨跌幅（#2773 · 从 `cleared_cycles.py` 拆出，#3488）。

WHY 单独成模块
    这个指标回答的是**卖出决策对不对**（卖掉之后它涨了还是跌了），观察对象虽然也是
    清仓周期，但它的**取数**要碰 `daily_worth` / `price_history`，与「从流水 FIFO
    聚合周期」是两件事。混在一个文件里，纯聚合函数会看起来像有 db 依赖，
    文件也一路涨过 800 行上限（#3488 拆分的直接动因）。

    `cleared_cycles.py` 仍是清仓口径的唯一真相源：本模块只接收它产出的周期 dict，
    往每个 dict 上**原地**补 `post_clear_*` 四个字段，不重算盈亏、不改周期边界。

口径（#2773 验收，改动前先读）
    场所决定取数（`identity` 前缀，与周期分组同一个键）：

    - ``OTC:`` 场外基金 → `daily_worth`，acc_nav 优先、缺失回落 unit_nav；
    - ``EXCHANGE:`` 场内 → `price_history.adj_close`（前复权）；
    - ``NO_VENUE:`` 无场所实体（经理 / 投顾组合 / 指数）→ ``not_supported``，
      没有可信市价就不假装能算。

    四个状态码互斥且穷尽；**算不出一律回 None + 状态**，禁止回 0 ——
    「卖掉之后没涨没跌」和「根本没有净值可算」是两件事，混成 0 会让复盘结论
    系统性地偏向「卖得都对」。
"""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Optional, Sequence, Tuple

POST_CLEAR_OK = 'ok'
POST_CLEAR_NO_ANCHOR = 'no_nav_at_sell'
POST_CLEAR_NO_AFTER = 'no_nav_after'
POST_CLEAR_NOT_SUPPORTED = 'not_supported'


def _aligned_pair(
    anchor: Optional[Tuple[Optional[float], Optional[float], date]],
    latest: Optional[Tuple[Optional[float], Optional[float], date]],
) -> Optional[Tuple[float, float, date, date, str]]:
    """取**同口径**的前后两点：两边都有 acc_nav 就用 acc，否则两边都用 unit_nav。

    混用会直接算错：acc_nav 含分红再投、unit_nav 不含，一边 acc 一边 unit 时，
    中间只要分过红，看起来就像凭空涨了一截。宁可返回 None（降级成「算不出」），
    也不混口径凑一个数出来。

    返回值末位是**实际使用的口径**（``acc_nav`` / ``unit_nav``）：这个数要落进
    `post_clear_basis` 随值下发，用户才能判断「分红算没算进去」。不标口径的话，
    同一列里混着两种算法，谁也说不清某一行为什么和别人不一样。
    """
    if not anchor or not latest:
        return None
    a_unit, a_acc, a_date = anchor
    l_unit, l_acc, l_date = latest
    if a_acc is not None and l_acc is not None:
        return (a_acc, l_acc, a_date, l_date, 'acc_nav')
    if a_unit is not None and l_unit is not None:
        return (a_unit, l_unit, a_date, l_date, 'unit_nav')
    return None


def _exchange_pair(
    anchor: Optional[Tuple[Optional[float], Optional[float], date]],
    latest: Optional[Tuple[Optional[float], Optional[float], date]],
) -> Optional[Tuple[float, float, date, date, str]]:
    """场内：取前复权收盘价（``adj_close``），**不用**未复权 ``close``。

    跨分红除权时未复权价会向下跳一个分红台阶，于是「卖出后跌了 5%」可能纯属除权——
    那是把分红记成亏损，方向都错了。故场内只认前复权，缺了就报「算不出」。
    """
    if not anchor or not latest:
        return None
    a_adj, _, a_date = anchor
    l_adj, _, l_date = latest
    if a_adj is None or l_adj is None or a_adj <= 0:
        return None
    return (a_adj, l_adj, a_date, l_date, 'adj_close')


def attach_post_clear_performance(
    cycles: Sequence[Dict[str, Any]],
    anchors: Dict[Tuple[str, str], Tuple[Optional[float], Optional[float], date]],
    latest: Dict[str, Tuple[Optional[float], Optional[float], date]],
) -> List[Dict[str, Any]]:
    """给每个已清仓周期补「清仓后涨跌幅」（#2773，原地写入并返回该批 dict）。

    Args:
        cycles: `compute_cleared_cycles` 的产物（元素被原地修改）。
        anchors: ``{(identity, 'YYYY-MM-DD'): (主, 备, 日期)}``。键里带日期，是因为
            同一标的可以清仓多轮，每轮锚点各不相同。场外主/备是 ``(unit, acc)``，
            场内主是 ``adj_close``、备恒为 None。
        latest: ``{identity: (主, 备, 日期)}``，库中最新一条。

    Returns:
        同一批周期 dict 组成的新列表（元素对象是同一批，便于链式调用）。

    状态语义（**禁止把算不出回成 0**）：
        - ``ok``：算出来了，同时给 ``post_clear_as_of``（最新净值日 / 交易日）与
          ``post_clear_basis``（用了哪个口径）；
        - ``no_nav_at_sell``：卖出日及之前没有可用价（场外无净值 / 场内无前复权价）。
          多为 #2343 之前清仓的周期（持仓行被物理删除、历史数据从没拉过）；
        - ``no_nav_after``：有锚点，但卖出之后没有更新的数据（净值停更 / 行情停更）。
          此时涨跌幅恒为 0，那是「没数据」不是「没涨」；
        - ``not_supported``：无交易场所的实体（经理 / 投顾组合 / 指数），或场内缺
          前复权价——不动用未复权 ``close`` 顶替。

    ``post_clear_as_of`` 只在 ``ok`` 时有值。不返回这个日期，用户会把一个可能停在
    几个月前的数当成实时值——「截至」必须跟着数一起走（#2773 验收口径）。
    """
    for c in cycles or []:
        identity = c.get('identity') or ''
        c['post_clear_pct'] = None
        c['post_clear_as_of'] = None
        c['post_clear_basis'] = None
        c['post_clear_status'] = POST_CLEAR_NOT_SUPPORTED

        is_otc = identity.startswith('OTC:')
        is_exchange = identity.startswith('EXCHANGE:')
        if not (is_otc or is_exchange):
            continue  # 无场所实体：没有可信市价，不猜

        sold = c.get('last_sell_date')
        if not sold:
            c['post_clear_status'] = POST_CLEAR_NO_ANCHOR
            continue

        anchor = anchors.get((identity, sold))
        latest_row = latest.get(identity)
        pair = _aligned_pair(anchor, latest_row) if is_otc else _exchange_pair(anchor, latest_row)
        if pair is None:
            c['post_clear_status'] = POST_CLEAR_NO_ANCHOR
            continue
        a_val, l_val, a_date, l_date, basis = pair
        if l_date <= a_date:
            c['post_clear_status'] = POST_CLEAR_NO_AFTER
            continue

        c['post_clear_pct'] = round((l_val / a_val - 1) * 100, 2)
        c['post_clear_as_of'] = l_date.isoformat()
        c['post_clear_basis'] = basis
        c['post_clear_status'] = POST_CLEAR_OK

    return list(cycles or [])


def attach_post_clear(db, cycles: Sequence[Dict[str, Any]]) -> None:
    """取锚点与最新价，补齐「清仓后涨跌幅」（#2773 的 db 侧，原地写入）。

    查询次数：场外 = 不同清仓日数量 + 1（最新净值）；场内 = 不同清仓日数量 + 1
    （最新交易日）。同一天清仓的多只标的合并成一次批量查询。为什么不一次 SQL
    全取：每轮周期的锚点日期各不相同，而「每只取 <= 各自日期的最近一条」在一条
    SQL 里表达不出来（得用变日期子查询），退化成 N 次轻量查询反而更简单可靠——
    周期量级是几十条，且这条路径只在用户打开复盘页时走一次。

    场外与场内**分两路取数**：一个读 `daily_worth`（净值），一个读 `price_history`
    （前复权收盘价）。口径互不相通，故不能合成一次查询，也不能互相顶替。
    """
    # 日期解析与入参校验同源（`cleared_cycles._parse_iso_date`）：那套解析带
    # 「格式错就抛 ValueError」的契约，这里复制一份迟早会漂移；延迟导入是为了
    # 避开 `cleared_cycles → post_clear → cleared_cycles` 的模块级环。
    from app.services.analytics.cleared_cycles import _parse_iso_date
    from app.services.nav_service import NavService
    from app.services.price.adj_close_lookup import get_adj_close_at_or_before, symbol_of_exchange_identity

    otc_by_day: Dict[date, set] = {}
    otc_all: set = set()
    ex_by_day: Dict[date, set] = {}
    ex_all: set = set()
    for c in cycles or []:
        identity = c.get('identity') or ''
        sold = c.get('last_sell_date')
        if not sold:
            continue
        d = _parse_iso_date(sold, 'last_sell_date')
        if d is None:
            continue
        if identity.startswith('OTC:'):
            code = identity.split(':', 1)[1]
            otc_all.add(code)
            otc_by_day.setdefault(d, set()).add(code)
        else:
            symbol = symbol_of_exchange_identity(identity)
            if symbol:
                ex_all.add(symbol)
                ex_by_day.setdefault(d, set()).add(symbol)

    if not otc_all and not ex_all:
        attach_post_clear_performance(cycles, {}, {})
        return

    anchors: Dict[Tuple[str, str], Tuple[Optional[float], Optional[float], date]] = {}
    for d, codes in otc_by_day.items():
        for code, triple in NavService.get_navs_at_or_before(db, sorted(codes), d).items():
            anchors[(f'OTC:{code}', d.isoformat())] = triple
    for d, symbols in ex_by_day.items():
        for symbol, pair in get_adj_close_at_or_before(db, sorted(symbols), d).items():
            # 场内的「备」恒为 None：只有前复权一种口径，没有可回落的东西
            anchors[(f'EXCHANGE:{symbol}', d.isoformat())] = (pair[0], None, pair[1])

    latest: Dict[str, Tuple[Optional[float], Optional[float], date]] = {}
    if otc_all:
        # 最新净值：以今天为上界的「最近一条」。走同一方法是为了口径一致——
        # 两边都带 acc_nav，下游才能配对；单开一个「只返回 unit_nav」的查询
        # 会让 `_aligned_pair` 全部退化成 unit 口径，分红再投的标的就被算小。
        for code, triple in NavService.get_navs_at_or_before(db, sorted(otc_all), date.today()).items():
            latest[f'OTC:{code}'] = triple
    if ex_all:
        for symbol, pair in get_adj_close_at_or_before(db, sorted(ex_all), date.today()).items():
            latest[f'EXCHANGE:{symbol}'] = (pair[0], None, pair[1])

    attach_post_clear_performance(cycles, anchors, latest)
