# -*- coding: utf-8 -*-
"""转换提交前的「同额反向流水」预检（2026-12-04，022365 事故复盘）。

## 为什么需要这道闸

真库 022365 的事故链是**两次错误叠加**：

1. 2026-06-11 导入支付宝确认单时，2025-12-09 的「转换转出 295 份」被记成了
   `buy`（落库成「初始买入」，持仓不减反增）；
2. 2026-12-03 用户发现转入基金 010710 少了这笔，手工补录同一笔转换 —— 生成一条
   `sell 295 份`，与那条假买入**一正一负刚好抵消**。

第 2 步发生时，系统没有发出任何提示：两条流水份额、金额完全相同、方向相反、
日期只差一天，却被当成两笔独立业务各记各的。结果是持仓份额与已实现盈亏同时失真，
直到对账报 `no_anchor` 才被发现（对账只说「差 188,002 份」，指不到根因）。

本模块在**落库前**把这种形态拦下来：同账户、同标的、份额相等、方向相反、
日期相近 ⇒ 一定有一笔是重复记账，先让用户核对流水，再提交。

## 判据刻意窄

- 必须**同 family + 同 ledger + 同 symbol_norm**：跨账户的同额买卖是正常调仓；
- 必须**方向相反**（已有 `buy` vs 本次转出）：同向的多笔买入不拦；
- 必须**份额相等**（容差 1%）：分两次各转一半、定投等场景份额不等，不拦；
- 日期窗口 **±1 天**：覆盖「T 日申请、T+1 确认」与导入时的确认日/净值日错位。

只有「同一天对同一只基金先买 295 份、又转换转出 295 份」才会命中。
这种形态无法与重复记账区分，宁可让用户点一次确认，也不能静默记两笔。
"""

from datetime import date, timedelta
from decimal import Decimal
from typing import Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.exceptions import ErrorCode, SBException
from app.core.money import Money
from app.domains.transactions.models import Transaction

#: 份额容差（相对值）。份额精度 1/100，1% 足以吃掉净值四舍五入的尾差，
#: 又远小于「分两次各转一半」这类真实差异（通常差 50%）。
_QTY_TOLERANCE = Decimal('0.01')


def find_mirror_buy(
    db: Session,
    *,
    family_id: int,
    ledger_id: Optional[int],
    symbol_norm: str,
    trade_date: date,
    out_qty_units: int,
) -> Optional[Transaction]:
    """查同账户、同标的、份额相等、日期 ±1 天的 `buy` 流水。

    `trade_date` 用 `func.date()` 归一后比较：存量流水里存在
    `'2025-12-09 00:00:00.000000'` 这种带时分秒的脏值，直接按字符串比日期会
    把同一天判成「不在区间内」（`'2025-12-09 00:00:00' > '2025-12-09'`）。
    """
    if not symbol_norm or out_qty_units <= 0:
        return None
    lo = (trade_date - timedelta(days=1)).isoformat()
    hi = (trade_date + timedelta(days=1)).isoformat()
    q = db.query(Transaction).filter(
        Transaction.family_id == family_id,
        Transaction.symbol_norm == symbol_norm,
        Transaction.txn_type == 'buy',
        func.date(Transaction.trade_date).between(lo, hi),
    )
    if ledger_id is not None:
        q = q.filter(Transaction.ledger_id == ledger_id)
    tolerance = int(Decimal(out_qty_units) * _QTY_TOLERANCE)
    for txn in q.order_by(Transaction.id):
        if abs((txn.quantity or 0) - out_qty_units) <= tolerance:
            return txn
    return None


def assert_no_mirror_buy(db: Session, family_id: int, position, trade_date: date, out_qty: Decimal) -> None:
    """命中同额反向买入 ⇒ 抛 409，把冲突流水原文写进 detail 供前端定位。

    参数取 `position` 而不是拆成 ledger/symbol：调用点只需传转换上下文，
    避免在 795 行的 `conversion_service` 里为一个安全闸门再多铺 6 行拆包。
    返回 None 表示无冲突。阈值与窗口见模块 docstring「判据刻意窄」。
    """
    out_qty_units = Money.shares_to_min_unit(out_qty)
    hit = find_mirror_buy(
        db,
        family_id=family_id,
        ledger_id=getattr(position, 'ledger_id', None),
        symbol_norm=getattr(position, 'symbol_norm', ''),
        trade_date=trade_date,
        out_qty_units=out_qty_units,
    )
    if hit is None:
        return
    conflict_qty = Money.min_unit_to_shares(hit.quantity or 0)
    raise SBException(
        code=ErrorCode.DUPLICATE_ENTRY.code,
        message=(
            f'{hit.trade_date} 已有一笔同标的 {conflict_qty} 份的买入流水（id {hit.id}，'
            f'备注「{hit.notes or ""}」），与本次转出份额相同、方向相反。'
            '这通常意味着「转换转出」曾被导入记成买入；请先到流水页核对并改正那一笔，'
            '确认是两笔独立业务再拆分份额后提交'
        ),
        status_code=409,
        detail={
            'mirror_transaction_id': hit.id,
            'mirror_trade_date': str(hit.trade_date),
            'mirror_quantity': str(conflict_qty),
            'mirror_notes': hit.notes or '',
        },
    )
