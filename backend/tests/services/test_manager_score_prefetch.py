# -*- coding: utf-8 -*-
"""经理评分批量预取（华泰，系统 Key，月度滚动）与调用台账判据。

覆盖：
1. 调用台账（2026-12-30 起只记账不限额）：系统 Key 调用计数原子累加；
   ``remaining_budget`` 无硬上限（``daily_cap=300`` → 恒 300、``daily_cap=None`` → None）；
   未记账 provider 不计数；
2. 预取主路径：成功写快照 + 历史 + 状态 ``ok``；30 天内不重复（第二天不跑）；
   ``last_personal_code`` 复用（到期重跑不再 resolve）；
3. 冷却：``empty``/``ambiguous`` 7 天、``error`` 1 天；冷却内跳过、到期重试；
   **公司变更立即解除冷却**（经理换公司后可重试）；
4. 排序与预算：从未抓（组 0）先于到期刷新（组 1）；规模大优先、NULL 排最后；
   默认（不传 ``daily_cap``）无上限、一轮跑完全部到期候选（台账计数再大也不截断）；
   显式 ``daily_cap`` 到顶即停（未知内码需 2 次预算，剩 1 次不发起半个候选）；
5. 历史幂等：同 ``as_of`` 重跑不增行；同 ``as_of`` 改值更新该行；新 ``as_of`` 追加；
6. job 壳：成功 / 全失败 / 异常三种终态。
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from app.core.time_utils import SHANGHAI_TZ, as_shanghai, today_shanghai
from app.domains.funds.models import (
    FundCompany,
    Manager,
    ManagerScore,
    ManagerScoreFetchState,
    ManagerScoreHistory,
    ProviderDailyUsage,
)
from app.services.etf_connectors import external_id, usage_ledger
from app.services.manager import manager_score as score
from app.services.manager import manager_score_prefetch as prefetch
from app.services.manager import manager_score_sources as sources

NOW = datetime(2026, 12, 27, 2, 10, tzinfo=SHANGHAI_TZ)


def _payload(*, percent=99.0, as_of='2026-12-18', code='101001615'):
    dims = [
        {'key': 'overall', 'label': '综合评分', 'percent': percent, 'rank': 100, 'peer_count': 3513},
        {'key': 'timing', 'label': '择时能力', 'percent': percent, 'rank': 856, 'peer_count': 1654},
    ]
    return {
        'provider': 'htbr',
        'channel': '华泰柏瑞ETF',
        'vendor': '恒生聚源',
        'as_of': as_of,
        'type_name': '全部基金',
        'dimensions': dims,
        'personal_code': code,
    }


def _seed(db, *, code='aaaa00000001', name='张三', company='甲公司', scale=10.0):
    comp = db.query(FundCompany).filter_by(name=company).first()
    if comp is None:
        comp = FundCompany(code='C9' + code[-4:], name=company)
        db.add(comp)
        db.flush()
    mgr = db.query(Manager).filter_by(mgr_code=code).first()
    if mgr is None:
        mgr = Manager(mgr_code=code, name=name, company_id=comp.id, sum_scale=scale)
        db.add(mgr)
        db.flush()
    db.commit()
    return mgr


def _patch_flow(monkeypatch, *, code='101001615', from_cache=False, payload=None, resolve_calls=None):
    """打桩 resolve + fetch（不联网）；返回 calls 记录器。"""

    def fake_resolve(db, name, company=None, *, user_id=None, invoke=None, **kw):
        if resolve_calls is not None:
            resolve_calls.append(name)
        return {'personalCode': code, 'fromCache': from_cache, 'matchCount': 1 if code else 0}

    def fake_fetch(user_id, *, personal_code, invoke=None):
        assert user_id is None, '批量预取必须走系统 Key（user_id=None）'
        return payload if payload is not None else _payload(code=str(personal_code))

    monkeypatch.setattr(external_id, 'resolve_manager', fake_resolve)
    monkeypatch.setattr(sources, 'fetch_htbr', fake_fetch)


def _state(db, code='aaaa00000001'):
    db.commit()
    return db.query(ManagerScoreFetchState).filter_by(mgr_code=code, provider='htbr').first()


# ── 1. 调用台账（只记账不限额）──


def test_usage_ledger_records_and_budget(db):
    on = today_shanghai()
    assert usage_ledger.calls_today(db, 'htbr', on=on) == 0
    assert usage_ledger.metered('htbr') is True
    assert usage_ledger.metered('other') is False
    usage_ledger.record_system_call('htbr', on=on)
    usage_ledger.record_system_call('htbr', on=on)
    db.commit()
    assert usage_ledger.calls_today(db, 'htbr', on=on) == 2

    # 2026-12-30：华泰已确认无每日配额 ⇒ 只记账不限额；daily_cap 显式传入时原样返回
    assert usage_ledger.remaining_budget(db, 'htbr', daily_cap=300, on=on) == 300
    assert usage_ledger.remaining_budget(db, 'htbr', daily_cap=None, on=on) is None

    row = db.query(ProviderDailyUsage).filter_by(provider='htbr', usage_date=on).first()
    row.count = 450
    db.commit()
    assert usage_ledger.calls_today(db, 'htbr', on=on) == 450
    assert usage_ledger.remaining_budget(db, 'htbr', daily_cap=300, on=on) == 300
    assert usage_ledger.remaining_budget(db, 'htbr', daily_cap=None, on=on) is None

    # 未登记硬上限的 provider 不记账，预算只受 daily_cap 约束（None 仍为无限额）
    usage_ledger.record_system_call('other', on=on)
    db.commit()
    assert usage_ledger.calls_today(db, 'other', on=on) == 0
    assert usage_ledger.remaining_budget(db, 'other', daily_cap=300, on=on) == 300
    assert usage_ledger.remaining_budget(db, 'other', daily_cap=None, on=on) is None


def test_prefetch_explicit_cap_stops_when_spent_reaches_cap(monkeypatch, db):
    _seed(db, code='aaaa00000001', name='甲', scale=5.0)
    _seed(db, code='aaaa00000002', name='乙', scale=1.0)
    seen: list = []
    _patch_flow(monkeypatch, resolve_calls=seen)
    # 每人未知内码需 2 次；cap=2 ⇒ 跑完第一位即到顶，第二位不发起
    stats = prefetch.run_prefetch(db, daily_cap=2, now=NOW)
    assert seen == ['甲']
    assert stats['attempted'] == 1
    assert stats['budget'] == 0


def test_prefetch_one_call_left_does_not_half_start(monkeypatch, db):
    _seed(db, code='aaaa00000001', name='甲', scale=5.0)
    _seed(db, code='aaaa00000002', name='乙', scale=1.0)
    seen: list = []
    _patch_flow(monkeypatch, resolve_calls=seen)
    # cap=3 ⇒ 第一位花 2 次后剩 1 次，第二位未知内码需 2 次 ⇒ 不发起半个候选
    stats = prefetch.run_prefetch(db, daily_cap=3, now=NOW)
    assert seen == ['甲']
    assert stats['attempted'] == 1
    assert stats['budget'] == 1


def test_prefetch_default_no_daily_cap_runs_all_due(monkeypatch, db):
    for i in range(5):
        _seed(db, code=f'aaaa0000000{i}', name=f'经理{i}', scale=float(5 - i))
    _patch_flow(monkeypatch)
    # 台账计数很大也不截断：默认无每日上限（BATCH_DAILY_CAP=None）
    db.add(ProviderDailyUsage(provider='htbr', usage_date=today_shanghai(), count=5000))
    db.commit()
    assert prefetch.BATCH_DAILY_CAP is None
    stats = prefetch.run_prefetch(db, now=NOW)
    assert stats['attempted'] == 5
    assert stats['ok'] == 5
    assert stats['budget'] is None


# ── 2. 主路径 / 30 天滚动 ──


def test_prefetch_ok_writes_snapshot_history_and_state(monkeypatch, db):
    _seed(db)
    _patch_flow(monkeypatch)

    stats = prefetch.run_prefetch(db, daily_cap=10, now=NOW)
    assert stats['attempted'] == 1
    assert stats['ok'] == 1

    row = db.query(ManagerScore).filter_by(mgr_code='aaaa00000001', provider='htbr').first()
    assert row is not None
    assert row.payload_json['dimensions'][0]['percent'] == 99.0
    assert db.query(ManagerScoreHistory).filter_by(mgr_code='aaaa00000001', provider='htbr').count() == 1

    state = _state(db)
    assert state.last_status == 'ok'
    assert state.last_personal_code == '101001615'
    assert state.next_retry_at is None
    assert as_shanghai(state.last_success_at) == NOW


def test_prefetch_skips_recent_success_then_due_after_30_days(monkeypatch, db):
    _seed(db)
    resolve_calls: list = []
    _patch_flow(monkeypatch, resolve_calls=resolve_calls)

    prefetch.run_prefetch(db, daily_cap=10, now=NOW)
    assert resolve_calls == ['张三']

    # 第二天不跑（30 天内已成功）
    again = prefetch.run_prefetch(db, daily_cap=10, now=NOW + timedelta(days=1))
    assert again['attempted'] == 0

    # 满 30 天后到期，且复用 last_personal_code（不再 resolve）
    due = prefetch.run_prefetch(db, daily_cap=10, now=NOW + timedelta(days=31))
    assert due['attempted'] == 1
    assert resolve_calls == ['张三']


# ── 3. 冷却 / 换公司 ──


def test_prefetch_empty_has_7day_cooldown_and_reuses_known_code(monkeypatch, db):
    _seed(db)
    resolve_calls: list = []
    fetch_calls: list = []

    def fake_resolve(db_, name, company=None, *, user_id=None, invoke=None, **kw):
        resolve_calls.append(name)
        return {'personalCode': '101000934', 'fromCache': False}

    def empty_fetch(user_id, *, personal_code, invoke=None):
        fetch_calls.append(personal_code)
        raise sources.ManagerScoreSourceError('华泰未返回该经理的评分记录', kind='empty')

    monkeypatch.setattr(external_id, 'resolve_manager', fake_resolve)
    monkeypatch.setattr(sources, 'fetch_htbr', empty_fetch)

    stats = prefetch.run_prefetch(db, daily_cap=10, now=NOW)
    assert stats['empty'] == 1
    state = _state(db)
    assert state.last_status == 'empty'
    assert state.last_personal_code == '101000934'
    assert as_shanghai(state.next_retry_at) == NOW + timedelta(days=7)

    # 冷却内跳过
    assert prefetch.run_prefetch(db, daily_cap=10, now=NOW + timedelta(days=1))['attempted'] == 0

    # 冷7天后重试：直接用 last_personal_code，不再 resolve
    prefetch.run_prefetch(db, daily_cap=10, now=NOW + timedelta(days=8))
    assert resolve_calls == ['张三']
    assert fetch_calls == ['101000934', '101000934']


def test_prefetch_company_change_breaks_cooldown(monkeypatch, db):
    mgr = _seed(db, company='甲公司')
    other = db.query(FundCompany).filter_by(name='乙公司').first()
    if other is None:
        other = FundCompany(code='C9999', name='乙公司')
        db.add(other)
        db.flush()
    db.add(
        ManagerScoreFetchState(
            mgr_code='aaaa00000001',
            provider='htbr',
            last_status='empty',
            last_attempt_at=NOW.replace(tzinfo=None),
            next_retry_at=(NOW + timedelta(days=5)).replace(tzinfo=None),
            company_sig='甲公司',
            last_personal_code='101000934',
            fail_count=1,
        )
    )
    # 经理换公司（company_sig 变）→ 冷却立即解除
    mgr.company_id = other.id
    db.commit()
    _patch_flow(monkeypatch, code='101000934')

    stats = prefetch.run_prefetch(db, daily_cap=10, now=NOW)
    assert stats['attempted'] == 1


def test_prefetch_ambiguous_and_error_cooldowns(monkeypatch, db):
    _seed(db, code='aaaa00000001', name='重名甲')
    _seed(db, code='aaaa00000002', name='故障乙', scale=1.0)

    def fake_resolve(db_, name, company=None, *, user_id=None, invoke=None, **kw):
        if name == '重名甲':
            return {'personalCode': None, 'fromCache': False}
        return {'personalCode': '101001615', 'fromCache': False}

    def fake_fetch(user_id, *, personal_code, invoke=None):
        raise RuntimeError('network down')

    monkeypatch.setattr(external_id, 'resolve_manager', fake_resolve)
    monkeypatch.setattr(sources, 'fetch_htbr', fake_fetch)

    stats = prefetch.run_prefetch(db, daily_cap=20, now=NOW)
    assert stats['ambiguous'] == 1
    assert stats['error'] == 1

    amb = _state(db, 'aaaa00000001')
    assert amb.last_status == 'ambiguous'
    assert as_shanghai(amb.next_retry_at) == NOW + timedelta(days=7)
    err = _state(db, 'aaaa00000002')
    assert err.last_status == 'error'
    assert as_shanghai(err.next_retry_at) == NOW + timedelta(days=1)

    # 次日：error 到期重试、ambiguous 仍在冷却
    assert prefetch.run_prefetch(db, daily_cap=20, now=NOW + timedelta(days=1))['attempted'] == 1


# ── 4. 排序与预算 ──


def test_prefetch_priority_scale_desc_and_budget_cap(monkeypatch, db):
    _seed(db, code='aaaa00000001', name='大', scale=50.0)
    _seed(db, code='aaaa00000002', name='中', scale=1.0)
    _seed(db, code='aaaa00000003', name='小', scale=None)
    seen: list = []
    _patch_flow(monkeypatch, resolve_calls=seen)

    # 每人未知内码需 2 次；cap=4 ⇒ 只跑规模最大的两位（大 → 中），NULL 排最后未跑
    stats = prefetch.run_prefetch(db, daily_cap=4, now=NOW)
    assert seen == ['大', '中']
    assert stats['attempted'] == 2


def test_prefetch_never_attempted_before_due_refresh(monkeypatch, db):
    _seed(db, code='aaaa00000001', name='旧人', scale=100.0)
    _seed(db, code='aaaa00000002', name='新人', scale=1.0)
    db.add(
        ManagerScoreFetchState(
            mgr_code='aaaa00000001',
            provider='htbr',
            last_status='ok',
            last_attempt_at=(NOW - timedelta(days=35)).replace(tzinfo=None),
            last_success_at=(NOW - timedelta(days=35)).replace(tzinfo=None),
            last_personal_code='101001615',
            fail_count=0,
        )
    )
    db.commit()
    seen: list = []
    _patch_flow(monkeypatch, resolve_calls=seen)

    stats = prefetch.run_prefetch(db, daily_cap=10, now=NOW)
    # 从未抓的「新人」先于已抓过但到期的「旧人」（即便规模更小）
    assert seen == ['新人']
    assert stats['attempted'] == 2


# ── 5. 历史幂等 ──


def test_persist_history_idempotent_per_as_of(db):
    _seed(db)
    p1 = _payload(percent=99.0, as_of='2026-12-18')
    score._persist(db, 'aaaa00000001', 'htbr', p1)
    score._persist(db, 'aaaa00000001', 'htbr', dict(p1))  # 重跑同 payload → 不增行
    assert db.query(ManagerScoreHistory).filter_by(mgr_code='aaaa00000001', provider='htbr').count() == 1

    score._persist(db, 'aaaa00000001', 'htbr', _payload(percent=88.0, as_of='2026-12-18'))
    rows = db.query(ManagerScoreHistory).filter_by(mgr_code='aaaa00000001', provider='htbr').all()
    assert len(rows) == 1
    assert rows[0].payload_json['dimensions'][0]['percent'] == 88.0

    score._persist(db, 'aaaa00000001', 'htbr', _payload(percent=88.0, as_of='2026-12-25'))
    rows = db.query(ManagerScoreHistory).filter_by(mgr_code='aaaa00000001', provider='htbr').all()
    assert sorted(r.as_of for r in rows) == ['2026-12-18', '2026-12-25']


# ── 6. job 壳 ──


def test_prefetch_job_run_success(monkeypatch, db):
    from app.services.sync.jobs import manager_score_prefetch_job as job_mod

    monkeypatch.setattr(
        job_mod,
        'run_prefetch',
        lambda db_, **kw: {'budget': 5, 'attempted': 1, 'ok': 1, 'empty': 0, 'ambiguous': 0, 'error': 0},
    )
    result = job_mod.ManagerScorePrefetchJob(None, db).run()
    assert result['status'] == 'success'
    assert result['stats']['success'] == 1


@pytest.mark.parametrize(
    'raw,expected',
    [
        ({'budget': 0, 'attempted': 0, 'ok': 0, 'empty': 0, 'ambiguous': 0, 'error': 0}, 'success'),
        ({'budget': 5, 'attempted': 2, 'ok': 0, 'empty': 0, 'ambiguous': 0, 'error': 2}, 'failed'),
        ({'budget': 5, 'attempted': 2, 'ok': 0, 'empty': 2, 'ambiguous': 0, 'error': 0}, 'success'),
    ],
)
def test_prefetch_job_terminal_status(monkeypatch, db, raw, expected):
    from app.services.sync.jobs import manager_score_prefetch_job as job_mod

    monkeypatch.setattr(job_mod, 'run_prefetch', lambda db_, **kw: dict(raw))
    result = job_mod.ManagerScorePrefetchJob(None, db).run()
    assert result['status'] == expected


def test_prefetch_job_exception_returns_failed(monkeypatch, db):
    from app.services.sync.jobs import manager_score_prefetch_job as job_mod

    def boom(db_, **kw):
        raise RuntimeError('db locked')

    monkeypatch.setattr(job_mod, 'run_prefetch', boom)
    result = job_mod.ManagerScorePrefetchJob(None, db).run()
    assert result['status'] == 'failed'
    assert result['stats']['errors']
