# -*- coding: utf-8 -*-
"""导入侧卖出 / 取出的落账入口（#3004 从 ``position_orphan_flows`` 拆出）。

## 为什么单独一个模块

两件事让这段必须单独成文件：

1. ``position_orphan_flows.py`` 已贴着 services 体量闸门（``scripts/guard_service_size.py``）
   的基线；
2. 这段的返回值语义与同文件里的分红/送转**不同**——卖出要区分「清仓」与「没归位」，
   混在「孤儿流水」文件里最容易被误用成 ``position is None``（那正是旧 bug）。

## 返回值

:class:`SellOutcome`：``position is None`` 有两种含义，导入回执**必须分开**——

- ``is_orphan=False`` → 卖出成功且已清仓（#2343：行保留 + ``cleared``，持仓字段返回 None）；
- ``is_orphan=True``  → 没匹配到持仓，落的是孤儿流水（``position_id=NULL``）。

旧实现让调用方用 ``if result is None: orphan_count += 1`` 判定，于是「整只卖光」被记成
「没归位」——导入回执里的「孤立 N 笔」凭空虚高，用户以为卖出没挂上持仓。
"""

from datetime import datetime
from typing import NamedTuple, Optional

from loguru import logger
from sqlalchemy.orm import Session

from app.core.money import Money
from app.domains.positions.models import Position
from app.services.position.position_buy_command import _BALANCE_ONLY_ASSET_TYPES
from app.services.position.position_orphan_flows import (
    _create_cash_transfer_transaction,
    _create_orphan_transaction,
)
from app.services.position.position_sell_oversell import (
    is_full_redemption,
    sell_beyond_holding,
    snap_full_redemption,
)
from app.services.position.position_write_support import (
    _find_position_by_identity,
    _get_asset_type,
    _resolve_family_id,
)


class SellOutcome(NamedTuple):
    """卖出/取出的落账结果（与 ``BondRedeemOutcome`` 同构）。"""

    position: Optional[Position]
    is_orphan: bool


def process_sell_or_withdraw_import(db: Session, data: dict) -> SellOutcome:
    """导出侧卖出/取出：优先关联持仓，找不到（或数量不足）才落孤儿流水。"""
    from app.services.position.position_service import (
        PositionService,  # noqa: PLC0415  循环依赖：核心卖出命令仍在主模块
    )

    asset_type = _get_asset_type(data)
    if asset_type in ('money_fund', 'reverse_repo'):
        # 货基/逆回购卖出走现金转移流水（不建仓），沿用原有「未归位」口径，
        # 与「清仓误计」区分开——那是两个不同语义。
        _create_cash_transfer_transaction(db, data, 'sell')
        return SellOutcome(position=None, is_orphan=True)

    if asset_type in _BALANCE_ONLY_ASSET_TYPES:
        # balance-only 品类（投顾组合 #3647 / 银行理财）没有份额，通用卖出路径
        # 按份额扣必然撞「持仓数量不足」转孤儿流水 → 买入侧已加的
        # market_value_override 没人扣，账面市值虚高。改按金额扣减市值。
        return _process_balance_sell(db, data)

    symbol = data.get('symbol', '')
    qty = data.get('quantity', 0)
    price = data.get('avg_price', 0)
    name = (data.get('name') or data.get('position_name') or '').strip()

    # 尝试查找现有持仓（家庭维度）——身份键 (ledger_id, symbol)，无代码时才按
    # (ledger_id, name) 兜底（#1920 + #2372：账户 ID 收敛范围，名称不做跨账户键）
    existing = None
    if symbol:
        existing = _find_position_by_identity(db, data, symbol=symbol)
    if existing is None and name:
        # **symbol 缺失时的兜底关联**（#1920）
        # 券商交割单里「证券名称」常有而「证券代码」为空（实测真实库 1348/2051 笔
        # 无 symbol）。此前只按 symbol 匹配 ⇒ 必然查不到持仓 ⇒ 卖出退化成孤儿流水
        # ⇒ `realized_pnl` 无从计算而**静默丢 0**（真实库 649 笔卖出如此）。
        # 名称 + 账户 ID 在单个账户内足以唯一定位持仓，退化风险远低于丢成本基准。
        existing = _find_position_by_identity(db, data, name=name, active_only=True)
        if existing is not None:
            logger.info(
                '卖出/取出按名称兜底关联到持仓：symbol=%r name=%r ledger_id=%r → position_id=%s',
                symbol,
                name,
                data.get('ledger_id'),
                existing.id,
            )

    if existing:
        # 全仓赎回的「尘埃」：账单反推的份额比账面少零点几个百分点时，原路径会**扣得动**
        # （不抛错），于是留下一笔永远清不掉的残留，页面上仍显示「持有」。判据与容差依据见
        # `position_sell_oversell.is_full_redemption`；这里必须先判，不能等 prepare_sell 抛错。
        if is_full_redemption(Money.shares_to_min_unit(qty or 0), int(existing.quantity or 0)):
            return SellOutcome(position=snap_full_redemption(db, data, existing), is_orphan=False)
        try:
            position = PositionService.process_sell_or_withdraw(
                db,
                {
                    'position_id': existing.id,
                    'quantity': qty,
                    'avg_price': price,
                    'trade_date': data.get('trade_date'),
                    'confirm_date': data.get('confirm_date'),
                    'op_type': data.get('op_type', 'sell'),
                    'fee': data.get('fee', 0.0),
                    'notes': data.get('notes', ''),
                    'import_hash': data.get('import_hash'),
                    # 来源透传（#1232 决策 11）：内层字典此前漏了 source，普通卖出导入的
                    # 流水一律落成 manual（跨来源判重/来源筛选随之失真）
                    'source': data.get('source') or '',
                    'family_id': _resolve_family_id(data),
                },
                skip_lot_check=True,
            )
            # 返回 None 只代表「整只卖光已清仓」（#2343），不是没归位。
            return SellOutcome(position=position, is_orphan=False)
        except ValueError as e:
            if '持仓数量不足' not in str(e):
                raise
            # 账面份额不足以覆盖这笔卖出：**仍然按账单份额落账并清仓**，不再降级成孤儿。
            # 孤儿不参与任何持仓派生 ⇒ 份额一点不减 ⇒ 页面永远显示「还持有」。
            # 判据与留痕见 `position_sell_oversell`（含「为什么这里可以清仓」）。
            return SellOutcome(position=sell_beyond_holding(db, data, existing), is_orphan=False)

    # 没有匹配到持仓才创建孤儿流水
    _create_orphan_transaction(
        db,
        data,
        txn_type=data.get('op_type', 'sell'),
        quantity=qty,
        price=price,
        amount=0,  # 自动计算
        notes=data.get('notes') or ('卖出' if data.get('op_type') == 'sell' else '取出'),
    )
    return SellOutcome(position=None, is_orphan=True)


