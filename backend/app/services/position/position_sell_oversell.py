# -*- coding: utf-8 -*-
"""导入侧「卖出份额超过账面持仓」的落账口径（2026-12-14，账本 15 幽灵持仓的根因修复）。

## 症状

用户在持仓页看到「明明已经卖光的产品还在持有」，份额停在卖前的数。

## 根因链（三段，缺一不成立）

1. 理财通 / 支付宝这类账单**没有份额列**，份额由 `nav_fill` 按「金额 ÷ 净值」补齐，
   而净值取的是确认日之前最近一个交易日的官方值 —— 全仓赎回那一行的份额于是常常比
   「累计买入份额」多出一点（舍入 + 红利再投行落成 quantity=0）；
2. `prepare_sell` 的「份额不得超持有量」校验把它判成 `ValueError('持仓数量不足…')`；
3. `process_sell_or_withdraw_import` 捕获该错误后**降级成孤儿流水**（`position_id IS NULL`），
   而孤儿不参与任何持仓派生 —— 份额一点不减，持仓行原地不动。

真库 2026-12-14 实测：账本 15（腾讯理财通）一次历史导入留下 23 笔孤儿卖出，
其中 20 笔的卖出份额与持仓份额相差 < 1%（纯舍入），对应持仓全部停在卖前份额；
剩下 3 笔差额更大（漏记买入 / 红利再投未记份额），症状相同。

## 为什么这里可以清仓，而 `assert_recompute_keeps_position` 不许

那条闸门挡的是**重算 / 挂回**：那条路上没有任何新事实进入，「净额 ≤ 0」只是
「流水可能缺腿」的猜测，据此清仓等于拿猜测改一条可能正确的数据（2026-11-16 定调）。

本模块走的是另一条路：**账单里明确写着这笔卖出**，它是事实，不是派生。事实与账面
冲突时按「卖出已发生」处理 —— 持仓扣到 0 并清仓；差额写进流水 `extra`
（`oversold` / `full_redemption`，含账单份额 / 账面份额 / 差额）留痕，`realized_pnl`
只按**能扣掉的份额**结转，不拿超出的部分虚增收益。

## 两个方向，同一套落账

反推误差是双向的，两边都会留下「卖出已发生、持仓没清」：

| 方向 | 现象 | 口径 | `extra` 键 |
|---|---|---|---|
| 账单份额 **>** 账面 | `prepare_sell` 抛「持仓数量不足」→ 旧逻辑落孤儿 | 按账单份额落账 + 清仓 | `oversold` |
| 账单份额 **略 <** 账面 | 能扣、但留下零点几个百分点的「尘埃持仓」 | 份额**对齐到账面** + 清仓 | `full_redemption` |

第二行是真库 2026-12-14 实测出来的：账本 15 有 19 条「最后一笔是卖出、却还剩 0.003%~0.4%
份额」的 active 持仓（`#1105` 剩 25.68 份、`#1100` 剩 6.08 份），页面上依旧显示「持有」。
判据是 :func:`is_full_redemption`（残留 ≤ 0.5%），容差依据与反例见 `DUST_RATIO_DENOM`。

## 刻意不做的事

- **不改** `prepare_sell` / `apply_sell_to_position` 的校验：手工卖出表单仍拒绝超量
  （用户能看见自己填错了，且没有「账单说是事实」这层背书）；
- **不猜**差额从哪来（漏记买入 / 红利再投未记份额 / 净值舍入）：只留痕，不自动补腿 ——
  补腿会改写成本基准，那是「按流水重算」的职责，不属于落账；
- **不删持仓行**（#2343）：清仓一律 `mark_position_cleared`，锚点与成本基线原样留存。
"""

import json
from typing import Optional

from loguru import logger
from sqlalchemy.orm import Session

