# -*- coding: utf-8 -*-
"""消息附带的规则 / 自选 / 持仓上下文（删除确认条与「不再提醒」用）。

WHY 单独一个模块
---------------
`notification_presenter.py` 的体量被 `guard_service_size` 冻结，而「这条消息来自
哪条提醒规则、规则还在不在、勾选后该删还是该停用」是只读派生，放进新模块即可。

口径：
- 只对 `source_type='watchlist_alert'` 的消息下发 `context`，其余消息为 None；
- 规则定位不靠文案猜测：`watchlist_alert` 的 `dedup_key` 里带
  `price:{rule.id}` / `hr_up:{rule.id}:{bucket}` / `pct` / `pct_up` / `dd`；
- 家庭默认触发的 `pct/pct_up/dd` 没有单标的规则行：`scope='family'`，
  停止提醒时给该标的写一条 `is_active=False` 的覆盖行（不动家庭默认，不影响其他标的）；
- 规则的宿主可以是**自选行，也可以是持仓**（#3854）：定位规则按 `family_id + symbol`，
  不以「在不在自选里」为前提，否则持仓侧规则会被判成「已关闭」；
- `is_held` 取「当前持仓」或「自选状态仍是 HOLDING」，用于持仓提醒确认；
- 落点：`watchlist_alert` 的 `action_path` 在这里按 `identity.asset_type` 重算成
  **产品详情页 + 区块锚点**（见 `watchlist_alert_path`），列表响应里的旧兜底 `/watchlist`
  只留给品类未知的历史行。
"""

from __future__ import annotations

from typing import Any, Optional
from urllib.parse import quote

from sqlalchemy.orm import Session

from app.core.notification_categories import NotificationSourceType
from app.domains.notification.models import Notification
from app.domains.watchlist.models import WatchlistAlert, WatchlistItem
from app.services.alerts import events as event_cfg
from app.services.alerts import rules as alert_rules
from app.services.alerts.settings import get_settings
from app.services.alerts.targets import holding_identities, load_holding_costs

_WATCHLIST_ALERT = NotificationSourceType.WATCHLIST_ALERT.value

#: 基金经理变更通知的 dedup suffix（#3982）：`symbol:mgr:日期`。
#: 事件提醒没有阈值也没有规则行，「停止这类提醒」不在消息里做（`can_stop=False`），
#: 只给出正确的标签，避免上下文把它显示成泛泛的「自选提醒」。
_MANAGER_CHANGE_SUFFIX = 'mgr'
_MANAGER_CHANGE_LABEL = event_cfg.EVENT_LABELS[event_cfg.EVENT_MANAGER_CHANGE]

_SUFFIX_TYPES = {
    'pct': alert_rules.ALERT_CHANGE_PCT,
    'pct_up': alert_rules.ALERT_CHANGE_UP,
    'dd': alert_rules.ALERT_DRAWDOWN,
}

_GENERIC_LABELS = {
    alert_rules.ALERT_PRICE_UP: '到价提醒',
    alert_rules.ALERT_PRICE_DOWN: '到价提醒',
    alert_rules.ALERT_CHANGE_PCT: '单日跌幅提醒',
    alert_rules.ALERT_CHANGE_UP: '单日涨幅提醒',
    alert_rules.ALERT_DRAWDOWN: '回撤提醒',
    alert_rules.ALERT_HOLDING_RETURN_UP: '持有收益率提醒',
    alert_rules.ALERT_HOLDING_RETURN_DOWN: '持有收益率提醒',
}


def _closed_rule(alert_type: Optional[str] = None, label: str = '自选提醒') -> dict[str, Any]:
    return {
        'alert_type': alert_type,
        'label': label,
        'scope': 'none',
        'rule_id': None,
        'is_active': False,
        'can_stop': False,
        'already_off': True,
        'stop_label': '',
    }


def _fmt(value: Any) -> str:
    return f'{float(value):g}'


