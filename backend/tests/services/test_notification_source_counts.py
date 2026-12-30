# -*- coding: utf-8 -*-
"""自选提醒未读触发数回归（docs/design/notifications-ia.md §13.3）。

判据是「只读、与未读同源」：

1. 只数 `source_type='watchlist_alert'` 的未读组，其它来源不计入；
2. 同业务键跨天折叠后只算 1 组（复用 presenter 的 collapse，不另算一套）；
3. 已读、过期都不计；家庭隔离（B 家庭看不到 A 家庭）；
4. 不写库：反复调用后通知表内容不变。
"""

from datetime import datetime, timedelta

from app.services.notification import notification_service as ns
from app.services.notification import notification_source_counts as nsc


def _watchlist(source_key='519690', day=None):
    return {
        'level': 'P1',
        'category': 'watchlist',
        'title': '到价提醒：招商中证白酒',
        'body': '现价触及你设的线。不是买卖建议。',
        'dedup_key': ns.build_dedup_key('watchlist_alert', source_key, day),
        'source_type': 'watchlist_alert',
        'source_key': source_key,
    }


def _strategy(source_key='519690:trend_following', day=None):
    return {
        'level': 'P1',
        'category': 'strategy',
        'title': '趋势跟踪：交银优择 C 跌破长期线',
        'body': '单位净值跌破 60 日线。不是买卖建议。',
        'dedup_key': ns.build_dedup_key('strategy_signal', source_key, day),
        'source_type': 'strategy_signal',
        'source_key': source_key,
    }


def test_only_watchlist_alerts_are_counted(db):
    ns.emit_many(db, 1, [_watchlist(), _strategy()])
    assert nsc.watchlist_alert_unread_count(db, 1) == 1


def test_same_symbol_collapses_to_one_group(db):
    for day in (1, 2, 3):
        ns.emit_many(db, 1, [_watchlist(day=datetime(2026, 12, day).date())])
    assert nsc.watchlist_alert_unread_count(db, 1) == 1


def test_two_symbols_count_two(db):
    ns.emit_many(db, 1, [_watchlist('519690'), _watchlist('110020')])
    assert nsc.watchlist_alert_unread_count(db, 1) == 2


def test_read_and_expired_are_excluded(db):
    ns.emit_many(db, 1, [_watchlist('519690'), _watchlist('110020')])
    rows = ns.list_notifications(db, 1)
    ns.mark_read(db, 1, rows[0].id)
    old = ns.list_notifications(db, 1, unread_only=True)[0]
    old.created_at = datetime.now() - timedelta(days=8)
    db.flush()
    assert nsc.watchlist_alert_unread_count(db, 1) == 0


def test_family_isolation(db):
    ns.emit_many(db, 1, [_watchlist()])
    assert nsc.watchlist_alert_unread_count(db, 2) == 0


def test_count_is_read_only(db):
    ns.emit_many(db, 1, [_watchlist()])
    before = [row.is_read for row in ns.list_notifications(db, 1)]
    assert nsc.watchlist_alert_unread_count(db, 1) == 1
    assert nsc.watchlist_alert_unread_count(db, 1) == 1
    after = [row.is_read for row in ns.list_notifications(db, 1)]
    assert after == before
