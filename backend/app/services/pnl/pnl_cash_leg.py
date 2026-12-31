# -*- coding: utf-8 -*-
"""收益日历的「现金腿」：`net_worth` 的现金余额（D98，源 #3039 / `net-worth-caliber.md`）。

## 为什么单起一个叶子模块

`pnl_calendar.py` 的体量被 `scripts/guard_service_size.py` 冻结（lines / max_func /
max_cc 只减不增），现金腿的取数与 as-of 回放挤进去必判红。本文件是**新增叶子**：
只依赖 models 与 core 常量，**不** import `pnl_calendar`（依赖方向单向，后者 import 本模块）。

## 口径（一句话：同一笔钱在同一时刻只能有一个落点）

1. 现金**余额**是存量，只存在于**现金账本自己名下**的 `Asset(major_category='cash')`
   行；按作用域（家庭 / 账户 / 组合成员账本）过滤这些行的 `ledger_id`。
2. **禁止展开 `Ledger.linked_cash_ledger_id`**：它是展示 / 导航语义（「点进证券账户
   能顺带看关联银行余额」），实测有 8 个账本指向同一个现金账本，展开即同一笔钱进
   8 次（`net-worth-caliber.md` §3.2 的核心禁令）。
3. `Asset.amount` 只有**当前值**，没有时间序列。某日余额由 `asset_value_events`
   倒推（与 `asset_value_event_service.value_asof` 同一公式）：

       balance(d) = amount − Σ(delta | effective_date > d)

    可信下界（**从录入日起分母才成立**）：`start_date` 优先；未填时取该行的
   `created_at` 日期。这一处**刻意与 D100「不回落 created_at」不同**，理由要说清：
   D100 管的是**估值型**静态资产（房产的 `created_at` 不代表买入日，拿它当锚点是
   编时点）；而现金行是一笔**余额快照**（用户录的「此刻有多少钱」），`created_at`
   正是「用户声明该余额」的那一刻 —— 它是**保守下界**（绝不声称更早的日期可知），
   不是把今天的状态贴到过去。少了它，前端尚无 `start_date` 录入字段 ⇒ 收益率永远
   出不来（阶段 A 的「从录入日起分母成立」也就无法成立）。
4. **缺数据不是 0**：家庭一条 `Asset(cash)` 都没有 ⇒ 每日余额不可知（`None`），
   调用方据此让 `rate` / `range_rate` 保持 `None`（**不造分母** —— 拿持仓市值当分母
   正是 #3039 那个「卖出后净资产暴跌」的根子）。
"""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from typing import Dict, Iterable, List, Optional, Set

from sqlalchemy.orm import Session

from app.core.asset_types import MAJOR_CATEGORY_CASH
from app.domains.assets.models import Asset, AssetValueEvent

#: 缺现金数据的两种成因（与前端占位文案一一对应，且要能区分「补数据」还是「补起账日」）
REASON_NO_CASH_ROWS = 'no_cash_data'
REASON_BEFORE_START = 'cash_before_start'
#: 前一日没有可用的净资产（无持仓 / 净资产为 0）
REASON_NO_BASE = 'no_base'
#: 前一日有持仓但取不到价（#2733 C 的 NULL 直通）
REASON_NO_NET_WORTH = 'no_net_worth'


def scope_ledger_ids(db: Session, family_id: int, ledger_id=None, portfolio_id=None) -> Optional[Set[int]]:
    """作用域下的账本 id 集合；`None` = 家庭级（不按账本裁剪）。

    组合成员集合走唯一出口 `services.scope.member_ledger_ids`（含存在性 / 归属校验），
    不在这里另写一份 `Ledger.portfolio_id` 查询。
    """
    if ledger_id is not None:
        return {ledger_id}
    if portfolio_id is not None:
        from app.services.common.scope import member_ledger_ids

        return member_ledger_ids(db, family_id, portfolio_id)
    return None