def _rule_label(alert_type: Optional[str], threshold: Any, settings: dict[str, dict]) -> str:
    """规则的一句话说明（与提醒规则页的中文名保持同一口径）。"""
    if alert_type not in alert_rules.ALL_TYPES or threshold is None:
        return _GENERIC_LABELS.get(alert_type or '', '自选提醒')
    value = _fmt(threshold)
    if alert_type == alert_rules.ALERT_PRICE_UP:
        return f'到价提醒（涨到 {value} 元）'
    if alert_type == alert_rules.ALERT_PRICE_DOWN:
        return f'到价提醒（跌到 {value} 元）'
    if alert_type == alert_rules.ALERT_CHANGE_PCT:
        return f'单日跌幅 {value}%'
    if alert_type == alert_rules.ALERT_CHANGE_UP:
        return f'单日涨幅 {value}%'
    if alert_type == alert_rules.ALERT_DRAWDOWN:
        window = int((settings.get(alert_rules.ALERT_DRAWDOWN) or {}).get('window_days') or 60)
        return f'回撤 {value}%（近 {window} 日）'
    if alert_type == alert_rules.ALERT_HOLDING_RETURN_UP:
        return f'持有收益率涨到 +{value}%'
    return f'持有收益率跌至 -{value}%'


def _rule_id_from_suffix(suffix: str, index: int) -> Optional[int]:
    parts = suffix.split(':')
    if len(parts) <= index:
        return None
    try:
        return int(parts[index])
    except (TypeError, ValueError):
        return None


def _resolve_price(suffix: str, alerts_by_id: dict[int, WatchlistAlert], settings: dict[str, dict]) -> dict[str, Any]:
    rule_id = _rule_id_from_suffix(suffix, 1)
    row = alerts_by_id.get(rule_id) if rule_id is not None else None
    if row is None:
        return {**_closed_rule(None, '到价提醒'), 'rule_id': rule_id}
    alert_type = row.alert_type
    return {
        'alert_type': alert_type,
        'label': _rule_label(alert_type, row.threshold_value, settings),
        'scope': 'item',
        'rule_id': row.id,
        'is_active': bool(row.is_active),
        'can_stop': True,
        'already_off': False,
        'stop_label': '同时删除这条到价提醒规则，不再提醒',
    }


def _resolve_holding(
    alert_type: str, suffix: str, alerts_by_id: dict[int, WatchlistAlert], settings: dict[str, dict]
) -> dict[str, Any]:
    rule_id = _rule_id_from_suffix(suffix, 1)
    row = alerts_by_id.get(rule_id) if rule_id is not None else None
    if row is None or row.alert_type != alert_type:
        return {**_closed_rule(alert_type, _GENERIC_LABELS.get(alert_type, '自选提醒')), 'rule_id': rule_id}
    return {
        'alert_type': alert_type,
        'label': _rule_label(alert_type, row.threshold_value, settings),
        'scope': 'item',
        'rule_id': row.id,
        'is_active': bool(row.is_active),
        'can_stop': True,
        'already_off': False,
        'stop_label': '同时删除这条持有收益率提醒规则，不再提醒',
    }


def _resolve_magnitude(
    alert_type: str,
    alerts_by_type: dict[str, WatchlistAlert],
    settings: dict[str, dict],
    has_target: bool,
) -> dict[str, Any]:
    cfg = settings.get(alert_type) or {}
    row = alerts_by_type.get(alert_type)
    threshold = row.threshold_value if row is not None else cfg.get('threshold_value')
    label = _rule_label(alert_type, threshold, settings)
    if row is not None:
        active = bool(row.is_active)
        return {
            'alert_type': alert_type,
            'label': label,
            'scope': 'item',
            'rule_id': row.id,
            'is_active': active,
            'can_stop': active and has_target,
            'already_off': not active,
            'stop_label': '同时关闭这只标的的这项提醒，不再提醒' if active and has_target else '',
        }
    if cfg.get('is_enabled') and has_target:
        return {
            'alert_type': alert_type,
            'label': label,
            'scope': 'family',
            'rule_id': None,
            'is_active': True,
            'can_stop': True,
            'already_off': False,
            'stop_label': '同时关闭这只标的的这项提醒（不影响其他标的）',
        }
    return {
        **_closed_rule(alert_type, label),
        'scope': 'family' if cfg.get('is_enabled') else 'none',
    }


def _closed_for_suffix(suffix: str) -> dict[str, Any]:
    """已移出自选 / 无法定位规则时的通用说明。"""
    if suffix.startswith('price:'):
        return _closed_rule(None, '到价提醒')
    if suffix == _MANAGER_CHANGE_SUFFIX:
        # 事件提醒没有阈值也没有规则行可停（#3982）：只给出标签，`can_stop=False`。
        return _closed_rule(None, _MANAGER_CHANGE_LABEL)
    if suffix.startswith('hr_up:'):
        return _closed_rule(alert_rules.ALERT_HOLDING_RETURN_UP, _GENERIC_LABELS[alert_rules.ALERT_HOLDING_RETURN_UP])
    if suffix.startswith('hr_down:'):
        return _closed_rule(
            alert_rules.ALERT_HOLDING_RETURN_DOWN, _GENERIC_LABELS[alert_rules.ALERT_HOLDING_RETURN_DOWN]
        )
    at = _SUFFIX_TYPES.get(suffix)
    return _closed_rule(at, _GENERIC_LABELS.get(at or '', '自选提醒'))


