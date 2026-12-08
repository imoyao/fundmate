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
- 完全没有份额证据（快照直接导入、无流水）⇒ 无法判定，调用方沿用持仓行现状。

为什么要把快照锚点算进去：E 账户导入的持仓只有锚点没有买入流水，漏掉它会把
「锚点 1234 份 + 一笔小额卖出」误判成净额为负，吞掉真实分红。

## 为什么返回「份额」而不是布尔（2026-12-08，SZ000568 实踩）

两件事必须同时解决，只修一件会被另一件掩盖：

1. **除息日净额 ≠ 今天的份额**。旧实现只回答「持有 / 不持有」，金额仍取
   ``position.quantity``（派生到今天的值）。实测 012708 除息日 16626.44 份，
   却按今天的 5543.22 份记——少记三分之二；反过来，建仓后补记历史事件时又会
   按放大后的份额多记。
2. **「有流水但全部晚于除息日」被当成了「没有证据」**。旧实现 ``if not events:
   return True`` 把两种形态混为一谈：纯快照导入（确实无流水，只能信任现状）
   与「买入流水都在除息日之后」（账本明确显示当时还没建仓）。后者正是
   SZ000568 2026-01-30 那条分红的成因——job 用 400 天回看窗口抓到了除息事件，
   而当时的持仓来自券商快照、历史买入流水还没导入，于是按快照份额补记了一笔
   「建仓前的分红」。

故本模块只暴露一个判据函数 :func:`held_shares_on`，返回**当天净份额**：

- ``None``：无任何份额证据 ⇒ 无法判定，调用方沿用持仓行现状（旧口径）；
- ``0``：有证据表明当天未持有（已清仓，或全部流水晚于当天）；
- ``> 0``：当天持有，数值即应据以计算分红金额的份额。

``was_held_on`` 保留为 ``> 0`` 的薄封装，兼容既有调用方。
"""

from datetime import date
from typing import Optional

from app.domains.transactions.dates import as_day
from app.domains.transactions.models import Transaction

_SHARE_IN = ('buy', 'deposit', 'split', 'dividend_reinvest')
_SHARE_OUT = ('sell', 'withdraw')


def _has_share_quantity(rows) -> bool:
    """这批份额流水里是否有任何一条真的带份额（``quantity > 0``）。

    金额型买入（只记 amount、quantity=0）在真库存在（001010 三条买入全如此），
    它证明不了「当时持有」，但也证明不了「当时没持有」——只能算「无份额证据」。
    单独成函数是为了不把分支堆进 ``held_shares_on``（体量守卫按函数算复杂度）。
    """
    return any(int(q or 0) > 0 for _t, q, _c, _d in rows)


def held_shares_on(db, position, day: date) -> Optional[int]:
    """``day`` 当天该持仓行的净持有份额（最小单位）；无法判定返回 ``None``。

    返回值的三态语义见模块 docstring：``None`` 无法判定 / ``0`` 当天未持有 /
    ``> 0`` 当天持有。**金额必须用这个数算**，不能用 ``position.quantity``——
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
        # 但「完全没有份额证据」必须返回 None，否则会吞掉真实分红，它有两种形态：
        # rows 为空（纯快照导入），或流水的 quantity 全为 0（金额型买入，见 _has_share_quantity）。
        return 0 if _has_share_quantity(rows) else None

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
    return net


def was_held_on(db, position, ex_date: date) -> bool:
    """除息日当天是否持有（兼容薄封装）。

    无法判定（``None``）时沿用旧行为：信任持仓行现状。需要金额时用
    :func:`held_shares_on`，别用本函数的布尔值再回头取 ``position.quantity``。
    """
    held = held_shares_on(db, position, ex_date)
    return True if held is None else held > 0


__all__ = ['held_shares_on', 'was_held_on']
