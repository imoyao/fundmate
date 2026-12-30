# -*- coding: utf-8 -*-
"""站内消息呈现层回归（设计文档 `docs/design/notifications-ia.md`）。

覆盖的判据都是**契约**，不是实现细节：

1. 没有落地页的消息不允许产生未读（拒发）；
2. 未登记的 `source_type` / category 分叉，一律拒发；
3. 同业务键折叠，但未读与已读不互相吞并；
4. 过期（`ttl_days`）不计未读——「58 条积压」的根治手段；
5. 待办不折叠、不进「全部已读」——它的终态是「处理完」。
"""

from datetime import datetime, timedelta

from app.core import message_specs as ms
from app.services.notification import notification_presenter as np
from app.services.notification import notification_service as ns


def _cand(
    *, source_type='strategy_signal', source_key='519690:trend_following', category='strategy', level='P1', day=None
):
    return {
        'level': level,
        'category': category,
        'title': '趋势跟踪：交银优择 C 跌破长期线',
        'body': '按 2026-12-14 的净值 3.8228（60 日线 4.5282）判定。不是买卖建议。',
        'dedup_key': ns.build_dedup_key(source_type, source_key, day),
        'source_type': source_type,
        'source_key': source_key,
    }


def test_registry_covers_every_source_type():
    """枚举里每一个 source_type 都必须有契约，否则导入期就该炸。"""
    assert set(ms.MESSAGE_SPECS) == set(ms.NotificationSourceType)


def test_strategy_path_carries_symbol_and_code():
    assert ms.action_path('strategy_signal', '519690:trend_following') == (
        '/asset/strategies?symbol=519690&strategy=trend_following'
    )


def test_subject_label_keeps_short_name_and_appends_code():
    """名称够长只放名称；名称缺失退回代码（§6）。"""
    assert ms.subject_label('交银优择灵活配置混合C', '519690') == '交银优择灵活配置混合C'
    assert ms.subject_label('', '511010') == '511010'
    assert ms.subject_label('纳指', '513100') == '纳指（513100）'


def test_validate_rejects_unregistered_source_type():
    ok, rejected = np.validate_candidates([_cand(source_type='not_a_real_type')])
    assert ok == []
    assert len(rejected) == 1


def test_validate_rejects_category_mismatch():
    """注册表说 strategy，候选却写 system——口径已分叉，不能再发。"""
    ok, rejected = np.validate_candidates([_cand(category='system')])
    assert ok == []
    assert '不一致' in rejected[0]


def test_validate_rejects_candidate_without_landing_page():
    """没有业务键 ⇒ 构造不出落地页 ⇒ 不允许产生未读。"""
    ok, rejected = np.validate_candidates([_cand(source_type='watchlist_alert', source_key='', category='watchlist')])
    assert ok == []
    assert '落地页' in rejected[0]


def test_emit_skips_violating_candidate(db):
    """违例候选一条都不落库：宁可不提醒，也不制造一条点不开的消息。"""
    assert ns.emit_many(db, 1, [_cand(source_type='not_a_real_type')]) == 0
    assert ns.total_count(db, 1) == 0


def test_collapse_same_business_key(db):
    """同一标的连续三天跃迁 → 列表 1 条、collapse_count=3、未读组数=1。"""
    for day in (1, 2, 3):
        ns.emit_many(db, 1, [_cand(day=datetime(2026, 12, day).date())])
    items = np.collapse(ns.list_notifications(db, 1))
    assert len(items) == 1
    assert items[0]['collapse_count'] == 3
    assert np.unread_count(db, 1) == 1


def test_collapse_does_not_swallow_unread(db):
    """同键「一条已读 + 一条未读」必须仍是两条：并成一条已读会让未读凭空消失。"""
    ns.emit_many(db, 1, [_cand(day=datetime(2026, 12, 10).date())])
    ns.mark_read(db, 1, ns.list_notifications(db, 1)[0].id)
    ns.emit_many(db, 1, [_cand(day=datetime(2026, 12, 11).date())])
    assert len(np.collapse(ns.list_notifications(db, 1))) == 2
    assert np.unread_count(db, 1) == 1


def test_expired_rows_are_not_counted(db):
    """超过 ttl_days 的提醒不计未读（策略信号 ttl=7）：这是 58 条积压的根因治理。"""
    ns.emit_many(db, 1, [_cand()])
    row = ns.list_notifications(db, 1)[0]
    row.created_at = datetime.now() - timedelta(days=8)
    db.flush()
    assert np.unread_count(db, 1) == 0
    assert np.banner_notification(db, 1) is None


def test_todo_never_collapses(db):
    """待办逐条列：合并会藏掉其中一件。"""
    for symbol in ('600519', '000858'):
        ns.emit_many(
            db,
            1,
            [_cand(source_type='dividend_tax_pending', source_key=symbol, category='system', level='P0')],
        )
    assert len(np.collapse(ns.list_notifications(db, 1))) == 2


def test_mark_all_read_excludes_todo(db):
    """「全部已读」只清提醒；待办仍在，红点不该回到 0。"""
    ns.emit_many(db, 1, [_cand()])
    ns.emit_many(
        db,
        1,
        [_cand(source_type='dividend_tax_pending', source_key='600519', category='system', level='P0')],
    )
    assert ns.mark_all_read(db, 1) == 1
    assert np.unread_count(db, 1) == 1
