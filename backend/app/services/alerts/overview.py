# -*- coding: utf-8 -*-
"""自选提醒「一览」的数据装配（提醒中心页用，源 CNB #1684）。

## 为什么单独一个模块（不塞进 `alerts/service.py`）
提醒中心要的是**一次拿齐**：全部自选 + 每个标的的规则 / 生效口径 / 最新报价。
把这张大表拼在 `service.py` 里会让那个已经是「编排层」的文件继续变厚
（也越过 `guard_service_size` 的存量基线）；行情批量取与设置合并都是
`service` / `quotes` 已有的能力，这里只做**只读装配**，没有新的写路径。

## 与 `GET /api/watchlist/alerts/` 的分工
- `GET /api/watchlist/alerts/`：规则 + 家庭默认，**顺带跑一次扫描**（懒生成口径）；
- 本模块（`GET /api/watchlist/alerts/overview/`）：读接口，**不扫描、不写库**——
  扫描已由 `watchlist_alert` 日跑 job 承担（源 CNB #1684），页面加载不该触发写。

## 多租户口径
与 `service.py` 一致：自选与规则都带 `family_id`；行情是共享只读数据，不做用户态过滤。
"""

from __future__ import annotations

from typing import Any, Optional

from sqlalchemy.orm import Session

from app.domains.watchlist.models import WatchlistAlert, WatchlistItem
from app.services.alerts import quota as alert_quota
from app.services.alerts import quotes as prices
from app.services.alerts import rules
from app.services.alerts import service as alert_service
from app.services.display_names import NameIndex


def _float_or_none(value: Optional[float]) -> Optional[float]:
    return float(value) if value is not None else None


def _quote_payload(quote: Optional[prices.SymbolQuote]) -> dict[str, Any]:
    """行情快照 → 前端可渲染的字典（缺字段一律 None，不拿 0 兜底）。"""
    if quote is None:
        return {'latest': None, 'prev': None, 'window_high': None, 'as_of': None}
    return {
        'latest': _float_or_none(quote.latest),
        'prev': _float_or_none(quote.prev),
        'window_high': _float_or_none(quote.window_high),
        'as_of': quote.as_of.isoformat() if quote.as_of else None,
    }


def list_overview(db: Session, family_id: int) -> dict[str, Any]:
    """本家庭的提醒全貌：全部自选（含未设规则的）+ 生效口径 + 最新报价。

    返回 `{items: [...], settings: [...], defaults: {...}}`，其中每个 item 形如
    `{item: {...}, rules: [...], effective: {...}, quote: {...}, has_quote: bool}`。
    `has_quote=False`（经理 / 投顾组合等无行情品类）时前端不渲染「距现价多远」。
    """
    items = db.query(WatchlistItem).filter(WatchlistItem.family_id == family_id).order_by(WatchlistItem.id.asc()).all()
    settings = alert_service.get_settings(db, family_id)
    # 展示名（源 CNB #1684 二轮）：此前直接回 `item.name or item.symbol`，
    # 快照缺失（历史导入 / 买入自动入自选时无 name）时界面就甩编码。走全仓唯一口径
    # `display_names`（快照优先 → 反查链 → symbol），一次 IN 查齐、不做 N+1。
    names = NameIndex(db, items)
    window_days = int(settings[rules.ALERT_DRAWDOWN]['window_days'] or 60)

    quotes = prices.load_quotes(db, [(item.symbol, item.asset_type) for item in items], window_days)
    rows = (
        db.query(WatchlistAlert).filter(WatchlistAlert.item_id.in_([item.id for item in items])).all() if items else []
    )
    by_item: dict[int, dict[str, WatchlistAlert]] = {}
    for row in rows:
        by_item.setdefault(row.item_id, {})[row.alert_type] = row

    payload: list[dict[str, Any]] = []
    for item in items:
        item_rules = by_item.get(item.id, {})
        payload.append(
            {
                'item': {
                    'id': item.id,
                    'symbol': item.symbol,
                    'name': names.display_name(item),
                    'asset_type': item.asset_type,
                    'venue': item.venue,
                },
                'rules': [alert_service.alert_to_dict(r) for r in item_rules.values()],
                'effective': alert_service.effective_summary(item_rules, settings),
                'quote': _quote_payload(quotes.get(item.symbol)),
                'has_quote': prices.has_quote(item.asset_type),
            }
        )
    return {
        'items': payload,
        'quota': alert_quota.quota_payload(db, family_id),
        'settings': list(settings.values()),
        'defaults': {
            alert_type: {
                'threshold_value': cfg['threshold_value'],
                'window_days': cfg['window_days'],
                'level': cfg['level'],
            }
            for alert_type, cfg in rules.DEFAULT_SETTINGS.items()
        },
    }