from app.core.constants import PositionSource
from app.core.money import Money
from app.domains.positions.models import Position
from app.domains.positions.state import mark_position_cleared
from app.domains.transactions.models import Transaction
from app.services.pnl.pnl_service import compute_sell_realized_cents
from app.services.position.position_write_support import (
    _fee_breakdown_kwargs,
    _get_asset_type,
    _resolve_family_id,
    _resolve_fund_name_by_code,
    _resolve_ledger_name_by_id,
)
from app.services.transaction.trading import TransactionService

#: 写进流水 ``extra`` 的键名：卖出份额**超出**账面（差额多半是漏记买入 / 红利再投未记份额）。
OVERSOLD_KEY = 'oversold'

#: 写进流水 ``extra`` 的键名：卖出份额**略小于**账面，按「全仓赎回」对齐到账面份额。
FULL_EXIT_KEY = 'full_redemption'

#: 「把份额卖掉」的两类流水。债券兑付（bond_redeem）刻意不算：它有自己的清仓语义与命令。
SELL_TYPES = frozenset({'sell', 'withdraw'})

#: 全仓判定容差（分母）：``残留 / 卖前 <= 1/200``（0.5%）即视为全仓赎回。
#:
#: 依据（真库 2026-12-14 实测，账本 15 + 13 共 21 条残留）：份额是「金额 ÷ 净值」反推的，
#: 净值取的是**确认日之前最近一个交易日**的官方值 —— 跨节假日、QDII T+2、净值四位小数
#: 截断都会让真实成交净值与它差一点，实测残留比例最大 0.400%；而真正的部分赎回差额比它
#: 大一个量级（同批数据里最小 2.68%）。取 0.5% 既盖住全仓的误差，又不碰真实的部分赎回。
DUST_RATIO_DENOM = 200


def is_full_redemption(qty_units: int, held_units: int) -> bool:
    """卖出份额是否「覆盖了账面份额的 99.5% 以上」（即视为全仓赎回，差额是反推误差）。

    只判「略少」这一侧：略多（超卖）由 :func:`sell_beyond_holding` 处理。两者合起来
    覆盖「份额反推误差」的两个方向，区别只在留痕键、以及是否把份额对齐到账面。
    """
    if held_units <= 0 or qty_units <= 0 or qty_units >= held_units:
        return False
    return (held_units - qty_units) * DUST_RATIO_DENOM <= held_units


def sell_beyond_holding(db: Session, data: dict, position: Position) -> Optional[Position]:
    """按账单份额落卖出流水，并把持仓扣到 0（清仓）。

    返回 ``None`` —— 与 `process_sell_or_withdraw` 的既有契约一致：``None`` 表示
    「卖出后该持仓已清仓」，**不是**「没归位」。调用方据此把它算作成功入库，
    而不是计进「孤立 N 笔」（旧实现正是拿孤儿承载这个结局，回执数字才凭空虚高）。

    前置条件：调用方已按身份键匹配到 ``position``，且账单份额 > 账面份额。
    """
    qty_units = Money.shares_to_min_unit(data.get('quantity') or 0)
    return _settle_full_exit(db, data, position, qty_units, OVERSOLD_KEY, 'sell_exceeds_holding')


def snap_full_redemption(db: Session, data: dict, position: Position) -> Optional[Position]:
    """把「份额差一点点没卖完」按全仓赎回处理：份额对齐到账面，持仓清仓。

    与 :func:`sell_beyond_holding` 同一套落账，只有两点不同：

    ① 流水份额取**账面份额**（账单反推的那份比账面少零点几个百分点，原样落账会留下一笔
       永远清不掉的「尘埃持仓」—— 账本 15 有 19 条这种残留，用户在页面上仍看到「持有」）；
    ② ``extra`` 的键是 :data:`FULL_EXIT_KEY`，差额符号与超卖相反。

    前置条件：调用方已按身份键匹配到 ``position``，且 :func:`is_full_redemption` 为真。
    """
    held_units = int(position.quantity or 0)
    return _settle_full_exit(db, data, position, held_units, FULL_EXIT_KEY, 'full_redemption_tolerance')


