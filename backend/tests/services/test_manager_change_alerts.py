# -*- coding: utf-8 -*-
"""基金经理变更事件提醒回归（#3982）。

守的是本卡最容易回退的六件事：

1. **默认关闭**：事件提醒是用户主动订阅的东西，默认开会在用户没预期时往提醒中心塞消息；
2. **逐标的订阅优先于家庭默认**（存在且停用 = 该标的关掉），与幅度类规则同一口径；
3. **事件从任期行确定性派生**：`end_date` 落窗口 = 离任、`start_date` 落窗口 = 新任，
   同一天合并成一条通知；窗口外的不报；
4. **幂等**：同一批任期行跑两次只落一条通知（锚点是**事件日期**，不是「今天」）；
5. **宁可漏报**：本地没有任期行的经理不产生事件（不用人员名单反推离任）；
6. **只订阅事件、没配行情规则时扫描照样跑**（此前 `refresh_alerts` 会在「没有规则」处
   提前返回，事件提醒会跟着一起被跳过）。
"""

from datetime import date, timedelta

import pytest

from app.domains.families.models import Family
from app.domains.funds.models import Fund, Manager, ManagerTenure
from app.domains.notification.models import Notification
from app.domains.watchlist.models import (
    WatchlistAlert,
    WatchlistEventSettings,
    WatchlistEventSubscription,
    WatchlistItem,
)
from app.services.alerts import events as event_cfg
from app.services.alerts import manager_change
from app.services.alerts import scan as alert_scan
from app.services.alerts.business_key import canonical_identity, item_identity

TODAY = date(2026, 12, 20)


def _ensure_family(db, family_id: int = 1) -> None:
    if db.query(Family.id).filter(Family.id == family_id).first() is None:
        db.add(Family(id=family_id, name=f'家庭{family_id}'))
        db.flush()


def _seed_fund(db, fund_code: str = '008924', name: str = '测试基金A') -> Fund:
    fund = db.query(Fund).filter(Fund.fund_code == fund_code).first()
    if fund is None:
        fund = Fund(fund_code=fund_code, name=name)
        db.add(fund)
        db.flush()
    return fund


def _seed_manager(db, mgr_code: str = '30000001', name: str = '马牧青') -> Manager:
    manager = db.query(Manager).filter(Manager.mgr_code == mgr_code).first()
    if manager is None:
        manager = Manager(mgr_code=mgr_code, name=name)
        db.add(manager)
        db.flush()
    return manager


def _seed_tenure(db, fund: Fund, manager: Manager, start: date, end=None, current: bool = False) -> None:
    db.add(
        ManagerTenure(
            fund_id=fund.id,
            mgr_id=manager.id,
            start_date=start,
            end_date=end,
            current=current,
            source='test',
        )
    )
    db.flush()


def _watch_fund(db, fund_code: str = '008924', name: str = '测试基金A') -> WatchlistItem:
    _ensure_family(db)
    item = WatchlistItem(
        symbol=fund_code,
        name=name,
        family_id=1,
        asset_type='fund',
        venue='OTC',
        market='CN',
    )
    db.add(item)
    db.flush()
    return item


def _watch_manager(db, mgr_code: str = '30000001', name: str = '马牧青') -> WatchlistItem:
    _ensure_family(db)
    item = WatchlistItem(
        symbol=f'MGR_{mgr_code.upper()}',
        name=name,
        family_id=1,
        asset_type='manager',
        venue='',
        market='',
    )
    db.add(item)
    db.flush()
    return item


def _enable_family_event(db) -> None:
    event_cfg.update_event_settings(db, 1, [{'event_type': event_cfg.EVENT_MANAGER_CHANGE, 'is_enabled': True}])
    db.flush()


@pytest.fixture(autouse=True)
def _clean(db):
    yield
    db.query(Notification).delete()
    db.query(WatchlistAlert).delete()
    db.query(WatchlistEventSubscription).delete()
    db.query(WatchlistEventSettings).delete()
    db.query(WatchlistItem).delete()
    db.query(ManagerTenure).delete()
    db.query(Manager).delete()
    db.query(Fund).delete()
    db.commit()


