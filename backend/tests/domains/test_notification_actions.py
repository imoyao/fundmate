# -*- coding: utf-8 -*-
"""消息删除 / 停止提醒规则 / 清空归档回归（2026-12-19 消息中心删除设计）。

口径：
1. 删消息只删消息（含折叠组），不默认删规则；
2. 停规则是独立显式动作：到价/持有收益率删规则行，幅度类单标的停用，家庭默认写停用覆盖行；
3. 待办不可删（422）；越权/不存在 404；
4. 清空归档只删已读/过期提醒，待办与未读提醒不动。
"""

from datetime import datetime, timedelta

from app.domains.notification.models import Notification
from app.domains.watchlist.models import WatchlistAlert, WatchlistAlertSettings, WatchlistItem
from app.services.alerts.business_key import canonical_identity
from app.services.notification import notification_service as ns


def _item(db, family_id=1, symbol='SH600519', status='WATCHING'):
    row = WatchlistItem(
        family_id=family_id,
        symbol=symbol,
        name='贵州茅台',
        market='CN_A',
        asset_type='stock',
        venue='EXCHANGE',
        status=status,
    )
    db.add(row)
    db.flush()
    return row


def _alert(db, item, alert_type, threshold, *, is_active=True):
    """造规则行：业务键取自自选行（#3854 起规则不再要求 item_id）。"""
    symbol, market, venue, asset_type = canonical_identity(item.symbol, item.market, item.venue, item.asset_type)
    row = WatchlistAlert(
        item_id=item.id,
        family_id=item.family_id,
        symbol=symbol,
        market=market,
        venue=venue,
        asset_type=asset_type,
        alert_type=alert_type,
        threshold_value=threshold,
        is_active=is_active,
    )
    db.add(row)
    db.flush()
    return row


def _family_default(db, family_id, alert_type='CHANGE_PCT', threshold=5.0, enabled=True):
    row = WatchlistAlertSettings(
        family_id=family_id, alert_type=alert_type, is_enabled=enabled, threshold_value=threshold
    )
    db.add(row)
    db.flush()
    return row


def _emit(
    db,
    family_id=1,
    *,
    symbol='SH600519',
    suffix='price:1',
    title='提醒',
    is_read=False,
    created_at=None,
    anchor='2026-12-19',
):
    ns.emit_many(
        db,
        family_id,
        [
            {
                'level': 'P1',
                'category': 'watchlist',
                'title': title,
                'body': '规则触发的客观陈述。',
                'dedup_key': f'watchlist_alert:{symbol}:{suffix}:{anchor}',
                'source_type': 'watchlist_alert',
                'source_key': symbol,
            }
        ],
    )
    row = (
        db.query(Notification)
        .filter(
            Notification.family_id == family_id,
            Notification.source_key == symbol,
        )
        .order_by(Notification.id.desc())
        .first()
    )
    if is_read:
        row.is_read = True
    if created_at is not None:
        row.created_at = created_at
    db.flush()
    return row


def _emit_todo(db, family_id=1, source_key='P001'):
    ns.emit_many(
        db,
        family_id,
        [
            {
                'level': 'P0',
                'category': 'rebalance',
                'title': '调仓待办',
                'body': '请确认。',
                'dedup_key': f'advisor_rebalance:rebalance:{source_key}',
                'source_type': 'advisor_rebalance',
                'source_key': source_key,
            }
        ],
    )
    return (
        db.query(Notification)
        .filter(Notification.family_id == family_id, Notification.source_type == 'advisor_rebalance')
        .first()
    )


def test_list_context_resolves_item_rule_family_rule_and_holding(client, db):
    item = _item(db, status='WATCHING')
    family_item = _item(db, symbol='SH600036', status='WATCHING')
    quote_rule = _alert(db, item, 'PRICE_UP', 1500.0)
    _family_default(db, 1, 'CHANGE_PCT', 5.0, True)
    price_msg = _emit(db, suffix=f'price:{quote_rule.id}', title='到价')
    pct_msg = _emit(db, suffix='pct', symbol=family_item.symbol, title='跌幅')
    other_msg = _emit(db, suffix='pct', symbol='SZ000001', title='无自选')
    price_id, pct_id, other_id = price_msg.id, pct_msg.id, other_msg.id
    item_id = item.id
    db.commit()

    items = {i['id']: i for i in client.get('/api/notifications/').get_json()['data']['items']}
    price_ctx = items[price_id]['context']
    assert price_ctx['in_watchlist'] is True
    assert price_ctx['is_held'] is False
    assert price_ctx['rule']['scope'] == 'item'
    assert price_ctx['rule']['rule_id'] == quote_rule.id
    assert price_ctx['rule']['can_stop'] is True
    assert '到价提醒' in price_ctx['rule']['label']

    pct_ctx = items[pct_id]['context']
    assert pct_ctx['rule']['scope'] == 'family'
    assert pct_ctx['rule']['can_stop'] is True
    assert '不影响其他标的' in pct_ctx['rule']['stop_label']

    # 已移出自选：不再给可停用入口
    assert items[other_id]['context']['in_watchlist'] is False
    assert items[other_id]['context']['rule']['can_stop'] is False

    # 持仓中（自选状态 HOLDING）要在确认条提示
    db.query(WatchlistItem).filter(WatchlistItem.id == item_id).update({'status': 'HOLDING'})
    db.commit()
    items = {i['id']: i for i in client.get('/api/notifications/').get_json()['data']['items']}
    assert items[price_id]['context']['is_held'] is True


