# -*- coding: utf-8 -*-
"""银行理财结清（#3407 / 设计 docs/working-notes/bank-wealth-valuation-design-2026-12-03.md §5）。

## 为什么需要它

一期银行理财只做了「买」：balance 品类 `quantity` 恒为 0、进不了卖出分支，
到期回款在系统里无处落账。本模块按持仓行结清，复用 D114「本金与收益分成两条
流水」的口径，但不复用逆回购端点（那个按标的 + 未回款批次结清，不涉持仓行）。

## 口径

- **两条流水**：`sell`（本金，amount=principal）+ `dividend`（收益，is_income=True，
  amount=gain，**可为负**——破净产品真实存在）；只写一条合并金额会让收益归因
  混进本金回收；
- **持仓收口**：`market_value_override = 0`、`ownership_status = 'cleared'`，
  走 `mark_position_cleared`（D117 同一条清仓路径，不删持仓行）；结清后自然退出
  总资产（`position_scope` 排除 cleared）；
- **幂等**：重复提交以「已结清」拒绝 400；同时给流水写确定性 `import_hash`
  （唯一约束兜底并发重复提交）。
"""

from datetime import date, datetime
from typing import Any, Dict, Optional

from loguru import logger

from app.core.constants import OwnershipStatus
from app.core.money import Money
from app.domains.positions.models import Position
from app.domains.positions.state import mark_position_cleared
from app.domains.transactions.dates import as_day
from app.domains.transactions.models import Transaction
from app.services.transaction.trading import TransactionService

#: 结清备注（删掉流水可撤销；备注让用户认得出这两行是一笔结清）
SETTLE_NOTE = '银行理财结清'


class SettleError(Exception):
    """结清被拒（业务错，不是系统错）。`status_code` 直接给到 HTTP 层。"""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _earliest_buy_day(db, position: Position) -> Optional[date]:
    """该持仓最早一笔买入/存入的归属日（确认日优先、交易日兜底）。"""
    rows = (
        db.query(Transaction.confirm_date, Transaction.trade_date)
        .filter(
            Transaction.position_id == position.id,
            Transaction.txn_type.in_(('buy', 'deposit')),
        )
        .all()
    )
    days = [as_day(confirm) or as_day(trade) for confirm, trade in rows]
    days = [d for d in days if d is not None]
    if days:
        return min(days)
    return as_day(getattr(position, 'confirm_date', None)) or as_day(getattr(position, 'trade_date', None))


def _as_settle_day(raw) -> date:
    if isinstance(raw, datetime):
        return raw.date()
    if isinstance(raw, date):
        return raw
    parsed = as_day(raw)
    if parsed is None:
        raise SettleError('结清日格式应为 YYYY-MM-DD')
    return parsed


def _yuan_to_cents_checked(raw, *, field: str, allow_zero: bool = True, allow_negative: bool = False) -> int:
    try:
        cents = Money.yuan_to_cents(raw if raw is not None else 0)
    except (TypeError, ValueError):
        raise SettleError(f'{field}必须是数字') from None
    if (cents < 0 and not allow_negative) or (not allow_zero and cents == 0):
        bound = '大于 0' if not allow_zero else '不能为负'
        raise SettleError(f'{field}{bound}')
    return cents


def settle_bank_wealth(
    db,
    *,
    family_id: int,
    position_id: int,
    settle_date,
    principal_yuan=None,
    gain_yuan=0,
) -> Dict[str, Any]:
    """按持仓行结清一笔银行理财，返回 `{...}`（金额为元）。

    校验失败一律抛 :class:`SettleError(400)`；视图层只做信封转换。
    """
    position = db.query(Position).filter(Position.id == position_id, Position.family_id == family_id).first()
    if position is None:
        raise SettleError('持仓不存在或无权访问', 404)
    if position.asset_type != 'bank_wealth':
        raise SettleError('仅银行理财支持结清登记')
    if position.ownership_status == OwnershipStatus.CLEARED.value:
        raise SettleError('这笔已结清，无需重复登记')

    day = _as_settle_day(settle_date)
    earliest = _earliest_buy_day(db, position)
    if earliest is not None and day < earliest:
        raise SettleError(f'结清日不能早于买入确认日（{earliest.isoformat()}）')

    current_cents = position.market_value_override
    if principal_yuan is None:
        principal_cents = int(current_cents) if current_cents is not None else 0
    else:
        principal_cents = _yuan_to_cents_checked(principal_yuan, field='回收本金', allow_zero=False)
    if principal_cents <= 0:
        raise SettleError('回收本金必须大于 0（当前未录入市值时请手动填写）')
    gain_cents = _yuan_to_cents_checked(gain_yuan, field='收益', allow_zero=True, allow_negative=True)

    common = {
        'family_id': family_id,
        'ledger_id': position.ledger_id,
        'position_id': position.id,
        'symbol': position.symbol,
        'position_name': position.name or position.symbol,
        'asset_type': position.asset_type,
        'account_name': position.account_name,
        'trade_date': datetime(day.year, day.month, day.day),
        'confirm_date': day,
        'status': 'success',
        'source': 'manual',
        'quantity': 0,
        'price': 0,
        'link_group_id': f'bank_wealth_settle:{position.id}',
    }
    principal_txn = TransactionService.create(
        db=db,
        txn_type='sell',
        amount=principal_cents,
        notes=f'{SETTLE_NOTE}（本金）',
        import_hash=f'bwsettle:{position.id}:principal',
        **common,
    )
    created = [principal_txn]
    if gain_cents != 0:
        gain_txn = TransactionService.create(
            db=db,
            txn_type='dividend',
            amount=gain_cents,
            is_income=True,
            notes=f'{SETTLE_NOTE}（{"收益" if gain_cents > 0 else "亏损"}）',
            import_hash=f'bwsettle:{position.id}:gain',
            **common,
        )
        created.append(gain_txn)

    position.market_value_override = 0
    position.value_override_at = datetime.now()
    mark_position_cleared(position, day)
    db.flush()

    before_cents = int(current_cents) if current_cents is not None else None
    diff_cents = principal_cents - before_cents if before_cents is not None else None
    logger.info(f'银行理财结清：position={position.id} 本金={principal_cents} 分 收益={gain_cents} 分 结清日={day}')
    return {
        'settled_amount': Money.cents_to_yuan(principal_cents),
        'gain_amount': Money.cents_to_yuan(gain_cents),
        'market_value_before': Money.cents_to_yuan(before_cents) if before_cents is not None else None,
        'diff_amount': Money.cents_to_yuan(diff_cents) if diff_cents is not None else None,
        'transaction_ids': [txn.id for txn in created],
        'position_id': position.id,
        'ownership_status': position.ownership_status,
    }


def settle_message(result: Dict[str, Any]) -> str:
    """结清成功后的提示语（含本金与收益，给用户一个可核对的数）。"""
    text = f'已登记结清：本金 ¥{result["settled_amount"]:.2f}'
    if result.get('gain_amount'):
        sign = '＋' if result['gain_amount'] > 0 else '−'
        text += f'，收益 {sign}¥{abs(result["gain_amount"]):.2f}'
    return text
