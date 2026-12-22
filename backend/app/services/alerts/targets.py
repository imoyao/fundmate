# -*- coding: utf-8 -*-
"""提醒的标的池 = **全部自选 ∪ 全部活跃持仓 ∪ 有规则的业务键**（#3854 / 源 CNB #1877）。

## 为什么并集

提醒规则的归属改成业务键之后，「规则挂在哪张表上」不再是问题：
- 只挂自选 ⇒ 用户把持仓移出自选（或本卡之后不再自动入自选）时，持仓提醒就没人评估；
- 只挂持仓 ⇒ 用户在自选里观察、还没买入时，观察提醒没人评估。

故扫描与提醒中心一览都取并集，并按业务键（`business_key.holding_identity` /
`item_identity`）合并：同一只标的在两侧只出现一行，`is_holding` 标明是否持有。
这正是「家庭默认幅度提醒」的覆盖范围（不做「只对自选生效」的旧口径）。

## 第三份：只看不持有的「仅规则」标的（源 CNB #1877）

写路径（`POST /api/alerts/`）自 #3854 起就按业务键建规则，**不要求自选行**；但读 / 扫描
路径仍只遍历「自选 ∪ 持仓」⇒ 一只既不在自选也不在持仓的标的，规则**写进去了**，
却不会出现在一览里、扫描也永远不评估它（配了永不响）。故标的池再并上一份
「`watchlist_alerts` 里出现过的业务键」，`source='alert'`。

## 与行情层的关系

本模块只装配**标的清单**（symbol / market / venue / asset_type / 名字 / 持仓与否），
不取行情、不写库；报价与成本分别由 `quotes.load_quotes` / `service.load_holding_costs`
负责（两次 IN 查询、与标的数同阶）。
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, Dict, List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.money import Money
from app.domains.positions.models import Position
from app.domains.watchlist.models import WatchlistAlert, WatchlistItem
from app.services.alerts.business_key import (
    holding_identity,
    identity_string,
    item_identity,
    rule_identity,
)
from app.services.common.position_scope import active_holdings


@dataclass(frozen=True)
class AlertTarget:
    """一个可评估 / 可展示的标的（自选行或持仓，二者同标的时合并为一行）。"""

    symbol: str
    market: str
    venue: str
    asset_type: str
    name: Optional[str]
    item_id: Optional[int]
    status: Optional[str]
    is_holding: bool
    source: str  # 'watchlist' | 'holding' | 'alert'（只有规则、既不在自选也不在持仓）

    @property
    def identity(self) -> tuple:
        """标的身份四元组（规则按它匹配）。"""
        return (self.symbol, self.market, self.venue, self.asset_type)

    @property
    def key(self) -> str:
        """前端行身份 / 日志用的稳定字符串。"""
        return identity_string(self.identity)


def _active_holding_rows(db: Session, family_id: int) -> List[Any]:
    """活跃持仓去重后的 `(symbol, name, asset_type)`（不含 shadow / cleared）。"""
    return (
        active_holdings(db.query(Position.symbol, Position.name, Position.asset_type))
        .filter(Position.family_id == family_id)
        .distinct()
        .all()
    )


def _rule_only_targets(db: Session, family_id: int) -> List[AlertTarget]:
    """有规则、但既不在自选也不在持仓的标的（`source='alert'`）。

    规则表是这些标的**唯一的身份来源**：业务键四段直接来自规则行，
    名字用规则上的快照（若某些写入路径没填，展示名层会走反查链兜底）。
    """
    rows = (
        db.query(WatchlistAlert)
        .filter(WatchlistAlert.family_id == family_id)
        .order_by(WatchlistAlert.id.asc())
        .all()
    )
    out: List[AlertTarget] = []
    for row in rows:
        identity = rule_identity(row)
        if not identity[0]:
            continue
        out.append(
            AlertTarget(
                symbol=identity[0],
                market=identity[1],
                venue=identity[2],
                asset_type=identity[3],
                name=None,
                item_id=None,
                status=None,
                is_holding=False,
                source='alert',
            )
        )
    return out


def collect_targets(db: Session, family_id: int, *, include_holdings: bool = True) -> List[AlertTarget]:
    """本家庭的提醒标的池：自选在前、持仓合并、再并上「仅规则」的标的；同一业务键只留一行。"""
    items = db.query(WatchlistItem).filter(WatchlistItem.family_id == family_id).order_by(WatchlistItem.id.asc()).all()
    targets: Dict[tuple, AlertTarget] = {}
    for item in items:
        # 身份走 `item_identity`（会把存量空 market 归一），字段也一并取归一后的值：
        # 这样 `target.identity` 与规则行的 `rule_identity` 一定可比（同一只标的同一个键）。
        identity = item_identity(item)
        targets.setdefault(
            identity,
            AlertTarget(
                symbol=identity[0],
                market=identity[1],
                venue=identity[2],
                asset_type=identity[3],
                name=item.name,
                item_id=item.id,
                status=item.status,
                is_holding=False,
                source='watchlist',
            ),
        )

    if not include_holdings:
        return list(targets.values())

    for symbol, name, asset_type in _active_holding_rows(db, family_id):
        identity = holding_identity(symbol, asset_type)
        if not identity[0]:
            continue
        existing = targets.get(identity)
        if existing is not None:
            if not existing.is_holding:
                targets[identity] = replace(existing, is_holding=True, name=existing.name or name)
            continue
        targets[identity] = AlertTarget(
            symbol=identity[0],
            market=identity[1],
            venue=identity[2],
            asset_type=identity[3],
            name=name,
            item_id=None,
            status='HOLDING',
            is_holding=True,
            source='holding',
        )

    # 第三份：规则已写进去、但既不在自选也不在持仓的标的（源 CNB #1877）。
    # 少了这一份，写路径「按业务键建规则不要求自选行」就只是写进去了——一览看不到、
    # 扫描也永远不评估它，等于「配了永不响」。
    for target in _rule_only_targets(db, family_id):
        targets.setdefault(target.identity, target)
    return list(targets.values())


def holding_identities(db: Session, family_id: int) -> Dict[str, Dict[str, str]]:
    """`symbol -> {symbol, market, venue, asset_type}`（消息上下文补身份用）。

    `symbol` 取归一后的形态，与扫描写通知的 `source_key` 同口径。
    """
    identities: Dict[str, Dict[str, str]] = {}
    for symbol, _name, asset_type in _active_holding_rows(db, family_id):
        identity = holding_identity(symbol, asset_type)
        if not identity[0]:
            continue
        identities.setdefault(
            identity[0],
            {'symbol': identity[0], 'market': identity[1], 'venue': identity[2], 'asset_type': identity[3]},
        )
    return identities


def load_holding_costs(db: Session, family_id: int) -> Dict[str, Dict[str, float]]:
    """本家庭当前持仓按 symbol 聚合的份额与加权成本价（元/份）。

    与 `watchlist_display.holdings._compute_holding_stats` 同口径：`active_holdings`
    排除 shadow / cleared 行，`quantity` / `avg_price` 按最小单位存储，统一走 `Money` 换算。
    缺持仓的 symbol 不出现在结果里（调用方据此跳过持有收益率提醒）。
    """
    rows = (
        active_holdings(
            db.query(
                Position.symbol,
                func.sum(Position.quantity),
                func.sum(Position.quantity * Position.avg_price),
            )
        )
        .filter(Position.family_id == family_id)
        .group_by(Position.symbol)
        .all()
    )
    result: Dict[str, Dict[str, float]] = {}
    for symbol, qty_units, cost_raw in rows:
        if not qty_units or not cost_raw:
            continue
        quantity = Money.min_unit_to_shares(qty_units)
        cost_yuan = Money.cents_to_yuan(Money.multiply_price_quantity(cost_raw, 1))
        if quantity <= 0 or cost_yuan <= 0:
            continue
        result[symbol] = {'quantity': quantity, 'cost_price': cost_yuan / quantity}
    return result
