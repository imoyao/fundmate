# -*- coding: utf-8 -*-
"""中欧财富/qiangungun 投资指南读取服务（探市「本周值得投」数据出口）。

数据只有一处来源：``market_single_values``（source='qiangungun_guide'，
由 TemperatureJob 每日落库；single 不被 cleanup 清理，历史可累积）与
``market_composites``（source='qiangungun_guide_signal'，周度信号 + 分档规则）。
本模块**纯只读**，不抓取、不写库。

语义纪律：``value`` 是「投资价值分」（高=相对更值得投），不是估值温度；
``label`` 是上游七档建议文案（谨慎/观望/中性谨慎/中性/中性乐观/看好/推荐）。
前端须按「投资分」呈现，不套温度档色标。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.domains.temperature.models import MarketComposite, MarketSingleValue

GUIDE_SOURCE = 'qiangungun_guide'
SIGNAL_SOURCE = 'qiangungun_guide_signal'


def get_latest_industry_score(db: Session) -> Optional[Dict[str, Any]]:
    """最新一日的行业投资分快照；无数据返回 None（前端「暂无数据」）。

    快照 = 最新 ``collected_at`` 当日全部行；``history_days`` 为该行业累积天数，
    ``change`` 为相对上一次快照的分数变化（上游每周更新，两次可能隔多日）。
    items 按 value 降序，NULL 最后。
    """
    latest_date = (
        db.query(func.max(MarketSingleValue.collected_at))
        .filter(MarketSingleValue.source == GUIDE_SOURCE, MarketSingleValue.stale.is_(False))
        .scalar()
    )
    if latest_date is None:
        return None

    rows = (
        db.query(MarketSingleValue)
        .filter(
            MarketSingleValue.source == GUIDE_SOURCE,
            MarketSingleValue.collected_at == latest_date,
            MarketSingleValue.stale.is_(False),
        )
        .order_by(MarketSingleValue.value.desc())
        .all()
    )
    counts: Dict[str, int] = dict(
        db.query(MarketSingleValue.name, func.count())
        .filter(MarketSingleValue.source == GUIDE_SOURCE, MarketSingleValue.stale.is_(False))
        .group_by(MarketSingleValue.name)
        .all()
    )

    items: List[Dict[str, Any]] = []
    for row in rows:
        prev = (
            db.query(MarketSingleValue.value)
            .filter(
                MarketSingleValue.source == GUIDE_SOURCE,
                MarketSingleValue.name == row.name,
                MarketSingleValue.collected_at < latest_date,
                MarketSingleValue.stale.is_(False),
            )
            .order_by(MarketSingleValue.collected_at.desc())
            .first()
        )
        prev_value = float(prev[0]) if prev and prev[0] is not None else None
        change = round(float(row.value) - prev_value, 2) if (prev_value is not None and row.value is not None) else None
        items.append(
            {
                'name': row.name,
                'score': float(row.value) if row.value is not None else None,
                'advice': row.label or '',
                'history_days': counts.get(row.name, 0),
                'change': change,
            }
        )

    return {
        'updated_at': str(latest_date),
        'items': items,
        'source': GUIDE_SOURCE,
    }


def get_latest_signal(db: Session) -> Optional[Dict[str, Any]]:
    """最新一期周度信号 + 分档规则；无数据返回 None。"""
    row = (
        db.query(MarketComposite)
        .filter(MarketComposite.source == SIGNAL_SOURCE, MarketComposite.stale.is_(False))
        .order_by(MarketComposite.collected_at.desc())
        .first()
    )
    if row is None:
        return None
    data = row.data or {}
    signal = data.get('signal') or {}
    return {
        'updated_at': str(row.collected_at),
        'title': signal.get('title'),
        'abstract': signal.get('abstract'),
        'synthesize_view': signal.get('synthesize_view'),
        'departure_date': signal.get('departure_date'),
        'current_work_day': signal.get('current_work_day'),
        'end_date': signal.get('end_date'),
        'param': data.get('param') or {},
        'source': SIGNAL_SOURCE,
    }
