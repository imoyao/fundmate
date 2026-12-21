# -*- coding: utf-8 -*-
"""家庭提醒默认口径（按类型一行；缺行由代码默认值补齐）。

从 `alerts.service` 拆出（#3854）：扫描 / 一览 / 消息上下文三处都要读它，
留在 `service` 里会让 `service ↔ scan` 互相 import（循环）。本模块只依赖
`alerts.rules` 与模型，四个调用方都可以直接 import。
"""

from __future__ import annotations

from typing import Any, Sequence

from sqlalchemy.orm import Session

from app.domains.watchlist.models import WatchlistAlertSettings
from app.services.alerts import rules


def get_settings(db: Session, family_id: int) -> dict[str, dict]:
    """家庭提醒默认口径：库里有用户改过的行就覆盖，缺行用代码默认值补齐。

    返回 `{alert_type: {is_enabled, threshold_value, window_days, level, is_customized}}`。
    `is_customized` 让前端能区分「这是系统默认」与「用户设过」——用户没设过的东西
    不该显示成他设的。
    """
    rows = db.query(WatchlistAlertSettings).filter(WatchlistAlertSettings.family_id == family_id).all()
    stored = {r.alert_type: r for r in rows}
    result: dict[str, dict] = {}
    for alert_type, defaults in rules.DEFAULT_SETTINGS.items():
        row = stored.get(alert_type)
        result[alert_type] = {
            'alert_type': alert_type,
            'is_enabled': bool(row.is_enabled) if row else defaults['is_enabled'],
            'threshold_value': float(row.threshold_value) if row else defaults['threshold_value'],
            'window_days': (row.window_days if row else defaults['window_days']),
            'level': defaults['level'],
            'is_customized': row is not None,
        }
    return result


def update_settings(db: Session, family_id: int, updates: Sequence[dict[str, Any]]) -> dict[str, dict]:
    """更新家庭默认口径（按类型 upsert）；只落「用户确实改过」的类型。"""
    existing = {
        r.alert_type: r
        for r in db.query(WatchlistAlertSettings).filter(WatchlistAlertSettings.family_id == family_id).all()
    }
    for item in updates:
        alert_type = rules.normalize_alert_type(item.get('alert_type', ''))
        if alert_type not in rules.MAGNITUDE_TYPES:
            raise ValueError('到价提醒是逐标的配置，不接受家庭默认值')
        threshold = rules.validate_threshold(alert_type, item.get('threshold_value'))
        window_days = rules.validate_window(item.get('window_days')) if alert_type == rules.ALERT_DRAWDOWN else None
        enabled = bool(item.get('is_enabled', False))
        row = existing.get(alert_type)
        if row is None:
            row = WatchlistAlertSettings(
                family_id=family_id,
                alert_type=alert_type,
                is_enabled=enabled,
                threshold_value=threshold,
                window_days=window_days,
            )
            db.add(row)
            existing[alert_type] = row
        else:
            row.is_enabled = enabled
            row.threshold_value = threshold
            row.window_days = window_days
    db.flush()
    return get_settings(db, family_id)