# ── 配置口径 ──


def test_event_settings_default_off(db):
    settings = event_cfg.get_event_settings(db, 1)
    assert set(settings) == {event_cfg.EVENT_MANAGER_CHANGE}
    assert settings[event_cfg.EVENT_MANAGER_CHANGE]['is_enabled'] is False
    assert settings[event_cfg.EVENT_MANAGER_CHANGE]['is_customized'] is False


def test_event_settings_update_is_per_family(db):
    _enable_family_event(db)
    assert event_cfg.get_event_settings(db, 1)[event_cfg.EVENT_MANAGER_CHANGE]['is_enabled'] is True
    # 另一家不受影响（否则「A 家开了」会变成全站默认开）
    assert event_cfg.get_event_settings(db, 2)[event_cfg.EVENT_MANAGER_CHANGE]['is_enabled'] is False


def test_normalize_event_type_rejects_unknown():
    assert event_cfg.normalize_event_type(' manager_change ') == event_cfg.EVENT_MANAGER_CHANGE
    with pytest.raises(ValueError):
        event_cfg.normalize_event_type('DIVIDEND')


def test_subscription_override_beats_family_default(db):
    _enable_family_event(db)
    identity = ('008924', 'CN', 'OTC', 'fund')
    event_cfg.upsert_subscription(db, 1, identity, event_cfg.EVENT_MANAGER_CHANGE, is_active=False)
    db.flush()
    settings = event_cfg.get_event_settings(db, 1)
    subs = event_cfg.load_subscriptions(db, 1)
    payload = event_cfg.target_payload(settings, subs, identity)
    assert payload['is_active'] is False
    assert payload['is_override'] is True
    assert payload['family_default'] is True


# ── 检测与投递 ──


def test_departure_and_new_manager_merge_into_one_notification(db):
    """同一天的「老的离任 + 新的接任」只落一条通知，两个名字都在正文里。"""
    fund = _seed_fund(db)
    _seed_tenure(db, fund, _seed_manager(db, '30000001', '马牧青'), date(2024, 1, 1), end=TODAY)
    _seed_tenure(db, fund, _seed_manager(db, '30000002', '李四'), TODAY, current=True)
    _watch_fund(db)
    _enable_family_event(db)
    db.flush()

    created = manager_change.refresh_manager_change_alerts(db, 1, today=TODAY)
    assert created == 1
    note = db.query(Notification).filter(Notification.family_id == 1).one()
    assert '马牧青' in note.body and '离任' in note.body
    assert '李四' in note.body and '新任' in note.body
    assert note.source_key == '008924'


def test_cross_day_succession_notifies_once_per_new_fact(db):
    """跨天的换帅：离任那天先报「A 离任」，接任那天再补一条带上两个人。

    这是**刻意**的两条（不是重复）：第二条带的是新增信息。锚点随最新事件日期前进，
    所以「没有新的任期行」时重跑仍然幂等（下一条用例守）。
    """
    fund = _seed_fund(db)
    _seed_tenure(db, fund, _seed_manager(db, '30000001', '马牧青'), date(2024, 1, 1), end=TODAY)
    _seed_tenure(db, fund, _seed_manager(db, '30000002', '李四'), TODAY + timedelta(days=1), current=True)
    _watch_fund(db)
    _enable_family_event(db)
    db.flush()

    assert manager_change.refresh_manager_change_alerts(db, 1, today=TODAY) == 1
    first = db.query(Notification).filter(Notification.family_id == 1).one()
    assert '马牧青' in first.body and '李四' not in first.body
    assert manager_change.refresh_manager_change_alerts(db, 1, today=TODAY + timedelta(days=1)) == 1
    assert db.query(Notification).filter(Notification.family_id == 1).count() == 2


