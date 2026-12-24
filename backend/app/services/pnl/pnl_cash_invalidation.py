# -*- coding: utf-8 -*-
"""D98 现金腿的快照失效判据（`pnl_snapshot_store` 的现金相关部分，拆出成叶子）。

## 为什么单独成文件

`pnl_snapshot_store.py` 的体量被 `scripts/guard_service_size.py` 冻结（只减不增），
D98 现金腿的三只判据挤进去必判红。本文件是**新增叶子**：只依赖 models 与
`sqlalchemy.orm` 的属性历史 API，**不** import `pnl_snapshot_store`（后者 import 本模块）。

## 口径

只有**现金行**（`Asset(major_category='cash')`）与它的 `asset_value_events` 进入
日历 `net_worth`（现金余额），故只有它们需要让快照失效：

- **非现金 `Asset`**（房产 / 负债 / 应收应付）的增删改**不**失效率 —— D98 明确不从
  收益日历里算静态资产，判据 `test_a3_static_assets_stay_out_of_pnl_calendar` 钉着；
- 现金行只有「是不是现金 / 属于哪个账本 / 余额 / 起账日 / 状态」这几列影响 as-of
  余额；`name` / `notes` / `allocation` 改动**不**作废（同 `current_price` 是
  天天在变的字段，纳入等于物化白做）。
"""

from __future__ import annotations

from sqlalchemy.orm import object_session
from sqlalchemy.orm.attributes import get_history

from app.core.asset_types import MAJOR_CATEGORY_CASH
from app.domains.assets.models import Asset, AssetValueEvent

#: 现金行参与 as-of 回放的列（改这些才作废快照）
ASSET_CALIBER_ATTRS = frozenset({'major_category', 'ledger_id', 'amount', 'start_date', 'status', 'family_id'})
#: 值变动事件影响 as-of 余额的列（事件是追加的，正常不会改；防御）
EVENT_CALIBER_ATTRS = frozenset({'asset_id', 'effective_date', 'delta', 'family_id'})


def _old_attr(obj, name: str):
    """某属性**改动前**的值（同 `pnl_snapshot_store._old_attr` 的写法）。"""
    history = get_history(obj, name)
    if history.deleted:
        return history.deleted[0]
    if history.unchanged:
        return history.unchanged[0]
    return getattr(obj, name)


def is_cash_asset_attrs(major_category) -> bool:
    """该大类是不是现金（`Asset(major_category='cash')`，D98）。"""
    return (major_category or '').strip() == MAJOR_CATEGORY_CASH


def is_cash_asset(asset: Asset) -> bool:
    """当前或改动前任一侧是现金行即算（改成 / 改出 cash 都要失效）。"""
    return is_cash_asset_attrs(getattr(asset, 'major_category', None)) or is_cash_asset_attrs(
        _old_attr(asset, 'major_category')
    )


def asset_caliber_changed(asset: Asset) -> bool:
    """该现金资产是否改到了影响日历口径的字段。"""
    return any(get_history(asset, attr).has_changes() for attr in ASSET_CALIBER_ATTRS)


def event_asset_is_cash(event: AssetValueEvent) -> bool:
    """该事件所属的资产是不是现金行（按 `asset_id` 反查大类，一次查询）。"""
    asset_id = getattr(event, 'asset_id', None)
    if not asset_id:
        return False
    session = object_session(event)
    if session is None:
        return False
    major = session.query(Asset.major_category).filter(Asset.id == asset_id).scalar()
    return is_cash_asset_attrs(major)


def is_cash_watched(obj) -> bool:
    """新增 / 删除的现金腿对象（现金行，或现金行的值变动事件）。"""
    if isinstance(obj, Asset):
        return is_cash_asset(obj)
    if isinstance(obj, AssetValueEvent):
        return event_asset_is_cash(obj)
    return False


def cash_event_changed(event: AssetValueEvent) -> bool:
    """该值变动事件改到了影响 as-of 余额的字段，且所属资产是现金行。"""
    if not any(get_history(event, attr).has_changes() for attr in EVENT_CALIBER_ATTRS):
        return False
    return event_asset_is_cash(event)


def dirty_cash_object(obj) -> bool:
    """本次 flush 的 dirty 对象是否属于现金腿且改到了口径列。"""
    if isinstance(obj, Asset):
        return is_cash_asset(obj) and asset_caliber_changed(obj)
    if isinstance(obj, AssetValueEvent):
        return cash_event_changed(obj)
    return False


def cash_purge(kind: str, obj, purge_all_families: set) -> None:
    """把现金腿对象的失效家庭写进 `purge_all_families`（就地改，调用方零分支）。

    `set.update` 在文档化的分支数上比 `if ... update(...)` 少一层，
    也让 `_before_flush` 的圈复杂度不因新增分支而涨（体量守卫只减不增）。
    """
    purge_all_families.update(cash_purge_families(kind, obj))


def cash_purge_families(kind: str, obj) -> set:
    """本次 flush 的现金腿对象要让**哪些家庭**的快照失效（空集 = 与日历无关）。

    `kind` 来自 `_touched` 的 'new' / 'deleted' / 'dirty'：
    - 新增 / 删除：只看「是不是现金腿对象」（`is_cash_watched` 已在上游筛过）；
    - dirty：还要看改的是不是口径列（`asset_caliber_changed` / `cash_event_changed`）。
    不猜家庭：`family_id` 为 None（ORM 默认值尚未落到实例上）⇒ 返回空集。
    """
    if isinstance(obj, Asset):
        if kind == 'dirty' and not asset_caliber_changed(obj):
            return set()
    elif isinstance(obj, AssetValueEvent):
        if kind == 'dirty' and not cash_event_changed(obj):
            return set()
    else:
        return set()
    fid = getattr(obj, 'family_id', None)
    return {fid} if fid is not None else set()


__all__ = [
    'ASSET_CALIBER_ATTRS',
    'EVENT_CALIBER_ATTRS',
    'asset_caliber_changed',
    'cash_event_changed',
    'dirty_cash_object',
    'cash_purge',
    'cash_purge_families',
    'event_asset_is_cash',
    'is_cash_asset',
    'is_cash_asset_attrs',
    'is_cash_watched',
]
