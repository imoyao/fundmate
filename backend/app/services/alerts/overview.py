# -*- coding: utf-8 -*-
"""自选提醒「一览」的数据装配（提醒中心页用，源 CNB #1684；#3854 改为标的池并集）。

## 为什么单独一个模块（不塞进 `alerts/service.py`）

提醒中心要的是**一次拿齐**：标的池 + 每个标的的规则 / 生效口径 / 最新报价 / 持仓。
把这张大表拼在 `service.py` 里会让那个文件继续变厚；行情批量取与设置合并都是
`quotes` / `settings` 已有的能力，这里只做**只读装配**，没有新的写路径。

## 口径（#3854）

标的池 = **全部自选 ∪ 全部活跃持仓**（`targets.collect_targets`），同一业务键合并为一行：
- 有自选行 ⇒ `item.id` 为其 id、`source='watchlist'`；
- 只有持仓 ⇒ `item.id = null`、`source='holding'`；前端一律用 `item.key` 做行身份。

## 与 `GET .../alerts/` 的分工

- `GET /api/alerts/`（旧 `GET /api/watchlist/alerts/`）：规则列表，**顺带跑一次扫描**；
- 本模块（`GET /api/alerts/overview/`）：读接口，**不扫描、不写库**——扫描已由
  `watchlist_alert` 日跑 job 承担，页面加载不该触发写。

## 多租户口径

与 `service.py` 一致：标的与规则都按 `family_id` 过滤；行情是共享只读数据，不做用户态过滤。
"""

from __future__ import annotations

from typing import Any, Optional, Sequence

from sqlalchemy.orm import Session

from app.domains.funds.models import Fund, FundType, FundVariety
from app.domains.watchlist.models import WatchlistAlert
from app.services.alerts import quota as alert_quota
from app.services.alerts import quotes as prices
from app.services.alerts import rules
from app.services.alerts import service as alert_service
from app.services.alerts.business_key import rule_identity
from app.services.alerts.targets import collect_targets, load_holding_costs
from app.services.display_names import NameIndex
from app.services.watchlist_service import bare_code_of


def _float_or_none(value: Optional[float]) -> Optional[float]:
    return float(value) if value is not None else None


def _preset_category(asset_type: Optional[str], type_names: list[str]) -> str:
    """预设模板分类：stock / mixed / bond（按资产类型 + 场外基金类型名推断）。"""
    at = (asset_type or '').strip().lower()
    if at == 'bond':
        return 'bond'
    if at in ('stock', 'etf', 'index'):
        return 'stock'
    text = ' '.join(n for n in type_names if n)
    if '债' in text:
        return 'bond'
    if any(key in text for key in ('股票', '指数', 'ETF', 'QDII', '联接')):
        return 'stock'
    return 'mixed'


def _fund_type_names(db: Session, targets: Sequence[Any]) -> dict[str, list[str]]:
    """批量取场外基金的（小类, 大类）名称，供预设分类推断；一次 IN 查齐，不做 N+1。"""
    codes = [
        bare_code_of(target.symbol) or target.symbol
        for target in targets
        if (target.asset_type or '').strip().lower() == 'fund'
    ]
    if not codes:
        return {}
    rows = (
        db.query(Fund.fund_code, FundType.name, FundVariety.name)
        .outerjoin(FundType, Fund.fund_type_id == FundType.id)
        .outerjoin(FundVariety, Fund.fund_variety_id == FundVariety.id)
        .filter(Fund.fund_code.in_(codes))
        .all()
    )
    names: dict[str, list[str]] = {}
    for code, type_name, variety_name in rows:
        names[code] = [n for n in (type_name, variety_name) if n]
    return names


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
    """本家庭的提醒全貌：标的池（自选 ∪ 持仓）+ 生效口径 + 最新报价 + 持仓快照。

    返回 `{items: [...], settings: [...], defaults: {...}, quota: {...}}`，其中每个 item 形如
    `{item: {...}, rules: [...], effective: {...}, quote: {...}, holding: {...}, has_quote: bool}`。
    `has_quote=False`（经理 / 投顾组合 / 指数）时前端不渲染「距现价多远」。
    """
    targets = collect_targets(db, family_id)
    settings = alert_service.get_settings(db, family_id)
    # 展示名（源 CNB #1684 二轮）：此前直接回 `name or symbol`，快照缺失
    # （历史导入 / 买入自动入自选时无 name）时界面就甩编码。走全仓唯一口径
    # `display_names`（快照优先 → 反查链 → symbol），一次 IN 查齐、不做 N+1。
    names = NameIndex(db, targets)
    window_days = int(settings[rules.ALERT_DRAWDOWN]['window_days'] or 60)

    quotes = prices.load_quotes(db, [(target.symbol, target.asset_type) for target in targets], window_days)
    holding_costs = load_holding_costs(db, family_id)
    fund_type_names = _fund_type_names(db, targets)
    rows = db.query(WatchlistAlert).filter(WatchlistAlert.family_id == family_id).all()
    by_target: dict[tuple, dict[str, WatchlistAlert]] = {}
    for row in rows:
        by_target.setdefault(rule_identity(row), {})[row.alert_type] = row

    payload: list[dict[str, Any]] = []
    for target in targets:
        target_rules = by_target.get(target.identity, {})
        quote = quotes.get(target.symbol)
        holding = holding_costs.get(target.symbol)
        latest = quote.latest if quote else None
        return_pct = rules.holding_return_pct(latest, holding['cost_price']) if holding else None
        fund_code = bare_code_of(target.symbol) or target.symbol
        payload.append(
            {
                'item': {
                    'id': target.item_id,
                    # 行身份（#3854）：只有持仓的行没有自选 id，前端一律用 key。
                    'key': target.key,
                    'symbol': target.symbol,
                    'name': names.display_name(target),
                    'market': target.market,
                    'asset_type': target.asset_type,
                    'venue': target.venue,
                    'preset_category': _preset_category(target.asset_type, fund_type_names.get(fund_code, [])),
                    'source': target.source,
                },
                'rules': [alert_service.alert_to_dict(r) for r in target_rules.values()],
                'effective': alert_service.effective_summary(target_rules, settings),
                'quote': _quote_payload(quote),
                'holding': {
                    'has_holding': holding is not None,
                    'quantity': round(holding['quantity'], 4) if holding else None,
                    'cost_price': round(holding['cost_price'], 4) if holding else None,
                    'return_pct': round(return_pct, 2) if return_pct is not None else None,
                },
                'has_quote': prices.has_quote(target.asset_type),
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