def _process_balance_sell(db: Session, data: dict) -> SellOutcome:
    """balance-only 品类（投顾组合 / 银行理财）的导入卖出：按金额扣减市值。

    balance 持仓份额恒 0（``_BALANCE_ONLY_ASSET_TYPES`` 的共同点是拿不到公开净值，
    落成 nav 模式市值恒 0，见 position_buy_command 模块注释），通用卖出路径按
    份额扣必然撞「持仓数量不足」转孤儿流水——买入侧往 ``market_value_override``
    加的钱没人扣，账面市值虚高（#3647 实测场景：理财通组合买卖对录）。

    口径：卖出金额直接从 ``market_value_override`` 扣（地板 0，不留负市值）；
    成本基准不动——balance 持仓的盈亏由流水口径计算（summary_service 已按
    balance 特判），扣成本会把盈亏算成双份。市值扣到 0 也不清仓：结清语义
    （含审计 action）属银行理财二期范畴，这里只做「钱出去了」这一件事。

    没匹配到持仓时与通用路径一致落孤儿流水（entry_status='orphan'）。
    """
    symbol = data.get('symbol', '')
    name = (data.get('name') or data.get('position_name') or '').strip()

    existing = None
    if symbol:
        existing = _find_position_by_identity(db, data, symbol=symbol)
    if existing is None and name:
        # 与通用路径同款兜底：balance 品类导入行同样可能只带名称（#1920 口径）
        existing = _find_position_by_identity(db, data, name=name, active_only=True)

    if existing is None:
        _create_orphan_transaction(
            db,
            data,
            txn_type=data.get('op_type', 'sell'),
            quantity=0,
            price=0,
            amount=abs(data.get('net_amount') or data.get('amount') or 0),
            notes=data.get('notes') or ('卖出' if data.get('op_type') == 'sell' else '取出'),
        )
        return SellOutcome(position=None, is_orphan=True)

    from app.services.transaction.trading import TransactionService  # noqa: PLC0415  与通用路径同款延迟导入

    # 金额口径：`_build_import_data` 不带 `amount` 键，卖出金额在 `net_amount`
    # （record.net_amount 缺省回退 record.amount，见 orchestrator_parse 侧赋值）
    amount = data.get('net_amount') or data.get('amount') or 0
    amount_cents = Money.yuan_to_cents(abs(amount))
    existing.market_value_override = max(0, (existing.market_value_override or 0) - amount_cents)
    existing.value_override_at = datetime.now()
    TransactionService.create(
        db=db,
        position_id=existing.id,
        symbol=existing.symbol,
        txn_type=data.get('op_type', 'sell'),
        trade_date=data.get('trade_date'),
        confirm_date=data.get('confirm_date'),
        asset_type=_get_asset_type(data),
        quantity=0,
        price=0,
        fee=Money.yuan_to_cents(data.get('fee', 0) or 0),
        amount=amount_cents,
        ledger_id=data.get('ledger_id'),
        status='success',
        position_name=data.get('name', ''),
        account_name=data.get('account_name', ''),
        notes=data.get('notes') or ('卖出' if data.get('op_type') == 'sell' else '取出'),
        import_hash=data.get('import_hash'),
        family_id=_resolve_family_id(data),
    )
    return SellOutcome(position=existing, is_orphan=False)


def process_orphan_sell_or_withdraw(db: Session, data: dict) -> Optional[Position]:
    """旧契约（返回持仓，清仓 / 孤儿均为 None）；新代码请用 :func:`process_sell_or_withdraw_import`。"""
    return process_sell_or_withdraw_import(db, data).position
