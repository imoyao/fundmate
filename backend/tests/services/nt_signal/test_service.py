# -*- coding: utf-8 -*-
"""国家队信号订阅编排层单测：配置 upsert / 扫描投递 / 幂等去重 / 水印推进。

用 `db` fixture（隔离库），显式建本功能两张表（模板库不含新表）。
家庭隔离断言：不同 family_id 的配置与通知互不可见。
"""

from datetime import date

import pytest

from app.domains.national_team.models import NtSignalSubscription
from app.domains.notification.models import Notification
from app.services.nt_signal import service


@pytest.fixture(autouse=True)
def _tables(db):
    """在隔离库里建本功能所需表（checkfirst，重复调用安全）。"""
    for table in (NtSignalSubscription.__table__, Notification.__table__):
        table.create(bind=db.get_bind(), checkfirst=True)
    yield
    db.query(Notification).delete()
    db.query(NtSignalSubscription).delete()
    db.commit()


def _dashboard(day='2026-12-15'):
    return {
        'dates': [day],
        'latest_day': day,
        'categories': [
            {'id': 'csi300', 'name': '沪深300', 'is_watch': False},
            {'id': 'sse50', 'name': '上证50', 'is_watch': False},
        ],
        'series': {'csi300': {'z': [6.5]}, 'sse50': {'z': [-1.0]}},
        'composite': [50],
    }


def test_get_settings_defaults(db):
    s = service.get_settings(db, 1)
    assert s['is_enabled'] is False
    assert s['levels'] == ['P1', 'P2']
    assert s['directions'] == ['buy', 'sell']
    assert s['is_customized'] is False


def test_update_settings_upsert(db):
    service.update_settings(
        db, 1, {'is_enabled': True, 'levels': ['P1'], 'directions': ['sell'], 'category_ids': ['csi300']}
    )
    s = service.get_settings(db, 1)
    assert s['is_enabled'] is True
    assert s['levels'] == ['P1']
    assert s['directions'] == ['sell']
    assert s['category_ids'] == ['csi300']
    assert s['is_customized'] is True
    # 再更新一次仍是单行
    service.update_settings(db, 1, {'is_enabled': False, 'levels': ['P2'], 'directions': ['buy'], 'category_ids': []})
    assert db.query(NtSignalSubscription).filter_by(family_id=1).count() == 1
    assert service.get_settings(db, 1)['levels'] == ['P2']


def test_family_isolation(db):
    service.update_settings(db, 1, {'is_enabled': True, 'levels': ['P1'], 'directions': ['buy'], 'category_ids': []})
    assert service.get_settings(db, 2)['is_enabled'] is False
    assert service.get_settings(db, 1)['is_enabled'] is True


def test_scan_not_subscribed_no_emit(db):
    result = service.scan_family(db, 1, _dashboard(), date(2026, 12, 15))
    assert result['skipped'] and result['created'] == 0
    assert db.query(Notification).count() == 0


def test_scan_emits_and_advances_watermark(db):
    service.update_settings(
        db, 1, {'is_enabled': True, 'levels': ['P1', 'P2'], 'directions': ['buy', 'sell'], 'category_ids': []}
    )
    result = service.scan_family(db, 1, _dashboard(), date(2026, 12, 15))
    assert result['skipped'] is False
    assert result['created'] >= 1  # csi300:buy:P1 命中
    assert result['signal_day'] == '2026-12-15'
    row = db.query(NtSignalSubscription).filter_by(family_id=1).first()
    assert row.last_scan_day == date(2026, 12, 15)
    notifs = db.query(Notification).filter_by(family_id=1).all()
    assert len(notifs) >= 1
    assert all(n.source_type == 'nt_signal' for n in notifs)


def test_scan_idempotent_same_day_no_duplicate(db):
    service.update_settings(
        db, 1, {'is_enabled': True, 'levels': ['P1', 'P2'], 'directions': ['buy', 'sell'], 'category_ids': []}
    )
    service.scan_family(db, 1, _dashboard(), date(2026, 12, 15))
    n1 = db.query(Notification).count()
    # 同一交易日再扫：水印拦截，无新信号
    result = service.scan_family(db, 1, _dashboard(), date(2026, 12, 15))
    assert result['skipped'] and result['reason'] == 'no_new_day'
    assert db.query(Notification).count() == n1


def test_scan_family_isolation_of_notifications(db):
    service.update_settings(db, 1, {'is_enabled': True, 'levels': ['P1'], 'directions': ['buy'], 'category_ids': []})
    service.scan_family(db, 1, _dashboard(), date(2026, 12, 15))
    assert db.query(Notification).filter_by(family_id=1).count() >= 1
    assert db.query(Notification).filter_by(family_id=2).count() == 0
