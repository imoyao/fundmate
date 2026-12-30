# -*- coding: utf-8 -*-
"""分红记账的「买入证据」守卫（对账中心「补交易流水」提示的判据来源）。

## 背景（021180，2026-12-18 真库实测）

持仓只手工录入了份额（无买入流水），自动分红 job 按 400 天回看窗口抓到历史
除息事件，用「当前持仓份额」补记了 2025-11-28 / 2026-06-12 / 2026-09-22
三笔分红——全部早于唯一的买入（2026-10-13，流水 id 2996 于 2026-10-15 才落库）。
用户根本没在那些日期持有，金额还是按今天的份额算的，两头都错。

根因：``held_shares_on`` 对「完全没有份额证据」返回 None（保守地沿用持仓现状），
调用方据此回退到 ``position.quantity``，于是无流水的持仓也能记历史分红。

## 判据（宁可漏记不可记错）

- 必须存在至少一条**带份额的买入流水**（buy / deposit，quantity>0）；
  只有卖出流水说明不了「什么时候买的」，同样不记（用户明确要求）。
- 有买入流水后，份额仍取**除息日的净额**（``held_shares_on``），不是今天的值。
- 任何一条不满足 → 返回 None，调用方跳过；同时进对账中心的补流水提示清单。

## 与 ``held_shares_on`` 的关系

本模块是**策略层**（该不该记），后者是**事实层**（当天有多少份额）。
事实层保持既有三态语义与单测不动，策略层只新增，避免把已冻结的守卫
（``guard_service_size`` 基线 132 行）撑破。
"""

from datetime import date
from typing import Optional

from app.domains.transactions.models import Transaction
from app.services.sync.dividend_holding_guard import held_shares_on

#: 能证明「何时买入」的流水类型。只认带份额的买入/转入；
#: 卖出（哪怕有份额）不能反推建仓日——这是用户的明确口径。
BUY_EVIDENCE_TYPES = ('buy', 'deposit')


def has_buy_flow(db, position) -> bool:
    """该持仓行是否已有带份额的买入流水。

    只按 ``position_id`` 判定：分红是按持仓行逐户记的（见 ``_events_to_records``），
    买入证据也必须是同一行的。跨行按 symbol 凑数会把 A 账户的建仓日安到 B 账户上。
    无主键（单测桩 / 未 flush）返回 False —— 保守不记。
    """
    position_id = getattr(position, 'id', None)
    if position_id is None:
        return False
    return (
        db.query(Transaction.id)
        .filter(
            Transaction.position_id == position_id,
            Transaction.txn_type.in_(BUY_EVIDENCE_TYPES),
            Transaction.quantity > 0,
        )
        .first()
        is not None
    )


def dividend_shares_on(db, position, day: date) -> Optional[int]:
    """可据以记分红的除息日份额（最小单位）；None = 不记。

    先过买入证据闸门，再取除息日净额。两个条件缺一不可：
    - 无买入流水 → None（提示补流水，不记）；
    - 有买入但当天未持有（含买入晚于除息日 / 已清仓）→ 0（不记）；
    - 有买入且当天持有 → 净份额。

    ``held_shares_on`` 的 None（金额型买入、无份额证据）在此**不再回退到
    position.quantity**：用户口径是「宁可漏记不可记错」，按今天份额算历史分红
    正是 021180 的成因。
    """
    if not has_buy_flow(db, position):
        return None
    return held_shares_on(db, position, day)


__all__ = ['BUY_EVIDENCE_TYPES', 'has_buy_flow', 'dividend_shares_on']
