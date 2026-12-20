# -*- coding: utf-8 -*-
"""收益日历物化快照的**失效计划**（把「本次 flush 改了什么」翻译成「哪些行该作废」）。

## 为什么单独成文件

`pnl_snapshot_store.py` 的体量 / 复杂度被 `scripts/guard_service_size.py` 冻结
（lines / max_func / max_cc 只减不增），D98 现金腿往 `_before_flush` 里再塞一个分支
就会撞 `max_cc` 基线。故把**判定**（谁要失效、从哪天起）整块搬进本叶子，
`pnl_snapshot_store._before_flush` 只留「调计划 → 执行删除」。

## 三类失效（与 `pnl_snapshot_store` 模块头一致）

1. **持仓结构变更**（`Position` 增删改 / `Ledger` 删除）⇒ 整族失效（#1916）；
2. **流水变更**（`Transaction`）⇒ `[最早受影响日, ∞)` 精确失效；
3. **现金腿变更**（D98：`Asset(major_category='cash')` 与其 `asset_value_events`）
   ⇒ 整族失效（现金是家庭级单点，精确到日期要回放全部事件，不值得）。

依赖方向：本叶子只依赖 models 与 `sqlalchemy`，**不** import `pnl_snapshot_store`
（后者 import 本模块）。
"""

from __future__ import annotations

from datetime import date as _date
from typing import Dict, List, Optional, Tuple

from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import get_history

from app.domains.ledgers.models import Ledger
from app.domains.positions.models import Position
from app.domains.transactions.models import Transaction
from app.services.pnl.pnl_cash_invalidation import is_cash_watched

#: 日历关心的模型全集。**`Asset` 不在其内**（设计 §10：静态资产不进收益日历——
#: 房产 / 负债的增减不改日历的任何一个数字；判据 `test_a3_static_assets_stay_out_of_pnl_calendar`）。
WATCHED = (Position, Transaction, Ledger)

#: 影响日历口径的持仓字段。`current_price` / `market_value` / `name` 刻意不在内——
#: `position_price` 每天 22:15 都在回写现价，纳入即等于「每天全族作废」，
#: 物化就白做了（日历读的是历史价格序列，不是 `positions.current_price`）。
POSITION_CALIBER_ATTRS = frozenset(
    {
        'symbol',  # 场所判定 + 价格序列键
        'asset_type',  # 同上
        'ownership_status',  # `_positions` 只取 active
        'ledger_id',  # 账户级作用域的归属
        'avg_price',  # 成本基数
        'currency',  # 汇率换算
        'family_id',  # 隔离键
    }
)


def _old_attr(obj, name: str):
    """某属性**改动前**的值（dirty 集合里的对象属性已被覆写，只能问 history）。"""
    history = get_history(obj, name)
    if history.deleted:
        return history.deleted[0]
    if history.unchanged:
        return history.unchanged[0]
    return getattr(obj, name)


def _old_effective_date(txn: Transaction) -> Optional[_date]:
    """编辑前的流水生效日（`confirm_date` 优先，缺失回退 `trade_date`）。"""
    confirm = _old_attr(txn, 'confirm_date')
    if confirm:
        return confirm
    trade = _old_attr(txn, 'trade_date')
    if trade:
        return trade.date() if hasattr(trade, 'date') else trade
    return None


def _txn_invalid_from(txn: Transaction, kind: str) -> Optional[_date]:
    """该流水变更影响的**起始日期**；回 `None` 表示定不了位（调用方须整族失效）。"""
    # 惰性导入：`pnl_calendar` 模块级 import 了 store，此处再顶层导入即成环。
    from app.services.pnl.pnl_calendar import _effective_date

    dates: List[Optional[_date]] = [_effective_date(txn)]
    if kind == 'dirty':
        dates.append(_old_effective_date(txn))
    known = [d for d in dates if d is not None]
    if not known:
        return None
    return min(known)


def _position_caliber_changed(pos: Position) -> bool:
    """该持仓是否改到了**影响日历口径**的字段。"""
    return any(get_history(pos, attr).has_changes() for attr in POSITION_CALIBER_ATTRS)


def touched(session: Session):
    """本次 flush 中真正被改动、且日历关心的对象（`(kind, obj)`）。"""
    for obj in session.new:
        if isinstance(obj, WATCHED) or is_cash_watched(obj):
            yield 'new', obj
    for obj in session.deleted:
        if isinstance(obj, WATCHED) or is_cash_watched(obj):
            yield 'deleted', obj
    # `session.dirty` 会把「加载过但没改」的对象也放进来（SQLAlchemy 明文行为），
    # 必须 `is_modified` 过滤，否则每次 flush 只要碰过持仓就整族作废。
    for obj in session.dirty:
        if isinstance(obj, (Position, Transaction)) and session.is_modified(obj, include_collections=False):
            yield 'dirty', obj
        elif is_cash_watched(obj):
            from app.services.pnl.pnl_cash_invalidation import dirty_cash_object

            if dirty_cash_object(obj):
                yield 'dirty', obj


def build_invalidation_plan(session: Session) -> Tuple[set, Dict[int, _date]]:
    """把 `touched()` 的结果翻成 `(整族失效的家庭集合, {家庭: 起始日期})`。

    `from_dates` 与 `purge_all_families` 冲突时整族优先（调用方负责剔除）。
    """
    purge_all_families: set = set()
    from_dates: Dict[int, _date] = {}

    for kind, obj in touched(session):
        if isinstance(obj, Position):
            if kind == 'dirty' and not _position_caliber_changed(obj):
                continue
            # #1916：状态判定恒用**家庭级全量决策集**——任何一笔持仓的增减都会
            # 改变各作用域的丢天集合，账户级快照同样会变，故整族失效。
            purge_all_families.add(obj.family_id)
        elif isinstance(obj, Transaction):
            d = _txn_invalid_from(obj, kind)
            if d is None:
                purge_all_families.add(obj.family_id)
            else:
                cur = from_dates.get(obj.family_id)
                if cur is None or d < cur:
                    from_dates[obj.family_id] = d
        elif kind == 'deleted' and isinstance(obj, Ledger):
            # 删账户走 `Query.delete()` 级联（进不了 session 状态），靠这条兜底。
            purge_all_families.add(obj.family_id)
        else:
            _add_cash(obj, kind, purge_all_families)
    return purge_all_families, from_dates


def _add_cash(obj, kind: str, purge_all_families: set) -> None:
    """D98 现金腿：现金行 / 其值变动事件改到口径列 ⇒ 整族失效。"""
    from app.services.pnl.pnl_cash_invalidation import cash_purge_families

    purge_all_families.update(cash_purge_families(kind, obj))


__all__ = ['WATCHED', 'build_invalidation_plan', 'touched']
