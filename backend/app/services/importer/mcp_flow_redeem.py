# -*- coding: utf-8 -*-
"""MCP 流水里的可转债到期/强赎兑付折叠（上游把一笔兑付拆成两条「卖出」）。

真机样本（2026-12-15 账本 34 上游）：

- 份额腿：``opName=卖出, entryCount=110, entryPrice=0, entryMoney=0``（份额被注销）
- 现金腿：``opName=卖出, entryCount=0, entryPrice=0, entryMoney=12430``（到账金额）

两条都是「卖出」，但语义是**一笔债券兑付**：本地业务类型 ``bond_redeem`` 自带
「按数量扣份额 + 按到账净额记现金」（见 ``position_bond_command``）。若两条各自
成行，份额腿会以零价卖出把持仓清掉并把已实现盈亏记成 -成本，现金腿则因
「零份额成交」被拦成错误行（账本 34 的 3 条兑付错误就是这么来的）。

本模块只做**原始行级别的配对折叠**：同标的同日的 1 条现金腿 + ≥1 条份额腿合成
一条 ``债券兑付`` 行（数量取份额腿之和、金额取现金腿、单价按 金额÷数量 反算），
份额腿不再单独成行。配不上对的行原样保留（可能是转股等零价动作，不猜）。
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Dict, List, Tuple

#: 合成行的操作名（不是上游原始 opName；在 ``mcp_flow.STOCK_OP_MAP`` 里登记映射）
REDEEM_OP_NAME = '债券兑付'

_SELL = '卖出'


def _dec(value: Any) -> Decimal:
    """上游数值是字符串，偶有空串 / 占位符 ⇒ 0（与 ``mcp_flow._dec`` 同口径）。"""
    text = str(value or '').strip().replace(',', '')
    if not text or text in ('-', '--', '/', '—', 'nan', 'None'):
        return Decimal('0')
    try:
        return Decimal(text)
    except (InvalidOperation, ValueError):
        return Decimal('0')


def _is_sell(raw: Dict[str, Any]) -> bool:
    return str(raw.get('opName') or '').strip() == _SELL


def _is_cash_leg(raw: Dict[str, Any]) -> bool:
    """只有金额、没有数量与单价（兑付到账腿）。"""
    return (
        _is_sell(raw)
        and _dec(raw.get('entryCount')) <= 0
        and _dec(raw.get('entryPrice')) <= 0
        and _dec(raw.get('entryMoney')) > 0
    )


def _is_share_cancel_leg(raw: Dict[str, Any]) -> bool:
    """只有份额、没有金额与单价（兑付份额注销腿）。"""
    return (
        _is_sell(raw)
        and _dec(raw.get('entryCount')) > 0
        and _dec(raw.get('entryPrice')) <= 0
        and _dec(raw.get('entryMoney')) <= 0
    )


def fold_bond_redemptions(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """把同标的同日的「兑付份额腿 + 到账现金腿」折叠为一条 ``债券兑付`` 行。

    仅当**恰好一条**现金腿且至少一条份额腿时折叠；多现金腿 / 无份额腿一律不动，
    宁可不折也不制造假兑付。返回新列表（不修改入参行）。
    """
    groups: Dict[Tuple[str, str], List[int]] = {}
    for idx, raw in enumerate(rows):
        if not (_is_cash_leg(raw) or _is_share_cancel_leg(raw)):
            continue
        day = str(raw.get('entryDate') or '').strip()
        code = str(raw.get('stockCode') or '').strip()
        if day and code:
            groups.setdefault((day, code), []).append(idx)

    result = list(rows)
    drop: set[int] = set()
    for indices in groups.values():
        cash = [i for i in indices if _is_cash_leg(rows[i])]
        shares = [i for i in indices if _is_share_cancel_leg(rows[i])]
        if len(cash) != 1 or not shares:
            continue
        qty = sum((_dec(rows[i].get('entryCount')) for i in shares), Decimal('0'))
        amount = _dec(rows[cash[0]].get('entryMoney'))
        if qty <= 0 or amount <= 0:
            continue
        merged = dict(rows[cash[0]])
        merged['opName'] = REDEEM_OP_NAME
        merged['entryCount'] = str(qty)
        merged['entryPrice'] = str((amount / qty).quantize(Decimal('0.0001'), rounding=ROUND_HALF_UP))
        merged['entryMoney'] = str(amount)
        result[cash[0]] = merged
        drop.update(shares)

    return [row for idx, row in enumerate(result) if idx not in drop]


__all__ = ['REDEEM_OP_NAME', 'fold_bond_redemptions']