def test_same_tenure_rows_do_not_notify_twice(db):
    """幂等：锚点是事件日期，跨天重跑不重复提醒。"""
    fund = _seed_fund(db)
    _seed_tenure(db, fund, _seed_manager(db, '30000001', '马牧青'), date(2024, 1, 1), end=TODAY)
    _watch_fund(db)
    _enable_family_event(db)
    db.flush()

    assert manager_change.refresh_manager_change_alerts(db, 1, today=TODAY) == 1
    assert manager_change.refresh_manager_change_alerts(db, 1, today=TODAY + timedelta(days=1)) == 0
    assert manager_change.refresh_manager_change_alerts(db, 1, today=TODAY + timedelta(days=9)) == 0
    assert db.query(Notification).filter(Notification.family_id == 1).count() == 1


def test_event_outside_lookback_window_is_silent(db):
    """窗口外（半年前的换帅）不报：首次开启不该灌历史。"""
    fund = _seed_fund(db)
    old = TODAY - timedelta(days=manager_change.LOOKBACK_DAYS + 5)
    _seed_tenure(db, fund, _seed_manager(db, '30000001', '马牧青'), date(2023, 1, 1), end=old)
    _watch_fund(db)
    _enable_family_event(db)
    db.flush()

    assert manager_change.refresh_manager_change_alerts(db, 1, today=TODAY) == 0


def test_manager_without_tenure_rows_produces_nothing(db):
    """宁可漏报：本地没有任期行就不产生事件，不用人员名单反推离任。"""
    _watch_fund(db)
    _watch_manager(db)
    _enable_family_event(db)
    db.flush()

    assert manager_change.refresh_manager_change_alerts(db, 1, today=TODAY) == 0
    assert db.query(Notification).count() == 0


def test_followed_manager_pulls_his_funds_even_if_fund_not_watched(db):
    """跟的是人：他从某只**不在自选里**的基金离任，同样要提醒（并带上该基金名字）。"""
    fund = _seed_fund(db, '001411', '未关注的基金B')
    _seed_tenure(db, fund, _seed_manager(db, '30000001', '左少逸'), date(2023, 5, 1), end=TODAY)
    _watch_manager(db, '30000001', '左少逸')
    _enable_family_event(db)
    db.flush()

    assert manager_change.refresh_manager_change_alerts(db, 1, today=TODAY) == 1
    note = db.query(Notification).filter(Notification.family_id == 1).one()
    assert '未关注的基金B' in note.title
    assert note.source_key == '001411'


def test_disabled_subscription_suppresses_fund_events(db):
    item = _watch_fund(db)
    identity = item_identity(item)
    event_cfg.upsert_subscription(db, 1, identity, event_cfg.EVENT_MANAGER_CHANGE, is_active=False)
    fund = _seed_fund(db)
    _seed_tenure(db, fund, _seed_manager(db, '30000001', '马牧青'), date(2024, 1, 1), end=TODAY)
    _enable_family_event(db)
    db.flush()

    assert manager_change.refresh_manager_change_alerts(db, 1, today=TODAY) == 0


def test_event_scan_runs_even_without_quote_rules(db):
    """只订阅事件、没配任何到价 / 幅度规则时，`refresh_alerts` 仍必须把事件扫到。

    回归点：`refresh_alerts` 原本在「没有规则行且家庭默认全关」处提前返回，
    事件扫描若挂在其后就会被一起跳过——「配了永不响」的另一种写法。
    """
    fund = _seed_fund(db)
    _seed_tenure(db, fund, _seed_manager(db, '30000001', '马牧青'), date(2024, 1, 1), end=TODAY)
    _watch_fund(db)
    _enable_family_event(db)
    db.flush()
    assert db.query(WatchlistAlert).count() == 0

    stats = alert_scan.refresh_alerts(db, 1, today=TODAY)
    assert stats['created'] == 1
    assert stats.get('event_created') == 1


def test_event_subscription_identity_round_trip(db):
    """订阅行的业务键与 `canonical_identity` 同口径（否则抽屉里写的和扫描查的不是一行）。"""
    row = event_cfg.upsert_subscription(
        db, 1, ('008924', 'CN', 'OTC', 'fund'), event_cfg.EVENT_MANAGER_CHANGE, is_active=True
    )
    db.flush()
    assert event_cfg.subscription_identity(row) == canonical_identity('008924', 'CN', 'OTC', 'fund') + (
        event_cfg.EVENT_MANAGER_CHANGE,
    )