def test_delete_message_removes_whole_group_and_does_not_touch_rule(client, db):
    item = _item(db)
    rule = _alert(db, item, 'PRICE_UP', 1500.0)
    rule_id = rule.id
    first = _emit(db, suffix=f'price:{rule_id}', title='未读1', anchor='2026-12-18')
    second = _emit(db, suffix=f'price:{rule_id}', title='未读2', anchor='2026-12-19')
    read_msg = _emit(db, suffix=f'price:{rule_id}', title='已读', anchor='2026-12-17')
    read_msg.is_read = True
    other = _emit(db, suffix='pct', symbol='SZ000001', title='别的标的')
    first_id, second_id, read_id, other_id = first.id, second.id, read_msg.id, other.id
    db.commit()

    resp = client.delete(f'/api/notifications/{first_id}/')
    assert resp.status_code == 200
    assert resp.get_json()['data']['deleted'] == 2
    db.expire_all()
    ids = {r.id for r in db.query(Notification).all()}
    assert first_id not in ids and second_id not in ids
    assert read_id in ids and other_id in ids
    # 删消息不默认删规则
    assert db.query(WatchlistAlert).filter(WatchlistAlert.id == rule_id).first() is not None


def test_delete_todo_rejected_and_cross_family_hidden(client, db):
    todo = _emit_todo(db)
    foreign = _emit(db, family_id=2, title='别的家庭')
    todo_id, foreign_id = todo.id, foreign.id
    db.commit()
    assert client.delete(f'/api/notifications/{todo_id}/').status_code == 422
    assert client.delete(f'/api/notifications/{foreign_id}/').status_code == 404
    assert client.delete('/api/notifications/999999/').status_code == 404
    db.expire_all()
    assert db.query(Notification).filter(Notification.id == todo_id).first() is not None


def test_stop_rule_price_deletes_rule_and_keeps_message(client, db):
    item = _item(db)
    rule = _alert(db, item, 'PRICE_UP', 1500.0)
    rule_id = rule.id
    msg = _emit(db, suffix=f'price:{rule_id}')
    msg_id = msg.id
    db.commit()

    resp = client.post(f'/api/notifications/{msg_id}/stop-rule/')
    assert resp.status_code == 200
    data = resp.get_json()['data']
    assert data['stopped'] is True and data['deleted'] is True and data['scope'] == 'item'
    db.expire_all()
    assert db.query(WatchlistAlert).filter(WatchlistAlert.id == rule_id).first() is None
    assert db.query(Notification).filter(Notification.id == msg_id).first() is not None
    # 重复关闭：规则已没了，明确 422 而不是假装成功
    assert client.post(f'/api/notifications/{msg_id}/stop-rule/').status_code == 422


def test_stop_rule_magnitude_item_disables_instead_of_deleting(client, db):
    item = _item(db)
    rule = _alert(db, item, 'CHANGE_PCT', 3.0)
    msg = _emit(db, suffix='pct')
    db.commit()

    resp = client.post(f'/api/notifications/{msg.id}/stop-rule/')
    assert resp.status_code == 200
    assert resp.get_json()['data']['deleted'] is False
    db.expire_all()
    row = db.query(WatchlistAlert).filter(WatchlistAlert.id == rule.id).first()
    assert row is not None and row.is_active is False


def test_stop_rule_family_scope_writes_inactive_override_without_quota(client, db, monkeypatch):
    item = _item(db)
    other = _item(db, symbol='SZ000001')
    _family_default(db, 1, 'CHANGE_PCT', 5.0, True)
    msg = _emit(db, suffix='pct')
    db.commit()

    def _boom(*args, **kwargs):
        raise AssertionError('停止提醒不得走新增配额校验')

    monkeypatch.setattr('app.services.alerts.quota.ensure_can_add', _boom)
    resp = client.post(f'/api/notifications/{msg.id}/stop-rule/')
    assert resp.status_code == 200
    data = resp.get_json()['data']
    assert data['scope'] == 'family'
    db.expire_all()
    override = db.query(WatchlistAlert).filter(WatchlistAlert.item_id == item.id).one()
    assert override.alert_type == 'CHANGE_PCT'
    assert override.is_active is False
    assert override.threshold_value == 5.0
    # 其他自选不写覆盖行；家庭默认仍开启
    assert db.query(WatchlistAlert).filter(WatchlistAlert.item_id == other.id).count() == 0
    settings = db.query(WatchlistAlertSettings).filter(WatchlistAlertSettings.family_id == 1).one()
    assert settings.is_enabled is True


def test_clear_archive_deletes_only_read_or_expired_reminders(client, db):
    now = datetime.now()
    read_msg = _emit(db, suffix='pct', symbol='SH600001')
    read_msg.is_read = True
    expired_msg = _emit(db, suffix='pct', symbol='SH600002', created_at=now - timedelta(days=10))
    fresh_msg = _emit(db, suffix='pct', symbol='SH600003')
    todo = _emit_todo(db)
    foreign = _emit(db, family_id=2, symbol='SH600004')
    foreign.is_read = True
    read_id, expired_id, fresh_id, todo_id, foreign_id = (
        read_msg.id,
        expired_msg.id,
        fresh_msg.id,
        todo.id,
        foreign.id,
    )
    db.commit()

    resp = client.post('/api/notifications/clear-archive/')
    assert resp.status_code == 200
    assert resp.get_json()['data']['cleared'] == 2
    db.expire_all()
    remaining = {r.id for r in db.query(Notification).all()}
    assert read_id not in remaining and expired_id not in remaining
    assert fresh_id in remaining and todo_id in remaining and foreign_id in remaining
