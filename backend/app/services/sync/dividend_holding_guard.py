# app/services/sync/dividend_holding_guard.py
"""除息日持仓守卫：只给「当天确实还持有」的持仓行发分红流水。

背景（020106 实踩，2026-12-03）：卖出流水确实入库了，但两笔卖出最初是
``symbol=NULL`` 的悬空流水，事后 reattach 时 ``recompute=false``，持仓行从未
被标记 cleared；其中一行的 E 账户快照锚点还晚于卖出日。于是自动分红 job 只按
「active + 份额 > 0」判定，把清仓之后两次分红又按当前份额算了一遍。

判据（保守，宁可漏记不可记错）：按该持仓行自己的份额流水 + 快照锚点按日滚动：
- 净额跌到 0 ⇒ 视为清仓，此后只有**新的买入流水**能重新建仓；
- 快照锚点是**基线**不是增量（与 positions 锚点口径一致：`quantity =
  snapshot_quantity + Σ(confirm_date > snapshot_date)`）：锚点日把净额重置为
  快照份额，锚点前流水已含在快照里、不得再叠加（2026-12 实测 012708 被翻倍）；
- 快照锚点晚于清仓日时是陈旧证据，不得复活已清仓持仓（020106 的 10 月分红
  正是被 2026-08-12 这个晚于卖出日的 E 账户锚点放行的）；
- 完全没有份额证据（快照直接导入、无流水）⇒ 无法判定，调用方沿用持仓行现状。

为什么要把快照锚点算进去：E 账户导入的持仓只有锚点没有买入流水，漏掉它会把
「锚点 1234 份 + 一笔小额卖出」误判成净额为负，吞掉真实分红。

## 为什么返回「份额」而不是布尔（2026-12-08，SZ000568 实踩）

1. **除息日净额 ≠ 今天的份额**：旧实现只回答「持有 / 不持有」，金额仍取
   ``position.quantity``（派生到今天的值）——012708 除息日 16626.44 份却按今天
   的 5543.22 份记，少记三分之二；反过来建仓后补记又会按放大后的份额多记。
2. **「有流水但全部晚于除息日」被当成「没有证据」**：旧实现 ``if not events:
   return True`` 把纯快照导入与「买入流水都在除息日之后」混为一谈；后者正是
   SZ000568 2026-01-30 那条分红的成因（400 天回看抓到的历史事件，按快照份额补记）。

故本模块只暴露一个判据函数 :func:`held_shares_on`，返回**当天净份额**（三态）：
``None`` 无份额证据 ⇒ 沿用持仓现状；``0`` 当天未持有（已清仓或份额流水全部晚于当天）；
``> 0`` 当天持有，数值即应据以计算分红金额的份额。``was_held_on`` 是 ``> 0`` 薄封装。

⚠️ 「当天之前只有金额型买入（quantity=0）且带份额买入晚于当天」属于**无份额证据**
（``None``），不是 ``0``——2026-12-31 丰山转债 SH113649 补：旧实现只看全量 rows 是否
带份额，被 2026 年的带份额买入误判成「除息日当天未持有」。
"""

from datetime import date
from typing import Optional

from app.domains.transactions.dates import as_day
from app.domains.transactions.models import Transaction

_SHARE_IN = ('buy', 'deposit', 'split', 'dividend_reinvest')
_SHARE_OUT = ('sell', 'withdraw')
_BUY_TYPES = ('buy', 'deposit')


def _has_share_quantity(rows) -> bool:
    """这批份额流水里是否有任何一条真的带份额（``quantity > 0``）。

    金额型买入（只记 amount、quantity=0）在真库存在（001010 三条买入全如此），
    它证明不了「当时持有」，但也证明不了「当时没持有」——只能算「无份额证据」。
    单独成函数是为了不把分支堆进 ``held_shares_on``（体量守卫按函数算复杂度）。
    """
    return any(int(q or 0) > 0 for _t, q, _a, _c, _d in rows)


def _has_amount_only_buy_on_or_before(rows, day: date) -> bool:
    """``day`` 及之前存在只记金额、未记份额的买入流水（知道买过，但不知道份额）。

    丰山转债 SH113649 形态（2026-12-31）：2023 年旧导入买入只落金额（quantity=0），
    2026 年带份额买入晚于除息日——只看全量 rows 的 ``_has_share_quantity`` 会把
    「有买入但缺份额」误判成「当天未持有」（0），这里应判为无法判定（None）。
    """
    for txn_type, quantity, amount, confirm_date, trade_date in rows:
        if txn_type not in _BUY_TYPES or int(quantity or 0) > 0 or int(amount or 0) <= 0:
            continue
        flow_day = as_day(confirm_date or trade_date)
        if flow_day is not None and flow_day <= day:
            return True
    return False


def held_shares_on(db, position, day: date) -> Optional[int]:
    """``day`` 当天该持仓行的净持有份额（最小单位）；无法判定返回 ``None``。

    三态语义见模块 docstring。**金额必须用这个数算**，不能用 ``position.quantity``——
    后者是派生到今天的值，拿它算历史除息事件会随之后的买卖漂移。
    份额变动按**确认日**优先（与 ``position_buy_command._txn_effective_date`` 同口径）：
    基金份额在 T+1 确认日才真实变动，快照反映的也是登记状态。
    """
    position_id = getattr(position, 'id', None)
    if position_id is None:
        return None  # 无主键（单测桩 / 未 flush 的对象）：无法判定，沿用旧口径

    rows = (
        db.query(
            Transaction.txn_type,
            Transaction.quantity,
            Transaction.amount,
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
    for txn_type, quantity, _amount, confirm_date, trade_date in rows:
        flow_day = as_day(confirm_date or trade_date)
        qty = int(quantity or 0)
        if flow_day is None or flow_day > day or qty <= 0:
            continue
        events.append((flow_day, qty if txn_type in _SHARE_IN else -qty, False))

    anchor_qty = int(getattr(position, 'snapshot_quantity', 0) or 0)
    anchor_day = as_day(getattr(position, 'snapshot_date', None))
    if anchor_qty > 0 and anchor_day is not None and anchor_day <= day:
        events.append((anchor_day, anchor_qty, True))

    if not events:
        # 有份额流水、但每一条都晚于 day ⇒ 本地账本明确显示当天还没建仓。
        # 但「无份额证据」必须返回 None，否则会吞掉真实分红，它有三种形态：
        # rows 为空（纯快照导入）、流水的 quantity 全为 0（金额型买入），
        # 或 day 之前只有金额型买入、带份额买入全在 day 之后（见下方 helper）。
        if _has_amount_only_buy_on_or_before(rows, day):
            return None
        return 0 if _has_share_quantity(rows) else None

    net = 0
    cleared = False
    for _day, delta, is_anchor in sorted(events, key=lambda e: (e[0], e[2])):
        if is_anchor:
            if not cleared:
                net = delta  # 锚点是基线重置（非增量）；陈旧锚点不复活已清仓持仓
            continue
        net += delta
        if net <= 0:
            net, cleared = 0, True
        else:
            cleared = False
    return net


def was_held_on(db, position, ex_date: date) -> bool:
    """除息日当天是否持有（兼容薄封装）。

    无法判定（``None``）时沿用旧行为：信任持仓行现状。需要金额时用
    :func:`held_shares_on`，别用本函数的布尔值再回头取 ``position.quantity``。
    """
    held = held_shares_on(db, position, ex_date)
    return True if held is None else held > 0


__all__ = ['held_shares_on', 'was_held_on']