def _resolve_rule(
    symbol: str,
    dedup_key: str,
    has_target: bool,
    alerts: list[WatchlistAlert],
    settings: dict[str, dict],
) -> dict[str, Any]:
    """定位产出这条消息的规则。

    `has_target`（自选里有，或当前有持仓）代替了旧版的 `wl is not None`：规则的宿主
    可能是持仓而不是自选行（#3854），拿自选行当存在性判据会把持仓侧规则全判成「已关闭」。
    """
    if not symbol:
        return _closed_rule()
    prefix = f'{_WATCHLIST_ALERT}:{symbol}:'
    if not dedup_key.startswith(prefix):
        return _closed_for_suffix('')
    parts = dedup_key[len(prefix) :].split(':')
    suffix = ':'.join(parts[:-1]) if len(parts) > 1 else ''
    alerts_by_id = {row.id: row for row in alerts}
    alerts_by_type = {row.alert_type: row for row in alerts}
    if suffix.startswith('price:'):
        return _resolve_price(suffix, alerts_by_id, settings)
    if suffix.startswith('hr_up:'):
        return _resolve_holding(alert_rules.ALERT_HOLDING_RETURN_UP, suffix, alerts_by_id, settings)
    if suffix.startswith('hr_down:'):
        return _resolve_holding(alert_rules.ALERT_HOLDING_RETURN_DOWN, suffix, alerts_by_id, settings)
    at = _SUFFIX_TYPES.get(suffix)
    if at is not None:
        return _resolve_magnitude(at, alerts_by_type, settings, has_target)
    return _closed_for_suffix(suffix)


def _load_watchlist_by_symbol(db: Session, family_id: int, symbols: set[str]) -> dict[str, WatchlistItem]:
    if not symbols:
        return {}
    rows = db.query(WatchlistItem).filter(WatchlistItem.family_id == family_id, WatchlistItem.symbol.in_(symbols)).all()
    by_symbol: dict[str, WatchlistItem] = {}
    for wl in rows:
        current = by_symbol.get(wl.symbol)
        if current is None or (wl.status == 'HOLDING' and current.status != 'HOLDING'):
            by_symbol[wl.symbol] = wl
    return by_symbol


def _load_alerts_by_symbol(db: Session, family_id: int, symbols: set[str]) -> dict[str, list[WatchlistAlert]]:
    """按 `family_id + symbol` 取规则（#3854：规则不再经 item_id 归属）。"""
    if not symbols:
        return {}
    rows = (
        db.query(WatchlistAlert).filter(WatchlistAlert.family_id == family_id, WatchlistAlert.symbol.in_(symbols)).all()
    )
    grouped: dict[str, list[WatchlistAlert]] = {}
    for alert in rows:
        grouped.setdefault(alert.symbol, []).append(alert)
    return grouped


def _build_context(
    record: dict[str, Any],
    by_symbol: dict[str, WatchlistItem],
    alerts_by_symbol: dict[str, list[WatchlistAlert]],
    holding_symbols: set[str],
    holding_identity: dict[str, dict[str, str]],
    settings: dict[str, dict],
) -> Optional[dict[str, Any]]:
    if record.get('source_type') != _WATCHLIST_ALERT:
        return None
    symbol = (record.get('source_key') or '').strip()
    wl = by_symbol.get(symbol)
    is_held = symbol in holding_symbols
    if wl is not None:
        identity = {
            'symbol': wl.symbol,
            'market': wl.market or '',
            'venue': wl.venue or '',
            'asset_type': wl.asset_type or '',
        }
    else:
        identity = holding_identity.get(symbol) or {'symbol': symbol, 'market': '', 'venue': '', 'asset_type': ''}
    rule = _resolve_rule(
        symbol,
        record.get('dedup_key') or '',
        wl is not None or is_held,
        alerts_by_symbol.get(symbol, []),
        settings,
    )
    return {
        'in_watchlist': wl is not None,
        'watchlist_item_id': wl.id if wl is not None else None,
        'watchlist_status': wl.status if wl is not None else None,
        'is_held': is_held or (wl is not None and wl.status == 'HOLDING'),
        'identity': identity,
        'rule': rule,
    }