def _cash_rows(db: Session, family_id: int, ledger_ids: Optional[Set[int]]) -> List[tuple]:
    """作用域内的现金行（只投影 `id / amount / start_date / created_at / ledger_id`，不建实体）。"""
    query = db.query(Asset.id, Asset.amount, Asset.start_date, Asset.created_at, Asset.ledger_id).filter(
        Asset.family_id == family_id,
        Asset.major_category == MAJOR_CATEGORY_CASH,
        Asset.status == 'active',
    )
    if ledger_ids is not None:
        if not ledger_ids:
            return []
        query = query.filter(Asset.ledger_id.in_(sorted(ledger_ids)))
    return query.all()


def _events_by_asset(db: Session, asset_ids) -> Dict[int, Dict[dt.date, int]]:
    """每个现金资产的事件按业务日聚合成 `{asset_id: {date: Σdelta}}`（一次查询）。"""
    ids = sorted(asset_ids)
    if not ids:
        return {}
    rows = (
        db.query(AssetValueEvent.asset_id, AssetValueEvent.effective_date, AssetValueEvent.delta)
        .filter(AssetValueEvent.asset_id.in_(ids))
        .all()
    )
    grouped: Dict[int, Dict[dt.date, int]] = defaultdict(lambda: defaultdict(int))
    for asset_id, eff_date, delta in rows:
        grouped[asset_id][eff_date] += int(delta or 0)
    return grouped


class CashLeg:
    """某作用域的现金腿：逐日余额 + 不可知成因（`None` 表示不可知）。"""

    __slots__ = ('balances', 'reasons', 'has_rows')

    def __init__(self, balances: Dict[dt.date, Optional[int]], reasons: Dict[dt.date, Optional[str]], has_rows: bool):
        self.balances = balances
        self.reasons = reasons
        self.has_rows = has_rows

    def balance(self, day: dt.date) -> Optional[int]:
        return self.balances.get(day)

    def reason(self, day: Optional[dt.date]) -> Optional[str]:
        return None if day is None else self.reasons.get(day)


def _days(start: dt.date, end: dt.date) -> List[dt.date]:
    out: List[dt.date] = []
    day = start
    while day <= end:
        out.append(day)
        day += dt.timedelta(days=1)
    return out


def empty_leg(days: Iterable[dt.date], reason: str) -> CashLeg:
    """整段不可知的现金腿（家庭没有现金行 / 作用域没有账本成员）。"""
    day_list = list(days)
    return CashLeg({d: None for d in day_list}, {d: reason for d in day_list}, False)


def cash_leg_for_scope(
    db: Session,
    family_id: int,
    ledger_id=None,
    portfolio_id=None,
    start: Optional[dt.date] = None,
    end: Optional[dt.date] = None,
) -> CashLeg:
    """`[start, end]` 每日现金余额（分）；`None` = 该日现金**不可知**。

    三条判据（缺一即该日不可知，**不拿 0 冒充**）：

    1. **家庭一条现金行都没有** ⇒ 整段不可知（`REASON_NO_CASH_ROWS`）。这是
       「现金数据缺失期间不造分母」的上位判据 —— 只在**家庭层面**判：有现金数据时
       某个账户自己没有现金行是「该账户没有现金」（记 0），不是「数据缺失」，否则
       `Σ账户桶 ≡ 家庭桶` 这条恒等式会被 NULL 破坏。
    2. **作用域内任一现金行 `start_date` 为空、或 `d < start_date`** ⇒ 该日不可知
       （`REASON_BEFORE_START`，D100：起账日缺失即历史不可回溯，不回落 `created_at`）。
    3. 否则 `Σ(amount − Σ(delta | effective_date > d))`。
    """
    days = _days(start, end) if (start is not None and end is not None and start <= end) else []
    if not days:
        return CashLeg({}, {}, False)

    family_rows = _cash_rows(db, family_id, None)
    if not family_rows:
        return empty_leg(days, REASON_NO_CASH_ROWS)

    rows = _cash_rows(db, family_id, scope_ledger_ids(db, family_id, ledger_id, portfolio_id))
    if not rows:
        # 家庭有现金数据，但该作用域（账户 / 组合成员）一条都没有 ⇒ 该作用域现金为 0
        return CashLeg({d: 0 for d in days}, {d: None for d in days}, True)

    events = _events_by_asset(db, [r[0] for r in rows])
    balances, reasons = _replay(rows, events, days, end)
    return CashLeg(balances, reasons, True)


