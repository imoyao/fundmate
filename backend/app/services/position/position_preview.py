# -*- coding: utf-8 -*-
"""持仓变更预演（只读，不落库）。

## 为什么是「真跑一遍再回滚」，而不是「另算一遍」

预览与提交各写一套算法，两者迟早分叉；分叉时用户看到 A、落库是 B，这比没有预览更糟，
而且极难被测出来（真实数据里才显形）。所以预演直接调用写路径的
:meth:`PositionService.dispatch_position_op`，读结果后 **整体 rollback** ——
一个口径，一个实现，没有第二份。

## 这条决定带来的三条硬约束

1. **全链不得有库外副作用**：``position_*_command`` 只读写 session，不联网、不写文件、
   不发通知（卖出的「回款自动申购」也是纯 session 写入）。若将来某条写路径引入外部调用，
   必须在此处显式豁免，否则预览会真的触发它。
2. **区间校验只查本地行情库**（``use_live_fallback=False``）：提交时允许联网兜底，
   预览不能——每次按键都去抓行情等于把输入框变成爬虫。本地无行情 = 不报错（与提交时
   「拿不到区间就放行」同向），避免预览给出假信心。
3. **所有数字在 rollback 之前转成纯数据**：回滚会让 ORM 实例 expire，之后再读属性会
   触发重新加载（此时行已不存在）或抛 ``DetachedInstanceError``。

## 返回的「有效 / 无效」而不是 HTTP 4xx

提交失败是错误，预览失败不是——用户正在输入，中间态必然不完整。
故业务校验失败一律 200 + ``valid: false`` + ``error``（文案与提交时**同一句**，
都来自同一个 ``ValueError``），前端把它渲染成预览条上的提示，而不是弹一条红色 toast。
"""

from __future__ import annotations

from typing import Optional

from loguru import logger
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.money import Money
from app.domains.positions.models import Position
from app.domains.transactions.models import Transaction
from app.services.performance.cashflow_layers import (
    _ACCOUNT_CASH_IN_TYPES,
    _ACCOUNT_CASH_OUT_TYPES,
)
from app.services.position.position_service import PositionService
from app.services.position.position_write_support import _resolve_family_id
from app.services.price.price_range_service import validate_trade_price_within_range


def _snapshot(position: Optional[Position]) -> Optional[dict]:
    """持仓 → 纯数据（**必须在 rollback 之前调用**，见模块 docstring 第 3 条）。"""
    if position is None:
        return None
    return {
        'id': position.id,
        'symbol': position.symbol,
        'name': position.name,
        'asset_type': position.asset_type,
        'quantity': Money.min_unit_to_shares(position.quantity),
        'avg_price': Money.price_units_to_yuan(position.avg_price),
        'ownership_status': position.ownership_status,
    }


def _txn_snapshot(txn: Transaction, op_type: str) -> dict:
    """一条流水 → 纯数据；`derived` 标记「不是本笔主操作，而是它带出来的腿」。

    典型：卖出清仓时若账户绑定了类现金产品，回款会被自动申购（一条 buy 腿）。
    不标出来的后果是 UI 只能靠「type 与 op_type 不一致」自己猜，猜错的形态就是
    「到账 ¥3,177.06」被写成「现金 0」——用户以为钱没到账。
    """
    return {
        'type': txn.txn_type,
        'derived': txn.txn_type not in _PRIMARY_TYPES.get(op_type, set()),
        'trade_date': txn.trade_date.date().isoformat() if txn.trade_date else None,
        'quantity': Money.min_unit_to_shares(txn.quantity),
        'price': Money.price_units_to_yuan(txn.price),
        'amount': Money.cents_to_yuan(txn.amount),
        'fee': Money.cents_to_yuan(txn.fee),
        'realized_pnl': Money.cents_to_yuan(txn.realized_pnl or 0),
    }


def _invalid(op_type: str, message: str) -> dict:
    return {
        'valid': False,
        'op_type': op_type,
        'error': message,
        'position': None,
        'cash': None,
        'realized_pnl': None,
        'transactions': [],
        'warnings': [],
    }


def _net_cash(txns: list[dict]) -> dict:
    """按**账户现金**视角汇总：入金类 +、出金类 −（口径直接复用 cashflow_layers 的集合）。

    同时给 `received` / `paid` 两个**毛额**，因为净额单独一个数会被派生腿抹平：
    卖出清仓 + 回款自动申购时净额 = 0，只显示净额等于告诉用户「钱没到账」，
    而事实是「到账 3,177.06，随后被自动申购成货基」。两笔相反方向的腿必须分开说。
    """
    received = sum(t['amount'] for t in txns if t['type'] in _ACCOUNT_CASH_IN_TYPES)
    paid = sum(t['amount'] for t in txns if t['type'] in _ACCOUNT_CASH_OUT_TYPES)
    fee = sum(t['fee'] for t in txns)
    net = round(received - paid - fee, 2)
    if net > 0:
        direction = 'in'
    elif net < 0:
        direction = 'out'
    else:
        direction = 'none'
    return {
        'net': net,
        'received': round(received, 2),
        'paid': round(paid, 2),
        'fee': round(fee, 2),
        'direction': direction,
    }


#: 会产生「已实现盈亏」的操作类型。买入 / 存入 / 拆分 / 取出只动成本与份额，
#: 对其求和恒为 0 —— 把 0 显示成「已实现 ¥0.00」是噪音，还不如不显示。
_REALIZED_OPS = {'sell', 'dividend', 'dividend_reinvest', 'bond_redeem'}

