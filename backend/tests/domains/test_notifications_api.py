# -*- coding: utf-8 -*-
"""站内通知只读统计端点回归（docs/design/notifications-ia.md §13.3）。

`unread-count` 与列表响应都要带 `watchlist_alert_unread_count`，且原有
`unread_count` 口径不变——前端页签徽章只做只读展示，不另写一套计数。
"""

from app.services import notification_service as ns


def _emit_watchlist(db, source_key='519690'):
    ns.emit_many(
        db,
        1,
        [
            {
                'level': 'P1',
                'category': 'watchlist',
                'title': '到价提醒：招商中证白酒',
                'body': '现价触及你设的线。不是买卖建议。',
                'dedup_key': ns.build_dedup_key('watchlist_alert', source_key),
                'source_type': 'watchlist_alert',
                'source_key': source_key,
            }
        ],
    )


def _emit_strategy(db, source_key='519690:trend_following'):
    ns.emit_many(
        db,
        1,
        [
            {
                'level': 'P1',
                'category': 'strategy',
                'title': '趋势跟踪：交银优择 C 跌破长期线',
                'body': '单位净值跌破 60 日线。不是买卖建议。',
                'dedup_key': ns.build_dedup_key('strategy_signal', source_key),
                'source_type': 'strategy_signal',
                'source_key': source_key,
            }
        ],
    )


def test_unread_count_endpoint_carries_watchlist_alert_count(client, db):
    _emit_watchlist(db, '519690')
    _emit_watchlist(db, '110020')
    _emit_strategy(db)
    db.commit()

    data = client.get('/api/notifications/unread-count/').get_json()['data']
    assert data['unread_count'] == 3
    assert data['watchlist_alert_unread_count'] == 2


def test_list_endpoint_carries_same_watchlist_alert_count(client, db):
    _emit_watchlist(db, '519690')
    _emit_strategy(db)
    db.commit()

    data = client.get('/api/notifications/').get_json()['data']
    assert data['unread_count'] == 2
    assert data['watchlist_alert_unread_count'] == 1


def test_empty_family_returns_zero(client, db):
    data = client.get('/api/notifications/unread-count/').get_json()['data']
    assert data['unread_count'] == 0
    assert data['watchlist_alert_unread_count'] == 0


def test_mark_all_read_clears_watchlist_alert_count(client, db):
    _emit_watchlist(db, '519690')
    db.commit()
    assert client.post('/api/notifications/read-all/').status_code == 200
    data = client.get('/api/notifications/unread-count/').get_json()['data']
    assert data['unread_count'] == 0
    assert data['watchlist_alert_unread_count'] == 0