def _settle_full_exit(
    db: Session,
    data: dict,
    position: Position,
    qty_units: int,
    extra_key: str,
    reason: str,
) -> Optional[Position]:
    """落一笔「把持仓卖光」的卖出流水并清仓（超卖 / 尘埃两种口径共用）。"""
    price_units = Money.yuan_to_price_units(data.get('avg_price') or 0)
    fee_cents = Money.yuan_to_cents(data.get('fee', 0) or 0)
    held_units = int(position.quantity or 0)

    TransactionService.create(
        db=db,
        position_id=position.id,
        # symbol 以持仓为准（#2855）：请求体漏带时落 NULL 会让产品详情的「交易记录」看不见这笔卖出
        symbol=data.get('symbol') or position.symbol,
        txn_type=data.get('op_type') or 'sell',
        trade_date=data.get('trade_date'),
        confirm_date=data.get('confirm_date'),
        asset_type=_get_asset_type(data, fallback=position.asset_type),
        link_group_id=data.get('link_group_id'),
        quantity=qty_units,
        price=price_units,
        fee=fee_cents,
        **_fee_breakdown_kwargs(data),
        amount=_amount_cents(data, price_units, qty_units),
        # 只有扣得掉的份额才产生已实现盈亏：超出部分没有成本基准可结转，
        # 拿它去乘价差会凭空造出一笔收益（且这笔收益永远对不平账）。
        realized_pnl=compute_sell_realized_cents(
            price_units=price_units,
            avg_price_units=position.avg_price or 0,
            qty_units=min(qty_units, held_units),
            fee_cents=fee_cents,
        ),
        status='success',
        position_name=position.name or _resolve_fund_name_by_code(db, position.symbol),
        ledger_id=position.ledger_id,
        account_name=position.account_name or _resolve_ledger_name_by_id(db, position.ledger_id),
        notes=data.get('notes') or ('卖出' if (data.get('op_type') or 'sell') == 'sell' else '取出'),
        import_hash=data.get('import_hash'),
        family_id=_resolve_family_id(data),
        source=data.get('source') or PositionSource.MANUAL.value,
        extra=_exit_extra(data, extra_key, qty_units, held_units, reason),
    )
    # 清仓日取这笔卖出的确认日（业务事实），不传则退墙钟——与 mark_position_cleared 同口径。
    mark_position_cleared(position, data.get('confirm_date') or data.get('trade_date'))
    db.flush()
    logger.warning(
        '[SellExit] 卖出按全仓落账并清仓: position={} symbol={} reason={} 账单={} 账面={} 落账={}'
        '（差额多半是净值取错交易日 / 红利再投未记份额 / 漏记买入）',
        position.id,
        position.symbol,
        reason,
        Money.min_unit_to_shares(Money.shares_to_min_unit(data.get('quantity') or 0)),
        Money.min_unit_to_shares(held_units),
        Money.min_unit_to_shares(qty_units),
    )
    return None


def _amount_cents(data: dict, price_units: int, qty_units: int) -> int:
    """成交额：账单净额优先，缺失才按 价格 × 份额 兜底。

    赎回的真实到账金额是账单上唯一可靠的那个数（份额本来就是按金额 ÷ 净值反推的），
    有它就不能用「价格 × 份额」再算一遍 —— 那等于把舍入误差写进现金流。
    """
    net_amount = data.get('net_amount')
    if net_amount is not None:
        return Money.yuan_to_cents(abs(net_amount))
    return Money.multiply_price_quantity(price_units, qty_units)


