# -*- coding: utf-8 -*-
"""温度计提醒：只在「极端档跨越 + 有绑定产品」时生成候选。"""

from datetime import date

from app.core.notification_categories import NotificationSourceType
from app.services.thermometer import alerting


def _card(value, trend, zone='超高温', key='dividend', name='红利温度', bound_names=('红利A',)):
    return {
        'key': key,
        'name': name,
        'value': value,
        'zone': zone,
        'trend': trend,
        'delta_30d': 1.2,
        'zone_range': '80-100',
        'bound': {'count': len(bound_names), 'names': list(bound_names)},
    }


def test_no_alert_without_bound_products():
    """没买红利的人不该收到红利温度推送——这是本功能存在的理由。"""
    assert alerting.build_candidates([_card(90, [70, 90])], {}) == []


def test_alert_when_entering_extreme_zone():
    candidates = alerting.build_candidates(
        [_card(90, [75, 90])], {'dividend': [{'name': '红利A'}]}, day=date(2026, 12, 11)
    )
    assert len(candidates) == 1
    item = candidates[0]
    assert item['level'] == 'P1'
    assert item['source_type'] == NotificationSourceType.THERMOMETER_SHIFT.value
    assert item['dedup_key'] == 'thermometer_shift:dividend:超高温:2026-12-11'
    assert '红利温度进入超高温' in item['title']
    assert '红利A' in item['body']


def test_alert_when_leaving_extreme_zone_is_lower_priority():
    candidates = alerting.build_candidates([_card(55, [85, 55], zone='中温')], {'dividend': [{'name': '红利A'}]})
    assert len(candidates) == 1
    assert candidates[0]['level'] == 'P2'


def test_no_alert_for_ordinary_boundary_crossing():
    """40/60 这类中间切线每年穿几十次，推了等于噪音。"""
    card = _card(62, [58, 62], zone='高温')
    assert alerting.build_candidates([card], {'dividend': [{'name': '红利A'}]}) == []


def test_no_alert_when_zone_unchanged():
    card = _card(91, [90, 91], zone='超高温')
    assert alerting.build_candidates([card], {'dividend': [{'name': '红利A'}]}) == []


def test_no_alert_without_enough_history():
    """只有一天数据时判不出「跨档」，不得假设上一档是 0。"""
    card = _card(90, [90], zone='超高温')
    assert alerting.build_candidates([card], {'dividend': [{'name': '红利A'}]}) == []


def test_dedup_key_is_stable_across_calls_same_day():
    card = _card(90, [75, 90], zone='超高温')
    day = date(2026, 12, 11)
    first = alerting.build_candidates([card], {'dividend': [{'name': '红利A'}]}, day=day)
    second = alerting.build_candidates([card], {'dividend': [{'name': '红利A'}]}, day=day)
    assert first[0]['dedup_key'] == second[0]['dedup_key']
