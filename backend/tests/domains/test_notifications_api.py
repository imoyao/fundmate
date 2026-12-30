# -*- coding: utf-8 -*-
"""站内通知只读统计端点回归（docs/design/notifications-ia.md §13.3）。

`unread-count` 与列表响应都要带 `watchlist_alert_unread_count`，且原有
`unread_count` 口径不变——前端页签徽章只做只读展示，不另写一套计数。
"""

from datetime import datetime, timedelta

from app.domains.notification.models import Notification
from app.services.notification import notification_service as ns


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


def test_archive_count_matches_items_beyond_raw_window(client, db):
    """归档计数与列表必须来自同一折叠窗口（2026-12-19「归档 75 只看到 2 条」）。

    构造：更早的 300 个独立标的各 1 条已读策略信号（300 个归档分组）；最新的
    200 行都属于同一个标的（未读，折叠成 1 个提醒分组）。旧实现列表先按最新
    200 **原始行**截断再折叠，归档一条都看不到，counts 却按 500 行算出 300。
    """
    now = datetime.now()
    rows = [
        Notification(
            family_id=1,
            level='P1',
            category='strategy',
            title=f'旧信号 {i}',
            body='',
            dedup_key=f'old:{i}',
            source_type='strategy_signal',
            source_key=f'old{i}:trend_following',
            is_read=True,
            read_at=now,
            created_at=now - timedelta(days=30) + timedelta(seconds=i),
        )
        for i in range(300)
    ]
    rows.extend(
        Notification(
            family_id=1,
            level='P1',
            category='strategy',
            title='同一标的新提醒',
            body='',
            dedup_key=f'new:{i}',
            source_type='strategy_signal',
            source_key='same:trend_following',
            is_read=False,
            created_at=now - timedelta(seconds=200 - i),
        )
        for i in range(200)
    )
    db.add_all(rows)
    db.commit()

    data = client.get('/api/notifications/?limit=500').get_json()['data']
    archive_items = [i for i in data['items'] if i['is_read'] or i['expired']]
    assert data['counts']['archive'] == 300
    assert len(archive_items) == data['counts']['archive']
    assert data['counts']['fyi'] == 1