def _replay(rows, events, days: List[dt.date], end: dt.date):
    """逐行倒推 as-of 余额（`余额(d) = amount − Σ(delta | effective_date > d)`）。

    区间之后的变动先从当前值里倒推掉，再逐日向前回放。任一行在 d 之前没有
    可信下界（`start_date` 未填且无 `created_at`）⇒ 该日整体标记不可知
    （`balances[d] = None`），**不拿其它行的余额冒充总额**。
    """
    balances: Dict[dt.date, Optional[int]] = {d: 0 for d in days}
    reasons: Dict[dt.date, Optional[str]] = {d: None for d in days}
    for asset_id, amount, start_date, created_at, _lid in rows:
        amount = int(amount or 0)
        by_date = events.get(asset_id, {})
        anchor = start_date or (created_at.date() if created_at is not None else None)
        running = sum(delta for eff, delta in by_date.items() if eff > end)
        for d in reversed(days):
            if anchor is None or d < anchor:
                reasons[d] = REASON_BEFORE_START
                balances[d] = None
                continue
            if balances[d] is not None:
                balances[d] += amount - running
            running += by_date.get(d, 0)
    return balances, reasons


def apply_day_net_worth(
    market_value_cents: int,
    day_valued_count: int,
    state_code: str,
    cash_leg: Optional['CashLeg'],
    day: dt.date,
) -> Optional[int]:
    """某日的 `net_worth`（分）= `Σ持仓市值 + 现金余额`（D98：**不再 `+ Σrealized`**）。

    - `day_valued_count == 0 and state_code != 'no_position'`（有持仓但一笔价都取不到，
      #2733 C）：持仓侧是「不知道」⇒ 有现金时**不为 None**（只给现金腿），无现金时
      维持 NULL（缺数据绝不画成 0）。
    - 其余 = `持仓市值 + 现金（不可知时按 0，net_worth 照出）`；现金不可知只堵
      **收益率的分母**（见 `rate_blocked`），不堵净值本身。
    """
    cash = (cash_leg.balance(day) if cash_leg is not None else None) or 0
    if day_valued_count == 0 and state_code != 'no_position':
        return cash if cash > 0 else None
    return market_value_cents + cash


def rate_blocked(cash_leg: Optional['CashLeg'], day: dt.date) -> bool:
    """该日的现金腿是否「不可知」⇒ `rate` / `range_rate` 必须回 None（不造分母）。

    D98 ⑤：现金行不存在 / 该日早于 `start_date` 时，分母缺一块，算出来的百分比
    看起来正常却是错的（#3039 的 2021 +1,971.41% 正是这么来的）。
    """
    return cash_leg is not None and cash_leg.balance(day) is None


def rate_reason_for(
    prev_net_worth: Optional[int],
    cash_leg: Optional['CashLeg'],
    prev_day: Optional[dt.date],
) -> Optional[str]:
    """`rate` 为 None 时的成因码（`None` = 不是分母问题，与既有前端占位一致）。

    三类要能分开：现金缺数据（补一行现金 / 补起账日）、前一日无报价（数据缺口）、
    期初无持仓（既有 #3038 文案）。
    """
    if cash_leg is not None and prev_day is not None and cash_leg.balance(prev_day) is None:
        return cash_leg.reason(prev_day) or REASON_NO_CASH_ROWS
    if prev_net_worth is None:
        return REASON_NO_NET_WORTH
    return None


__all__ = [
    'CashLeg',
    'REASON_BEFORE_START',
    'REASON_NO_BASE',
    'REASON_NO_CASH_ROWS',
    'REASON_NO_NET_WORTH',
    'apply_day_net_worth',
    'cash_leg_for_scope',
    'empty_leg',
    'rate_blocked',
    'rate_reason_for',
    'scope_ledger_ids',
]
