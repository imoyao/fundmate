# -*- coding: utf-8 -*-
"""国家队信号 job 回归：共享拉一次 dashboard + 逐家庭独立事务 + 登记接线。

覆盖：
1. dashboard 全家庭共享一次拉取（绝不逐家庭打上游）；
2. 逐家庭独立事务：一家失败不拖垮别家；
3. 源不可达时 job 静默跳过（不阻塞调度）。
"""

import pytest

from app.domains.national_team.models import NtSignalSubscription
from app.domains.notification.models import Notification
from app.services.nt_signal import service as nt_service
from app.services.sync.jobs.nt_signal_job import NtSignalJob


@pytest.fixture(autouse=True)
def _tables(db):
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
        'categories': [{'id': 'csi300', 'name': '沪深300', 'is_watch': False}],
        'series': {'csi300': {'z': [6.5]}},
        'composite': [50],
    }


def _subscribe(db, family_id):
    db.add(
        NtSignalSubscription(
            family_id=family_id,
            is_enabled=True,
            levels='P1,P2',
            directions='buy,sell',
            category_ids='',
        )
    )
    db.flush()


def test_shared_fetch_and_per_family_emit(db, monkeypatch):
    """3 个订阅家庭：dashboard 只拉 1 次，每家各得 1 条通知。"""
    for fid in (1, 2, 3):
        _subscribe(db, fid)
    db.commit()
    calls = {'n': 0}

    def fake_fetch(force=False):
        calls['n'] += 1
        return _dashboard()

    monkeypatch.setattr('app.services.nt_signal.source.fetch_dashboard', fake_fetch)
    job = NtSignalJob(db)
    result = job.run()
    assert calls['n'] == 1, '全家庭必须共享一次拉取'
    assert result['status'] == 'success'
    assert result['stats']['signal_created'] == 3, '每家各 1 条极端申购提醒'
    assert db.query(Notification).count() == 3


def test_one_family_failure_does_not_rollback_others(db, monkeypatch):
    """第 2 家扫描抛异常 ⇒ 家庭 1、3 的通知仍在（逐家庭独立事务）。"""
    for fid in (1, 2, 3):
        _subscribe(db, fid)
    db.commit()
    monkeypatch.setattr('app.services.nt_signal.source.fetch_dashboard', lambda force=False: _dashboard())
    real_scan = nt_service.scan_family

    def flaky(db_session, family_id, dashboard, run_day):
        if family_id == 2:
            raise RuntimeError('模拟该家庭写入失败')
        return real_scan(db_session, family_id, dashboard, run_day)

    monkeypatch.setattr('app.services.nt_signal.service.scan_family', flaky)
    job = NtSignalJob(db)
    result = job.run()
    assert result['stats']['failed'] == 1
    # 家庭 1、3 的通知没有因家庭 2 失败而回滚
    assert db.query(Notification).filter(Notification.family_id == 1).count() == 1
    assert db.query(Notification).filter(Notification.family_id == 3).count() == 1
    assert db.query(Notification).filter(Notification.family_id == 2).count() == 0


def test_source_unavailable_skips_gracefully(db, monkeypatch):
    """dashboard 不可达（None）⇒ job 成功空跑，不报错、不写通知。"""
    monkeypatch.setattr('app.services.nt_signal.source.fetch_dashboard', lambda force=False: None)
    result = NtSignalJob(db).run()
    assert result['status'] == 'success'
    assert result['stats']['signal_created'] == 0
    assert db.query(Notification).count() == 0
