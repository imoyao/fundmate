# -*- coding: utf-8 -*-
"""提醒扫描与投递（#3854 从 `alerts.service` 拆出）。

## 为什么拆

拆出前的 `service.py` 同时承担「规则读写」与「扫描编排」，而扫描要读设置、标的池、
持仓成本——把这三者留在 `service` 里就会与新增的 `settings` / `targets` 互相 import
（循环）。扫描是**只读派生 + 通知写入**，与规则读写无共享状态，天然可拆。

## 口径

- 标的池 = `targets.collect_targets`（**全部自选 ∪ 全部活跃持仓**，按业务键合并）；
- 规则按业务键（不含 alert_type）聚合：同一标的的规则**跨自选 / 持仓共享**——
  这也是本卡的目的（删自选不丢规则、持仓可独立配规则）；
- 「无可比行情」的标的直接跳过（`quotes.load_quotes` 不返回它就等于没有）；
- 通知去重键的 suffix 与 `source_key` **保持历史形态不变**
  （`price:{rule.id}` / `pct` / `pct_up` / `dd` / `hr_*`，`source_key=symbol`），
  否则历史消息的上下文（删除确认条 / 「不再提醒」）会定位不到规则。
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.core.notification_categories import NotificationSourceType
from app.domains.watchlist.models import WatchlistAlert
from app.services.alerts import manager_change, rules
from app.services.alerts import quotes as prices
from app.services.alerts.business_key import rule_identity
from app.services.alerts.settings import get_settings
from app.services.alerts.targets import AlertTarget, collect_targets, load_holding_costs
from app.services.common.display_names import NameIndex
from app.services.notification import notification_service


def _empty_stats() -> dict[str, Any]:
    return {'evaluated': 0, 'created': 0, 'triggered': []}


def refresh_alerts(db: Session, family_id: int, *, today: Optional[date] = None) -> dict[str, Any]:
    """跑一次本家庭的提醒扫描并写入站内通知，返回本次统计。

    两遍扫描、同一份统计出口：

    1. **行情类**（到价 / 单日涨跌 / 回撤 / 持有收益率）——一次性读行情 + 规则；
    2. **事件类**（基金经理变更，#3982）——纯本地任期行，不外呼。

    顺序不是随意：行情那遍可能因为「没规则」提前返回，事件这遍**不能跟着一起跳过**
    ——用户只订阅了事件、没配行情规则是完全正常的配置。故两遍各自判空，最后合并统计。
    """
    day = today or date.today()
    stats = _refresh_quote_alerts(db, family_id, day)
    event_created = manager_change.refresh_manager_change_alerts(db, family_id, today=day)
    if not event_created:
        return stats
    return {**stats, 'created': stats['created'] + event_created, 'event_created': event_created}


def _refresh_quote_alerts(db: Session, family_id: int, day: date) -> dict[str, Any]:
    """行情类提醒扫描（原 `refresh_alerts` 主体，`#3982` 拆出以便与事件类分开判空）。"""
    targets = collect_targets(db, family_id)
    if not targets:
        return _empty_stats()

    settings = get_settings(db, family_id)
    rows = db.query(WatchlistAlert).filter(WatchlistAlert.family_id == family_id).all()
    family_on = _has_family_default(settings)
    if not rows and not family_on:
        return _empty_stats()

    rules_by_target: dict[tuple, dict[str, WatchlistAlert]] = {}
    for row in rows:
        rules_by_target.setdefault(rule_identity(row), {})[row.alert_type] = row

    window_days = int(settings[rules.ALERT_DRAWDOWN]['window_days'] or 60)
    targeted = [target for target in targets if target.identity in rules_by_target or family_on]
    quotes = prices.load_quotes(db, [(target.symbol, target.asset_type) for target in targeted], window_days)
    needs_holding = any(row.alert_type in rules.HOLDING_RETURN_TYPES for row in rows)
    holding_costs = load_holding_costs(db, family_id) if needs_holding else {}

    candidates: list[dict[str, Any]] = []
    fired: list[WatchlistAlert] = []
    state_updates: list[tuple[WatchlistAlert, Optional[float], bool]] = []
    # 通知标题里的名字（#1684 二轮）：此前用快照 `name or symbol`，快照缺失时消息标题
    # 直接是编码（`SZ000008 跌到 7.90 元`）。走全仓唯一反查链。
    names = NameIndex(db, targeted)
    for target in targeted:
        holding = holding_costs.get(target.symbol)
        target_candidates, target_fired, target_states = _evaluate_target(
            target,
            rules_by_target.get(target.identity, {}),
            settings,
            quotes,
            day,
            names.display_name(target),
            cost_price=holding['cost_price'] if holding else None,
        )
        candidates.extend(target_candidates)
        fired.extend(target_fired)
        state_updates.extend(target_states)

    created = notification_service.emit_many(db, family_id, candidates)
    _apply_trigger_state(fired, state_updates)
    db.flush()
    return {'evaluated': len(targeted), 'created': created, 'triggered': [r.id for r in fired]}


def _apply_trigger_state(
    fired: list[WatchlistAlert],
    state_updates: list[tuple[WatchlistAlert, Optional[float], bool]],
) -> None:
    """落触发态：一次性到价关规则并记时间；持有收益率记步进值（无变化时不写）。"""
    if not fired and not state_updates:
        return
    stamp = datetime.now()
    for rule in fired:
        rule.is_active = False
        rule.last_triggered_at = stamp
    for rule, value, triggered in state_updates:
        rule.last_triggered_value = value
        if triggered:
            rule.last_triggered_at = stamp


def _has_family_default(settings: dict[str, dict]) -> bool:
    return any(settings[t]['is_enabled'] for t in rules.MAGNITUDE_TYPES)


def _evaluate_target(
    target: AlertTarget,
    target_rules: dict[str, WatchlistAlert],
    settings: dict[str, dict],
    quotes: dict[str, prices.SymbolQuote],
    day: date,
    display_name: Optional[str] = None,
    cost_price: Optional[float] = None,
) -> tuple[list[dict[str, Any]], list[WatchlistAlert], list[tuple[WatchlistAlert, Optional[float], bool]]]:
    """评估单个标的：返回到价触发的规则、通知候选、持有收益率步进状态更新（不写库）。

    `display_name` 由调用方用 `NameIndex` 解析好传进来（快照优先 → 反查链 → symbol）；
    缺省回落到快照/symbol，行为与调用约定前一致。
    """
    quote = quotes.get(target.symbol)
    if quote is None or quote.latest is None:
        return [], [], []

    display_name = display_name or target.name or target.symbol
    as_of = quote.as_of or day
    candidates: list[dict[str, Any]] = []
    fired: list[WatchlistAlert] = []
    state_updates: list[tuple[WatchlistAlert, Optional[float], bool]] = []

    for alert_type in rules.PRICE_TYPES:
        rule = target_rules.get(alert_type)
        if rule is None or not rule.is_active:
            continue
        if not rules.price_triggered(alert_type, quote.latest, float(rule.threshold_value)):
            continue
        title, body = rules.price_message(display_name, alert_type, quote.latest, float(rule.threshold_value))
        candidates.append(_candidate(title, body, rules.PRICE_LEVEL, target.symbol, f'price:{rule.id}', as_of))
        fired.append(rule)

    pct_cfg = _effective_magnitude(target_rules.get(rules.ALERT_CHANGE_PCT), settings[rules.ALERT_CHANGE_PCT])
    if pct_cfg is not None:
        pct = rules.change_pct(quote.latest, quote.prev)
        if rules.pct_triggered(pct, pct_cfg['threshold_value']):
            title, body = rules.pct_message(display_name, pct, pct_cfg['threshold_value'], as_of)
            candidates.append(_candidate(title, body, pct_cfg['level'], target.symbol, 'pct', as_of))

    rise_cfg = _effective_magnitude(target_rules.get(rules.ALERT_CHANGE_UP), settings[rules.ALERT_CHANGE_UP])
    if rise_cfg is not None:
        pct = rules.change_pct(quote.latest, quote.prev)
        if rules.pct_up_triggered(pct, rise_cfg['threshold_value']):
            title, body = rules.rise_message(display_name, pct, rise_cfg['threshold_value'], as_of)
            candidates.append(_candidate(title, body, rise_cfg['level'], target.symbol, 'pct_up', as_of))

    drawdown_cfg = _effective_magnitude(target_rules.get(rules.ALERT_DRAWDOWN), settings[rules.ALERT_DRAWDOWN])
    if drawdown_cfg is not None:
        drawdown = rules.drawdown_pct(quote.latest, quote.window_high)
        if rules.drawdown_triggered(drawdown, drawdown_cfg['threshold_value']):
            window = int(drawdown_cfg['window_days'] or 60)
            title, body = rules.drawdown_message(display_name, drawdown, drawdown_cfg['threshold_value'], window, as_of)
            candidates.append(
                _candidate(title, body, drawdown_cfg['level'], target.symbol, 'dd', rules.weekly_anchor(as_of))
            )

    candidates.extend(
        _evaluate_holding_returns(target, target_rules, display_name, quote, as_of, cost_price, state_updates)
    )
    return candidates, fired, state_updates


def _evaluate_holding_returns(
    target: AlertTarget,
    target_rules: dict[str, WatchlistAlert],
    display_name: str,
    quote: prices.SymbolQuote,
    as_of: date,
    cost_price: Optional[float],
    state_updates: list[tuple[WatchlistAlert, Optional[float], bool]],
) -> list[dict[str, Any]]:
    """持有收益率提醒（逐标的）：首次越线提醒一次，之后按 `step_pct` 步进再次提醒。"""
    candidates: list[dict[str, Any]] = []
    ret = rules.holding_return_pct(quote.latest, cost_price)
    for alert_type in rules.HOLDING_RETURN_TYPES:
        rule = target_rules.get(alert_type)
        if rule is None or not rule.is_active or ret is None:
            continue
        threshold = float(rule.threshold_value)
        if not rules.holding_return_triggered(alert_type, ret, threshold):
            if rule.last_triggered_value is not None:
                state_updates.append((rule, None, False))
            continue
        step = float(rule.step_pct) if rule.step_pct is not None else None
        if not rules.holding_return_should_fire(alert_type, ret, threshold, step, rule.last_triggered_value):
            continue
        title, body = rules.holding_return_message(
            display_name, alert_type, ret, threshold, float(quote.latest), float(cost_price), step, as_of
        )
        direction = 'up' if alert_type == rules.ALERT_HOLDING_RETURN_UP else 'down'
        bucket = int((abs(ret) - abs(threshold)) // step) if step and step > 0 else 0
        suffix = f'hr_{direction}:{rule.id}:{bucket}'
        candidates.append(_candidate(title, body, rules.HOLDING_RETURN_LEVEL, target.symbol, suffix, as_of))
        state_updates.append((rule, ret, True))
    return candidates


def _effective_magnitude(rule: Optional[WatchlistAlert], family_cfg: dict) -> Optional[dict[str, Any]]:
    """幅度类生效口径：逐标的规则优先（停用即关），否则看家庭默认。"""
    if rule is not None:
        if not rule.is_active:
            return None
        return {
            'threshold_value': float(rule.threshold_value),
            'window_days': family_cfg['window_days'],
            'level': family_cfg['level'],
        }
    if not family_cfg['is_enabled']:
        return None
    return {
        'threshold_value': family_cfg['threshold_value'],
        'window_days': family_cfg['window_days'],
        'level': family_cfg['level'],
    }


def _candidate(title: str, body: str, level: str, symbol: str, suffix: str, anchor: date) -> dict[str, Any]:
    """通知候选：去重键 = 来源:标的:锚点（锚点是行情日期 / 周锚点，不是「今天」）。

    用行情日期而不是「今天」：同一份行情跨天不重复提醒（周末看周五的跌幅，
    周一不会被同一条数据再提醒一次）。
    """
    return {
        'level': level,
        'category': rules.NOTIFICATION_CATEGORY,
        'title': title,
        'body': body,
        'dedup_key': notification_service.build_dedup_key(
            NotificationSourceType.WATCHLIST_ALERT.value, f'{symbol}:{suffix}', anchor
        ),
        'source_type': NotificationSourceType.WATCHLIST_ALERT.value,
        'source_key': symbol,
    }
