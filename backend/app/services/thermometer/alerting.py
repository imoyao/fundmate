# -*- coding: utf-8 -*-
"""温度计提醒：只在「跨进/跨出极端档位」且「你确实持有相关产品」时发一条。

## 为什么不是「每天报一次温度」

温度每天都在动，日报式推送 30 天后必然被无视（用户对「数字在动」不敏感，对
「和我有关的变化」才敏感）。所以触发条件是**状态跃迁 + 有持仓**两个条件同时成立：

- 状态跃迁：只认「普通档 ↔ 极端档」（超高温/超低温）的跨越。40/60 这种中间
  切线每年穿几十次，推了等于噪音。
- 有持仓：家庭里没有任何产品绑定到该温度计时**不发**。这是本功能的立身之本——
  没买红利的人不该收到红利温度的推送。

## 去重

用 ``notification_service.build_dedup_key``（唯一真相源），业务键含温度计 key 与
目标档位：同一档位一天只留一条；第二天温度仍在同一档位则**不再重复**（档位没变）。
"""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Optional, Sequence

from loguru import logger

from app.core.notification_categories import NotificationCategory, NotificationSourceType
from app.services.notification import notification_service

#: 极端档位：进入/离开才提醒
EXTREME_ZONES = {'超高温', '超低温'}
#: 进入极端档位的优先级：需要用户当场看一眼
LEVEL_ON_ENTER_EXTREME = 'P1'
LEVEL_ON_LEAVE_EXTREME = 'P2'


def _previous_zone(trend: Sequence[float]) -> Optional[str]:
    """上一交易日的档位（趋势末位是当前值，故取倒数第二位）。"""
    if len(trend) < 2:
        return None
    from app.services.thermometer.registry import zone_label

    return zone_label(trend[-2])


def _transition(prev: Optional[str], zone: str) -> tuple[bool, bool]:
    """(是否进入极端, 是否离开极端)。普通档位之间互切不算事件。"""
    entered = zone in EXTREME_ZONES and prev not in EXTREME_ZONES
    left = prev in EXTREME_ZONES and zone not in EXTREME_ZONES
    return entered, left


def _candidate(
    card: Dict[str, Any],
    prev: str,
    zone: str,
    bound: Sequence[Dict[str, Any]],
    entered: bool,
    day: Optional[date],
) -> Dict[str, Any]:
    """一条跨档通知（客观陈述，不含投资建议措辞）。"""
    value = card['value']
    names = (card.get('bound') or {}).get('names') or [p.get('name') for p in bound[:3]]
    body = (
        f'{len(bound)} 个产品与该温度计相关：{"、".join(str(n) for n in names[:3])}。'
        f'当前 {value:.0f}（{zone}，区间 {card.get("zone_range") or "?"}），上一交易日为 {prev}。'
    )
    delta = card.get('delta_30d')
    if delta is not None:
        body += f'较 30 个交易日前 {delta:+.1f}。'
    return {
        'level': LEVEL_ON_ENTER_EXTREME if entered else LEVEL_ON_LEAVE_EXTREME,
        'category': NotificationCategory.STRATEGY.value,
        'title': f'{card.get("name")}进入{zone}（{value:.0f}）',
        'body': body,
        'source_type': NotificationSourceType.THERMOMETER_SHIFT.value,
        'source_key': card.get('key'),
        'dedup_key': notification_service.build_dedup_key(
            NotificationSourceType.THERMOMETER_SHIFT.value, f'{card.get("key")}:{zone}', day
        ),
    }


def build_candidates(
    cards: Sequence[Dict[str, Any]],
    products_by_key: Dict[str, List[Dict[str, Any]]],
    day: Optional[date] = None,
) -> List[Dict[str, Any]]:
    """把「跨档 + 有持仓」翻成通知候选（纯函数，不写库，可单测）。"""
    candidates: List[Dict[str, Any]] = []
    for card in cards:
        bound = products_by_key.get(card.get('key')) or []
        value = card.get('value')
        zone = card.get('zone') or ''
        if not bound or value is None or not zone:
            continue
        prev = _previous_zone(card.get('trend') or [])
        if prev is None or prev == zone:
            continue
        entered, left = _transition(prev, zone)
        if not (entered or left):
            continue
        candidates.append(_candidate(card, prev, zone, bound, entered, day))
    return candidates


def emit_alerts(
    db,
    family_id: int,
    cards: Sequence[Dict[str, Any]],
    products: Sequence[Dict[str, Any]],
) -> int:
    """写入站内通知，返回新建条数。异常向上抛，由视图层决定是否降级展示。"""
    if not cards or not products:
        return 0
    by_key: Dict[str, List[Dict[str, Any]]] = {}
    for product in products:
        by_key.setdefault(product['key'], []).append(product)
    candidates = build_candidates(cards, by_key)
    if not candidates:
        return 0
    created = notification_service.emit_many(db, family_id, candidates)
    if created:
        logger.info(f'温度计提醒：新建 {created} 条（家庭 {family_id}）')
    return created