def _exit_extra(data: dict, key: str, settled_units: int, held_units: int, reason: str) -> str:
    """把「这笔卖出按全仓落账」写进流水 ``extra``（不改 amount / quantity 等事实字段）。

    ``gap`` 一律是「账单份额 − 账面份额」：超卖为正、尘埃为负，看符号就知道是哪个方向。
    """
    statement_units = Money.shares_to_min_unit(data.get('quantity') or 0)
    payload = {}
    raw = data.get('extra')
    if raw:
        try:
            payload = json.loads(raw) if isinstance(raw, str) else dict(raw)
        except (TypeError, ValueError):
            payload = {}
    payload[key] = {
        'statement_quantity': Money.min_unit_to_shares(statement_units),
        'book_quantity': Money.min_unit_to_shares(held_units),
        'settled_quantity': Money.min_unit_to_shares(settled_units),
        'gap': Money.min_unit_to_shares(statement_units - held_units),
        'reason': reason,
    }
    return json.dumps(payload, ensure_ascii=False)


def recompute_after_attach(db: Session, position_id: int, attached_ids=None) -> bool:
    """孤儿流水挂回持仓后的份额对齐：**这次挂回的流水里有卖出**时允许按事实清仓。

    夜间回填（``orphan_backfill_job``）与存量修复工具（``tools/attach_orphan_sells``）
    共用这一个入口，取代原来的 ``recompute_if_safe``。

    闸门 ``assert_recompute_keeps_position`` 挡的是「拿流水猜清仓」：账上有份额、流水净额
    却 ≤ 0，多半是漏记了买入。这条保护对**重算**成立，对「刚把一笔卖出挂上来」不成立——
    那笔卖出的存在本身就是「为什么份额没减」的答案：它一直没归属到持仓，所以从来没扣过。
    判据因此收窄到「本次挂回的流水集合里有卖出 / 取出」，而不是「持仓历史上有过卖出」：
    后者几乎恒真（净额 ≤ 0 必然由卖出造成），等于把闸门整个拆掉。

    ``attached_ids`` 缺省（None）时退化为「持仓名下是否有卖出流水」——只给不区分挂回
    批次的调用方用，宁可少清仓也不扩大闸门例外。

    返回 True = 已重算（可能已清仓）；False = 持仓不存在。闸门拒绝且挂回集合里没有卖出时
    照旧抛 ``ValueError``，由调用方记进 errors（无人值守路径不许静默吞掉）。
    """
    from app.services.position.position_recompute_entry import (  # noqa: PLC0415  避免与 position_service 成环
        assert_recompute_keeps_position,
        recompute_with_audit,
    )

    pos = db.query(Position).filter_by(id=position_id).first()
    if pos is None:
        return False
    allow_clear = False
    try:
        assert_recompute_keeps_position(db, pos)
    except ValueError:
        if not _has_sell_flow(db, position_id, attached_ids):
            raise
        allow_clear = True
        logger.warning(
            '[SellOversold] 挂回的卖出把份额吃光，按事实清仓: position={} symbol={}（流水缺腿请另行核对）',
            pos.id,
            pos.symbol,
        )
    recompute_with_audit(
        db,
        pos.family_id,
        position_id,
        reason='挂回卖出流水后按事实对齐份额（允许清仓）' if allow_clear else '挂回流水后自动重算份额',
        allow_clear=allow_clear,
    )
    return True


def _has_sell_flow(db: Session, position_id: int, attached_ids=None) -> bool:
    """挂回的流水里（或持仓名下）是否有卖出 / 取出（判据见 :func:`recompute_after_attach`）。"""
    query = db.query(Transaction.id).filter(
        Transaction.position_id == position_id,
        Transaction.txn_type.in_(tuple(SELL_TYPES)),
    )
    if attached_ids is not None:
        query = query.filter(Transaction.id.in_(list(attached_ids)))
    return query.first() is not None


__all__ = [
    'DUST_RATIO_DENOM',
    'FULL_EXIT_KEY',
    'OVERSOLD_KEY',
    'SELL_TYPES',
    'is_full_redemption',
    'recompute_after_attach',
    'sell_beyond_holding',
    'snap_full_redemption',
]