def _compute(db: Session, family_id: int, records: list[dict[str, Any]]) -> dict[int, Optional[dict[str, Any]]]:
    """批量计算 `{item_id: context}`：一次查自选、一次查规则、一次查持仓，不做 N+1。"""
    watchlist_records = [r for r in records if r.get('source_type') == _WATCHLIST_ALERT]
    if not watchlist_records:
        return {int(r['id']): None for r in records}
    symbols = {(r.get('source_key') or '').strip() for r in watchlist_records}
    symbols.discard('')
    by_symbol = _load_watchlist_by_symbol(db, family_id, symbols)
    alerts_by_symbol = _load_alerts_by_symbol(db, family_id, symbols)
    holding_costs = load_holding_costs(db, family_id)
    holding_symbols = set(holding_costs.keys())
    holding_identity = holding_identities(db, family_id)
    settings = get_settings(db, family_id)
    result: dict[int, Optional[dict[str, Any]]] = {}
    for record in records:
        result[int(record['id'])] = _build_context(
            record, by_symbol, alerts_by_symbol, holding_symbols, holding_identity, settings
        )
    return result


#: 有行情且能进产品详情页的品类（与前端 `DETAIL_ASSET_TYPES` 的产品范围一致）
_DETAIL_ASSET_TYPES = frozenset({'fund', 'stock', 'etf', 'bond', 'index'})
_HOLDING_ALERT_TYPES = frozenset({alert_rules.ALERT_HOLDING_RETURN_UP, alert_rules.ALERT_HOLDING_RETURN_DOWN})


def watchlist_alert_path(symbol: str, asset_type: str, alert_type: Optional[str]) -> Optional[str]:
    """自选提醒 → 产品详情页 + 区块锚点（复用 `usePageNav` 的 `?section=` 深链）。

    - 回撤：基金落「业绩与风险」（本轮回撤 / 最大回撤），其它有行情品类落「走势」；
    - 持有收益率：落「我的持仓」；
    - 到价 / 单日涨跌 / 其他（含基金经理变更）：落「走势」（默认 3M）。
    品类未知或不在详情页白名单 → None，调用方保留 `/watchlist` 兜底。
    """
    code = (symbol or '').strip()
    kind = (asset_type or '').strip().lower()
    if not code or kind not in _DETAIL_ASSET_TYPES:
        return None
    if alert_type == alert_rules.ALERT_DRAWDOWN:
        section = 'performance' if kind == 'fund' else 'trend'
    elif alert_type in _HOLDING_ALERT_TYPES:
        section = 'position'
    else:
        section = 'trend'
    return f'/{kind}/{quote(code, safe="")}?section={section}'


def enrich_items(db: Session, family_id: int, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """给 `watchlist_alert` 条目补 `context`（普通消息保持无 context）。"""
    if not any(item.get('source_type') == _WATCHLIST_ALERT for item in items):
        return items
    ids = [int(item['id']) for item in items if item.get('source_type') == _WATCHLIST_ALERT]
    dedup = dict(db.query(Notification.id, Notification.dedup_key).filter(Notification.id.in_(ids)).all())
    records = [
        {
            'id': item['id'],
            'source_type': item.get('source_type'),
            'source_key': item.get('source_key'),
            'dedup_key': dedup.get(int(item['id']), ''),
        }
        for item in items
    ]
    contexts = _compute(db, family_id, records)
    for item in items:
        context = contexts.get(int(item['id']))
        item['context'] = context
        if item.get('source_type') != _WATCHLIST_ALERT or not context:
            continue
        identity = context.get('identity') or {}
        rule = context.get('rule') or {}
        path = watchlist_alert_path(
            item.get('source_key') or '',
            identity.get('asset_type') or '',
            rule.get('alert_type'),
        )
        if path:
            item['action_path'] = path
    return items


def context_for_notification(db: Session, family_id: int, row: Notification) -> Optional[dict[str, Any]]:
    """单条消息的上下文（停止提醒接口用）。"""
    record = {
        'id': row.id,
        'source_type': row.source_type,
        'source_key': row.source_key,
        'dedup_key': row.dedup_key,
    }
    return _compute(db, family_id, [record]).get(row.id)
