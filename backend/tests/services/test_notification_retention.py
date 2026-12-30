# -*- coding: utf-8 -*-
"""归档保留期回归：90 天清理只删已读/过期提醒，待办与未读未过期提醒不动；接入日跑 job。"""

from datetime import datetime, timedelta

from app.domains.families.models import Family
from app.domains.notification.models import Notification
from app.services.notification import notification_retention as retention
from app.services.sync.jobs.watchlist_alert_job import WatchlistAlertJob


def _row(family_id=1, source_type='watchlist_alert', created_at=None, is_read=False, key='k1'):
    return Notification(
        family_id=family_id,
        level='P1',
        category='watchlist' if source_type != 'advisor_rebalance' else 'rebalance',
        title='测试',
        body='',
        dedup_key=key,
        source_type=source_type,
        source_key='SH600519',
        is_read=is_read,
        created_at=created_at or datetime.now(),
    )


def test_purge_old_keeps_todo_unread_and_recent(db):
    now = datetime(2026, 12, 19, 12, 0, 0)
    old = now - timedelta(days=retention.RETENTION_DAYS + 1)
    recent = now - timedelta(days=10)
    rows = [
        _row(created_at=old, is_read=True, key='old-read'),
        _row(created_at=old, is_read=False, key='old-expired'),
        _row(source_type='advisor_rebalance', created_at=old, is_read=True, key='old-todo'),
        _row(source_type='custom_unknown', created_at=old, is_read=False, key='old-unknown-unread'),
        _row(created_at=recent, is_read=True, key='recent-read'),
        _row(family_id=2, created_at=old, is_read=True, key='other-family'),
    ]
    db.add_all(rows)
    db.flush()

    deleted = retention.purge_old(db, 1, now=now)
    assert deleted == 2
    keys = {r.dedup_key for r in db.query(Notification).all()}
    assert 'old-read' not in keys and 'old-expired' not in keys
    assert {'old-todo', 'old-unknown-unread', 'recent-read', 'other-family'} <= keys


def test_watchlist_alert_job_purges_old_notifications(db):
    now = datetime.now()
    if db.query(Family.id).filter(Family.id == 1).first() is None:
        db.add(Family(id=1, name='家庭1'))
        db.flush()
    db.add_all(
        [
            _row(created_at=now - timedelta(days=100), is_read=True, key='old-read'),
            _row(source_type='advisor_rebalance', created_at=now - timedelta(days=100), is_read=True, key='old-todo'),
        ]
    )
    db.commit()

    result = WatchlistAlertJob(db).run()
    assert result['status'] == 'success'
    assert result['stats']['notifications_purged'] == 1
    keys = {r.dedup_key for r in db.query(Notification).all()}
    assert 'old-read' not in keys and 'old-todo' in keys
