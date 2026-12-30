# -*- coding: utf-8 -*-
"""`list_position_pnl` 的行构造与检索参数（#1711 口径，#3430 从 tools.py 拆出）。

为什么单独成文件：``tools.py`` 是体量守卫的冻结基线（719 行封顶），而本工具要接
``symbol`` / ``limit`` / ``order`` 三个参数。「按代码精确取一只」不是新职责，但塞进
基线文件只能靠挪别的东西腾位置；口径说明随之整体搬来，避免「实现在这里、为什么
这么算在那儿」的两处真相。

口径（与持仓页 ``position_presenter.enrich_position_dict`` 同源）：

- 市值走唯一口径 ``position_valuation.market_value_cents``（本币直算，不查库不出网）；
- 盈亏 = (现价 − 成本均价) × 份额（整数分，``Money.multiply_price_quantity``），
  无成本均价（avg_price=0）时盈亏记 0——与持仓页盈亏列逐字同口径；
- 成本 = 成本均价 × 份额（与 ``position_aggregation._position_cost_cents`` 同式）；
- 盈亏率 = 盈亏 / 成本（整数分相除后转百分比，2 位小数），成本为 0 时 None
  （聚合页对应显示 "--"，不参与排序、沉底）。

**三个检索参数缺省时出参与改造前逐字一致**（全量、按盈亏率降序、``count`` = 行数）。
这是硬要求：叙事轮的数据投影（``narrative_projection``）只压 prompt、不压工具出参，
前端表格与既有评估用例都建立在「不传参 = 全量」上。
"""

from typing import Any, Dict, List

from app.core.money import Money
from app.services.position.position_valuation import market_value_cents

ORDER_DESC = 'desc'
ORDER_ASC = 'asc'

#: ``limit`` 上限：再多也不会有人逐条看，且能挡住「一整年流水」式的误传。
MAX_LIMIT = 500

#: 代码匹配的最短长度：低于 4 位按后缀匹配会把「110」匹到一大堆标的。
MIN_SYMBOL_LEN = 4


def build_items(positions) -> List[dict]:
    """持仓 ORM 行 → 明细行（键顺序即前端表格列序，改名会动表格契约）。"""
    items = []
    for p in positions:
        mv_cents = market_value_cents(p)
        cost_cents = Money.multiply_price_quantity(p.avg_price, p.quantity) if p.avg_price else 0
        pnl_cents = Money.multiply_price_quantity(p.current_price - p.avg_price, p.quantity) if p.avg_price else 0
        pnl_rate = round(pnl_cents / cost_cents * 100, 2) if cost_cents > 0 else None
        items.append(
            {
                'symbol': p.symbol,
                'name': p.name,
                'type': p.asset_type,
                'account_name': p.account_name,
                'quantity': Money.min_unit_to_shares(p.quantity),
                'avg_price': Money.price_units_to_yuan(p.avg_price),
                'current_price': Money.price_units_to_yuan(p.current_price),
                'cost': Money.cents_to_yuan(cost_cents),
                'market_value': Money.cents_to_yuan(mv_cents),
                'pnl': Money.cents_to_yuan(pnl_cents),
                'pnl_rate': pnl_rate,
            }
        )
    return items


def sort_items(items: List[dict], order: str = ORDER_DESC) -> None:
    """原地按盈亏率排序；无成本价（None）的行**两个方向都沉底**，不参与排序。

    与改造前的 ``sort(key=(is not None, rate), reverse=True)`` 等价：那版的 None 落在
    尾部，这里显式分段，「升序」时才不会把 None 顶到最前面（模型会把它读成「跌最多」）。
    """
    has_rate = [r for r in items if r['pnl_rate'] is not None]
    no_rate = [r for r in items if r['pnl_rate'] is None]
    has_rate.sort(key=lambda r: r['pnl_rate'], reverse=(order != ORDER_ASC))
    items[:] = has_rate + no_rate


def _limit_of(params: dict) -> int:
    """取 ``limit``：非正整数 / 非数字一律当「不限」，不 throw（工具层不做参数纠错）。"""
    try:
        value = int(params.get('limit') or 0)
    except (TypeError, ValueError):
        return 0
    return min(value, MAX_LIMIT) if value > 0 else 0


def _match_symbol(items: List[dict], symbol: str) -> List[dict]:
    """按代码取行：先精确、再后缀（``SH600000`` 与 ``600000`` 两种写法都认）。"""
    upper = symbol.upper()
    exact = [r for r in items if str(r.get('symbol') or '').upper() == upper]
    if exact or len(upper) < MIN_SYMBOL_LEN:
        return exact
    return [r for r in items if str(r.get('symbol') or '').upper().endswith(upper)]


def narrow(items: List[dict], params: dict) -> Dict[str, Any]:
    """按检索参数收窄并排序，返回工具出参 ``{'items', 'count'[, 'filter']}``。

    ``filter`` 只在真的收窄时出现：模型据此知道「空结果是筛出来的，不是没有持仓」，
    否则一次写错的代码会让它回答「你没有任何持仓」。``order`` 不单独构成收窄
    （默认值就是 desc），只在有 symbol / limit 时一并回显。
    """
    order = ORDER_ASC if params.get('order') == ORDER_ASC else ORDER_DESC
    sort_items(items, order)
    out = items
    symbol = str(params.get('symbol') or '').strip()
    if symbol:
        out = _match_symbol(out, symbol)
    limit = _limit_of(params)
    if limit:
        out = out[:limit]
    payload: Dict[str, Any] = {'items': out, 'count': len(out)}
    if symbol or limit:
        payload['filter'] = {'symbol': symbol or None, 'limit': limit or None, 'order': order}
    return payload


__all__ = ['MAX_LIMIT', 'ORDER_ASC', 'ORDER_DESC', 'build_items', 'narrow', 'sort_items']