_PRIMARY_TYPES = {
    'buy': {'buy'},
    'deposit': {'deposit'},
    'sell': {'sell'},
    'withdraw': {'withdraw'},
    'dividend': {'dividend'},
    'dividend_reinvest': {'dividend', 'buy'},
    'split': {'split'},
    'bond_redeem': {'bond_redeem'},
}


def _warnings(before: Optional[dict], after: Optional[dict], txns: list[dict]) -> list[dict]:
    out: list[dict] = []
    if after is None or after['quantity'] == 0:
        if before and before['quantity'] > 0:
            out.append({'code': 'position_cleared', 'message': f'此笔将清空该持仓（{before["quantity"]} → 0）'})
    elif before is None:
        out.append({'code': 'position_created', 'message': '该标的暂无持仓，本次将新建一笔'})
    if len(txns) > 1:
        out.append({'code': 'multiple_legs', 'message': f'本次将生成 {len(txns)} 条流水'})
    derived = [t for t in txns if t.get('derived')]
    if derived:
        out.append(
            {
                'code': 'derived_legs',
                'message': f'另将生成 {len(derived)} 条派生流水（如卖出回款自动申购）',
            }
        )
    return out


class _PreviewInvalid(Exception):
    """业务校验失败：文案原样透传（与提交被拒时同一句 `ValueError`）。"""


#: 缺失一侧的持仓快照占位（让「新建 / 清仓」两端的字段拼装不必写三元分支）。
_EMPTY_SNAPSHOT: dict = {
    'id': None,
    'symbol': None,
    'name': None,
    'asset_type': None,
    'quantity': 0.0,
    'avg_price': None,
}


def _position_block(before: Optional[dict], after: Optional[dict]) -> dict:
    """变更前后的持仓对比（`cleared` / `created` 由空快照直接判定）。"""
    b = before or _EMPTY_SNAPSHOT
    a = after or _EMPTY_SNAPSHOT
    return {
        'id': a['id'] or b['id'],
        'symbol': a['symbol'] or b['symbol'],
        'name': a['name'] or b['name'],
        'asset_type': a['asset_type'] or b['asset_type'],
        'quantity_before': b['quantity'],
        'quantity_after': a['quantity'],
        'avg_price_before': b['avg_price'],
        'avg_price_after': a['avg_price'],
        'cleared': bool(before) and a['quantity'] == 0,
        'created': before is None and after is not None,
    }


def _run_write_path(
    db: Session, data: dict, op_type: str, before_row: Optional[Position]
) -> tuple[Optional[dict], list[dict]]:
    """真跑一遍写路径，返回 (变更后持仓快照, 本次新增流水快照)。

    **不 commit，只 flush**：调用方随后整体 rollback。清仓路径 dispatch 返回 ``None``
    （行保留、quantity=0），此时按 ``before_row.id`` 回读一次拿「之后」的形态。
    """
    max_txn_id = db.query(func.max(Transaction.id)).scalar() or 0
    try:
        position = PositionService.dispatch_position_op(db, data, op_type)
        db.flush()
        rows = db.query(Transaction).filter(Transaction.id > max_txn_id).order_by(Transaction.id.asc()).all()
    except ValueError as e:
        # 业务校验失败（超卖 / 持仓不存在 / 净值无效…）：与提交返回同一句文案
        db.rollback()
        raise _PreviewInvalid(str(e)) from e
    except IntegrityError:
        db.rollback()
        raise _PreviewInvalid('该笔交易已记录，请勿重复提交') from None
    except Exception:
        db.rollback()
        logger.exception('持仓预演失败')
        raise
    after_row = position or (db.get(Position, before_row.id) if before_row is not None else None)
    return _snapshot(after_row), [_txn_snapshot(r, op_type) for r in rows]


def preview_position_op(db: Session, data: dict, op_type: str) -> dict:
    """预演一次 ``create_position``：返回变更前后的持仓、现金流与已实现盈亏。

    入参与 ``create_position`` 完全同构（连同 ``family_id`` 已由视图注入），
    所以前端可以把「提交用的载荷」原样拿来做预览——少一份转换就少一处漂移。
    """
    family_id = _resolve_family_id(data)
    pid = data.get('position_id')

    # ── before 必须在 dispatch 之前取：持仓对象在同一个 identity map 里，
    #    dispatch 改的是同一个实例，晚一步读到的就是「之后」。
    before_row = db.query(Position).filter_by(id=pid, family_id=family_id).first() if pid else None
    before = _snapshot(before_row)

    # 区间校验先行：提交时它也在 dispatch 之前（views.create_position），顺序一致。
    # DB-only 兜底见模块 docstring 第 2 条。
    try:
        validate_trade_price_within_range(data, use_live_fallback=False)
    except ValueError as e:
        return _invalid(op_type, str(e))

    try:
        after, txns = _run_write_path(db, data, op_type, before_row)
    except _PreviewInvalid as e:
        return _invalid(op_type, str(e))

    # 到这里所有需要的数据都已转成纯数据，回滚不会影响返回值
    db.rollback()

    realized = round(sum(t['realized_pnl'] for t in txns), 2) if op_type in _REALIZED_OPS else None
    return {
        'valid': True,
        'op_type': op_type,
        'error': None,
        'position': _position_block(before, after),
        'cash': _net_cash(txns),
        'realized_pnl': realized,
        'transactions': txns,
        'warnings': _warnings(before, after, txns),
    }


def build_preview(db: Session, payload: dict, op_type: str) -> dict:
    """视图层入口：保留一层薄别名，便于将来对 ``op_type`` 做分流（如转换走另一条试算）。"""
    return preview_position_op(db, payload, op_type)


__all__: list[str] = ['preview_position_op', 'build_preview']
