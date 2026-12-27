# -*- coding: utf-8 -*-
"""自选里跟的**经理** → 他名下的基金代码（抓取范围的补充来源，源 #3982 后续）。

## 为什么需要它

`manager_tenure` job 的目标池一直是「持仓 ∪ 自选**基金**」（`orchestrator.resolve_targets`
按 6 位数字判 fund）。而自选里可以直接跟一个人（`asset_type='manager'`，符号
`MGR_<mgr_code>`，非数字码，解析时被直接丢掉）——于是**跟了经理、却没跟他的基金**时，
他的任期行一条都不会被抓：

真实库实测（2026-12-23，11 位自选经理）：

```
冯汉杰  manager_tenures = 0 行   fund_managers = 8 只   逐只 F10 视察 ⇒ 8/8 现任命中
谭丽    manager_tenures = 0 行   fund_managers = 12 只  ⇒ 12/12 现任命中
余懿    manager_tenures = 0 行   fund_managers = 11 只  ⇒ 11/11 现任命中
```

即：源完全可用（F10 200、分段解析正常），**缺的只是「去抓」这一步**。缺它的后果是
基金经理变更提醒（`services/alerts/manager_change.py`）对这些人永远不触发——
配了提醒却永不响，是本仓反复出现的那类假绿。

## 口径：`fund_managers` 只能当**抓取超集**，不能当在任判据

`fund_managers` 是**无粒度的历史关联**（它由东财全量经理表来，那表不区分「现任 / 曾任」）。
实测反例：张坤已于 2026-05-22 卸任 005827，该表仍把他列为该基金现任
（同一结论早写在 `services/manager/manager_profile._managed_funds` 的注释里）。

所以本模块只回答「**值得去打一次 F10 的基金清单**」（多抓几只无关基金 = 几次 HTTP，
不写错任何数据）；「谁现在在管谁」仍只由 `manager_tenures` 的分段决定。

## 边界

- **只读**，不发请求：一次 `watchlist` + `fund_managers` 查询；
- **跨家庭合并**：任期表是市场域共享数据，A 家跟的经理对 B 家同样有价值 ⇒ 取全库自选
  的经理（去重），不做家庭过滤；
- **超限显式截断**：跟了几十位经理时不会把每天上千次请求打给上游；截断会记日志并
  返回实际使用量，调用方据此写入 `stats`（不静默）。
"""

from __future__ import annotations

from typing import Dict, List, Sequence

from loguru import logger
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.domains.funds.models import Fund, FundManager, Manager
from app.domains.watchlist.models import WatchlistItem
from app.services.manager.manager_code import bare_manager_code

#: 单次为「自选经理」额外补抓的基金上限。11 位自选经理实测 105 只（去重 ~95），
#: 与持仓∪自选的 208 只合并后 ≈300 次 HTTP/日（≈0.5s/只 ⇒ 分钟级），仍是限量抓取。
#: 上限存在的意义是「跟了 50 位经理」这类长尾不至于变成每天数千次请求。
MAX_MANAGER_FUNDS = 250


def watchlist_manager_codes(db: Session) -> List[str]:
    """全库自选里跟的经理代码（`mgr_code` 小写、去重、稳定排序）。"""
    rows = db.query(WatchlistItem.symbol).filter(func.lower(WatchlistItem.asset_type) == 'manager').distinct().all()
    codes = {bare_manager_code(row[0]).lower() for row in rows if row[0]}
    return sorted(code for code in codes if code)


def manager_fund_codes(db: Session, *, limit: int = MAX_MANAGER_FUNDS) -> Dict[str, object]:
    """自选经理名下的基金代码。

    返回 `{'codes': [...], 'managers': 经理数, 'truncated': bool, 'total': 找到的总数}`——
    `truncated` 由调用方写进 stats：**截断必须可见**（悄悄少抓等于悄悄漏提醒）。
    """
    manager_codes = watchlist_manager_codes(db)
    if not manager_codes:
        return {'codes': [], 'managers': 0, 'truncated': False, 'total': 0}

    rows = (
        db.query(Fund.fund_code)
        .join(FundManager, FundManager.fund_id == Fund.id)
        .join(Manager, Manager.id == FundManager.mgr_id)
        .filter(func.lower(Manager.mgr_code).in_(manager_codes))
        .distinct()
        .order_by(Fund.fund_code.asc())
        .all()
    )
    codes = [row[0] for row in rows if row[0]]
    truncated = len(codes) > limit
    if truncated:
        logger.warning(
            f'自选经理名下基金 {len(codes)} 只超过上限 {limit}，本次只抓前 {limit} 只'
            f'（经理 {len(manager_codes)} 位）—— 需要覆盖请调 MAX_MANAGER_FUNDS 或减少关注人数'
        )
    return {
        'codes': codes[:limit],
        'managers': len(manager_codes),
        'truncated': truncated,
        'total': len(codes),
    }


def share_class_sibling_codes(db: Session, codes: Sequence[str], *, chunk: int = 500) -> List[str]:
    """同基金其他份额代码（``channel_links.share_class``，双向；去重、升序）。

    A/C 份额各有独立 ``fund_id``，任期按 ``fund_id`` 入库：**只跟了 C 份额时，
    A 份额的任期永远是 0 行**。真实库 2026-12-27：519771(C) 有任期，519770(A) 空
    ⇒ 经理页把已卸任的周珊珊在 519770 上读成「在任」。故目标池须带上份额兄弟。
    """
    from app.domains.funds.models import ChannelLink

    base = [c for c in codes if c]
    if not base:
        return []
    found: set = set()
    for i in range(0, len(base), chunk):
        part = base[i : i + chunk]
        rows = (
            db.query(ChannelLink.from_symbol, ChannelLink.to_symbol)
            .filter(
                ChannelLink.link_type == 'share_class',
                or_(ChannelLink.from_symbol.in_(part), ChannelLink.to_symbol.in_(part)),
            )
            .all()
        )
        for from_s, to_s in rows:
            found.add(from_s)
            found.add(to_s)
    known = set(base)
    return sorted(c for c in found if c and c not in known)


def extend_codes_with_manager_funds(db: Session, codes: Sequence[str]) -> List[str]:
    """把「自选经理名下的基金」与「同基金其他份额」并入既有目标代码（原顺序在前，新增附后）。

    幂等：已在 ``codes`` 里的不重复添加。返回**新列表**，不改调用方传入的对象。
    """
    merged: List[str] = [code for code in codes if code]
    seen = set(merged)
    scope = manager_fund_codes(db)
    added = 0
    for code in scope['codes']:  # type: ignore[index]
        if code in seen:
            continue
        seen.add(code)
        merged.append(code)
        added += 1
    if added:
        logger.info(
            f'manager_tenure 目标池补充：自选经理 {scope["managers"]} 位 ⇒ 新增 {added} 只基金 '
            f'（原有 {len(codes)} 只{"，已截断" if scope["truncated"] else ""}）'
        )
    siblings = share_class_sibling_codes(db, merged)
    for code in siblings:
        seen.add(code)
        merged.append(code)
    if siblings:
        logger.info(f'manager_tenure 目标池补充：A/C 等同基金份额 {len(siblings)} 只')
    return merged
