# app/services/sync/dividend_holding_guard.py
"""除息日持仓守卫：只给「当天确实还持有」的持仓行发分红流水。

背景（020106 实踩，2026-12-03）：卖出流水确实入库了，但两笔卖出最初是
``symbol=NULL`` 的悬空流水，事后 reattach 时 ``recompute=false``，持仓行从未
被标记 cleared；其中一行的 E 账户快照锚点还晚于卖出日。于是自动分红 job 只按
「active + 份额 > 0」判定，把清仓之后两次分红又按当前份额算了一遍。

判据（保守，宁可漏记不可记错）：按该持仓行自己的份额流水 + 快照锚点按日滚动：
- 净额跌到 0 ⇒ 视为清仓，此后只有**新的买入流水**能重新建仓；
- 快照锚点晚于清仓日时是陈旧证据，不得复活已清仓持仓（020106 的 10 月分红
  正是被 2026-08-12 这个晚于卖出日的 E 账户锚点放行的）；
- 完全没有份额证据（快照直接导入、无流水）⇒ 信任持仓行现状，维持旧行为。

为什么要把快照锚点算进去：E 账户导入的持仓只有锚点没有买入流水，漏掉它会把
「锚点 1234 份 + 一笔小额卖出」误判成净额为负，吞掉真实分红。
"""

from datetime import date

from app.domains.transactions.dates import as_day
from app.domains.transactions.models import Transaction

_SHARE_IN = ('buy', 'deposit', 'split', 'dividend_reinvest')
_SHARE_OUT = ('sell', 'withdraw')


def was_held_on(db, position, ex_date: date) -> bool:
    """除息日当天这个持仓行是否还持有份额。

    份额变动按**确认日**优先（与 ``position_buy_command._txn_effective_date`` 同口径）：
    基金份额在 T+1 确认日才真实变动，快照反映的也是登记状态。
    """
    position_id = getattr(position, 'id', None)
    if position_id is None:
        return True  # 无主键（单测桩 / 未 flush 的对象）：沿用既有口径，不误伤

    rows = (
        db.query(
            Transaction.txn_type,
            Transaction.quantity,
            Transaction.confirm_date,
            Transaction.trade_date,
        )
        .filter(
            Transaction.position_id == position_id,
            Transaction.txn_type.in_(_SHARE_IN + _SHARE_OUT),
        )
        .all()
    )
    # (日, 份额增量, 是否锚点)；同日先流水后锚点，保证卖清当天的旧锚点不翻盘
    events: list[tuple[date, int, bool]] = []
    for txn_type, quantity, confirm_date, trade_date in rows:
        day = as_day(confirm_date or trade_date)
        qty = int(quantity or 0)
        if day is None or day > ex_date or qty <= 0:
            continue
        events.append((day, qty if txn_type in _SHARE_IN else -qty, False))

    anchor_qty = int(getattr(position, 'snapshot_quantity', 0) or 0)
    anchor_day = as_day(getattr(position, 'snapshot_date', None))
    if anchor_qty > 0 and anchor_day is not None and anchor_day <= ex_date:
        events.append((anchor_day, anchor_qty, True))

    if not events:
        return True

    net = 0
    cleared = False
    for _day, delta, is_anchor in sorted(events, key=lambda e: (e[0], e[2])):
        if is_anchor and cleared:
            continue  # 陈旧锚点不能复活已被流水卖清的持仓
        net += delta
        if net <= 0:
            net, cleared = 0, True
        else:
            cleared = False
    return net > 0


__all__ = ['was_held_on']
