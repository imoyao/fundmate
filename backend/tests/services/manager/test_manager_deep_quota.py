# -*- coding: utf-8 -*-
"""经理深度分析月度配额（#4038）单测。

钉住三条验收判据：
1. 同一经理缓存命中 0 扣额、新经理首次计算 +1；
2. 按 `family_id` 家庭共享（配额记在 `user_usage.user_id=family_id`）；
3. 超限返回 `USAGE_LIMIT_EXCEEDED`（3004 / 429）明确错误码，且不开算、不写缓存。

2026-12-27 起默认不设上限（`DEFAULT_MONTHLY_QUOTA = 0`，对 Pro 放开）：仍累计 count、
只配 env 正整数时恢复月上限；旧行（放开前按 20/月 写满）不再被卡。

配额服务是纯函数 + 条件更新，这里直接用 `db`（user 域）会话驱动，
不依赖 HTTP / 市场域数据，避免把测试耦合到行情采集。
"""

from __future__ import annotations

from datetime import date

import pytest

from app.core.exceptions import ErrorCode, SBException
from app.domains.usage.models import UserUsage
from app.services.manager import manager_deep_analysis as analysis
from app.services.manager.manager_deep_quota import (
    QUOTA_FEATURE,
    consume_first_analysis,
    month_period,
    monthly_quota,
    quota_status,
)


def _row(db, family_id: int, period: date | None = None):
    p = period or month_period()
    return (
        db.query(UserUsage)
        .filter(
            UserUsage.user_id == family_id,
            UserUsage.feature == QUOTA_FEATURE,
            UserUsage.period_date == p,
        )
        .first()
    )


def test_month_period_is_first_day_of_month():
    assert month_period(date(2026, 12, 24)) == date(2026, 12, 1)
    assert month_period(date(2026, 1, 3)) == date(2026, 1, 1)


def test_monthly_quota_default_unlimited_and_env(monkeypatch):
    """2026-12-27：默认 0 = 不设上限（Pro 放开）；配正整数 env 即恢复月上限。"""
    monkeypatch.delenv('MANAGER_DEEP_ANALYSIS_MONTHLY_QUOTA', raising=False)
    assert monthly_quota() == 0
    monkeypatch.setenv('MANAGER_DEEP_ANALYSIS_MONTHLY_QUOTA', '7')
    assert monthly_quota() == 7
    monkeypatch.setenv('MANAGER_DEEP_ANALYSIS_MONTHLY_QUOTA', '0')
    assert monthly_quota() == 0
    monkeypatch.setenv('MANAGER_DEEP_ANALYSIS_MONTHLY_QUOTA', '-3')
    assert monthly_quota() == 0
    monkeypatch.setenv('MANAGER_DEEP_ANALYSIS_MONTHLY_QUOTA', 'not-a-number')
    assert monthly_quota() == 0


def test_consume_increments_and_status(db, monkeypatch):
    monkeypatch.setenv('MANAGER_DEEP_ANALYSIS_MONTHLY_QUOTA', '3')
    status = consume_first_analysis(db, family_id=1)
    assert status == {
        'used': 1,
        'quota': 3,
        'remaining': 2,
        'unlimited': False,
        'period_date': month_period().isoformat(),
    }
    assert _row(db, 1).count == 1
    assert quota_status(db, 1)['used'] == 1


def test_default_unlimited_never_blocks_and_still_counts(db, monkeypatch):
    """不设上限：超过原 20 个仍可消费，只累计 count，不抛 429。"""
    monkeypatch.delenv('MANAGER_DEEP_ANALYSIS_MONTHLY_QUOTA', raising=False)
    status = None
    for _ in range(25):
        status = consume_first_analysis(db, family_id=1)
    assert status == {
        'used': 25,
        'quota': 0,
        'remaining': None,
        'unlimited': True,
        'period_date': month_period().isoformat(),
    }
    assert _row(db, 1).count == 25
    assert quota_status(db, 1)['used'] == 25


def test_legacy_exhausted_row_unblocked_after_unlimited(db, monkeypatch):
    """放开前按 20/月 写满的行（quota=20 / count=20）放开后不再拦人，行内 quota 同步为 0。"""
    p = month_period()
    db.add(UserUsage(user_id=1, feature=QUOTA_FEATURE, period_date=p, count=20, quota=20))
    db.commit()
    monkeypatch.delenv('MANAGER_DEEP_ANALYSIS_MONTHLY_QUOTA', raising=False)
    status = consume_first_analysis(db, family_id=1)
    assert status['used'] == 21
    assert status['unlimited'] is True
    assert _row(db, 1).quota == 0


def test_later_cap_uses_current_env_not_stale_row_quota(db, monkeypatch):
    """后续限数量只配 env：按当前生效配额判（不看行内旧 quota），已用满则拦住。"""
    p = month_period()
    db.add(UserUsage(user_id=1, feature=QUOTA_FEATURE, period_date=p, count=5, quota=0))
    db.commit()
    monkeypatch.setenv('MANAGER_DEEP_ANALYSIS_MONTHLY_QUOTA', '5')
    with pytest.raises(SBException) as exc:
        consume_first_analysis(db, family_id=1)
    assert exc.value.code == ErrorCode.USAGE_LIMIT_EXCEEDED.code
    assert exc.value.detail['quota'] == 5
    assert _row(db, 1).count == 5


def test_consume_over_quota_raises_explicit_code(db, monkeypatch):
    monkeypatch.setenv('MANAGER_DEEP_ANALYSIS_MONTHLY_QUOTA', '2')
    consume_first_analysis(db, 1)
    consume_first_analysis(db, 1)
    with pytest.raises(SBException) as exc:
        consume_first_analysis(db, 1)
    assert exc.value.code == ErrorCode.USAGE_LIMIT_EXCEEDED.code
    assert exc.value.status_code == ErrorCode.USAGE_LIMIT_EXCEEDED.http_status
    assert exc.value.detail['quota'] == 2
    # 超限不增加计数
    assert _row(db, 1).count == 2


def test_family_sharing_single_counter(db, monkeypatch):
    """同家庭共用一份计数：不同 user_id 但同 family_id 的配额合并计。"""
    monkeypatch.setenv('MANAGER_DEEP_ANALYSIS_MONTHLY_QUOTA', '2')
    consume_first_analysis(db, 1)
    consume_first_analysis(db, 1)
    with pytest.raises(SBException):
        consume_first_analysis(db, 1)
    # 另一家庭独立计数
    assert consume_first_analysis(db, 2)['used'] == 1


def _fake_manager():
    class _Manager:
        mgr_code = 'abcdef123456'
        id = 1

    return _Manager()


def test_cache_hit_zero_charge_new_analysis_plus_one(db, monkeypatch):
    """同一经理缓存命中 0 扣额；`on_first_analysis` 仅在首次计算时触发。"""
    monkeypatch.setenv('MANAGER_DEEP_ANALYSIS_MONTHLY_QUOTA', '5')
    inputs = analysis.AnalysisInputs(
        mgr_code='abcdef123456',
        subject_fund_code=None,
        window_start=date(2023, 12, 24),
        window_end=date(2026, 12, 24),
        marks={},
    )
    fp = analysis.build_fingerprint(inputs)
    calls = []

    class _Cache:
        mgr_code = 'abcdef123456'
        fingerprint = fp
        payload_json = {'cached': False, 'mgr_code': 'abcdef123456'}
        computed_at = None

    # 场景一：缓存命中 → 钩子不调用
    monkeypatch.setattr(analysis, '_resolve_manager', lambda _db, _code: _fake_manager())
    monkeypatch.setattr(analysis, '_collect_inputs', lambda *_a, **_kw: inputs)
    monkeypatch.setattr(analysis, 'select_representative_candidate', lambda *_a, **_kw: None)
    monkeypatch.setattr(analysis, '_assemble', lambda *_a, **_kw: {'mgr_code': 'abcdef123456'})

    class _HitQuery:
        def filter(self, *_a, **_kw):
            return self

        def first(self):
            return _Cache()

    # 通过自定义 Session 包装拦截 ManagerAnalysisCache 查询
    class _HitSession:
        def query(self, _model):
            return _HitQuery()

        def commit(self):
            pass

        def rollback(self):
            pass

        def add(self, _obj):
            pass

    payload = analysis.build_manager_deep_analysis(
        _HitSession(), 'abcdef123456', on_first_analysis=lambda: calls.append(1)
    )
    assert payload['cached'] is True
    assert calls == []
    assert _row(db, 1) is None

    # 场景二：缓存未命中（新经理首次计算）→ 钩子调用一次并扣额
    class _MissQuery(_HitQuery):
        def first(self):
            return None

    class _MissSession(_HitSession):
        def query(self, _model):
            return _MissQuery()

    payload = analysis.build_manager_deep_analysis(
        _MissSession(), 'abcdef123456', on_first_analysis=lambda: consume_first_analysis(db, 1)
    )
    assert payload['cached'] is False
    assert _row(db, 1).count == 1

    # 场景三：refresh 且既有行存在 → 覆盖更新不重复扣额
    class _RefreshSession(_HitSession):
        def query(self, _model):
            return _HitQuery()

    payload = analysis.build_manager_deep_analysis(
        _RefreshSession(),
        'abcdef123456',
        refresh=True,
        on_first_analysis=lambda: consume_first_analysis(db, 1),
    )
    assert payload['cached'] is False
    assert _row(db, 1).count == 1


def test_over_quota_aborts_before_compute(db, monkeypatch):
    """超限在开算前中止：`_assemble` 不被调用、缓存不写。"""
    monkeypatch.setenv('MANAGER_DEEP_ANALYSIS_MONTHLY_QUOTA', '1')
    consume_first_analysis(db, 1)
    inputs = analysis.AnalysisInputs(
        mgr_code='abcdef123456',
        subject_fund_code=None,
        window_start=date(2023, 12, 24),
        window_end=date(2026, 12, 24),
        marks={},
    )
    assembled = []

    class _MissQuery:
        def filter(self, *_a, **_kw):
            return self

        def first(self):
            return None

    class _Session:
        def query(self, _model):
            return _MissQuery()

        def commit(self):
            pass

        def rollback(self):
            pass

        def add(self, _obj):
            pass

    monkeypatch.setattr(analysis, '_resolve_manager', lambda _db, _code: _fake_manager())
    monkeypatch.setattr(analysis, '_collect_inputs', lambda *_a, **_kw: inputs)
    monkeypatch.setattr(analysis, '_assemble', lambda *_a, **_kw: assembled.append(1) or {})

    with pytest.raises(SBException) as exc:
        analysis.build_manager_deep_analysis(
            _Session(),
            'abcdef123456',
            on_first_analysis=lambda: consume_first_analysis(db, 1),
        )
    assert exc.value.code == ErrorCode.USAGE_LIMIT_EXCEEDED.code
    assert assembled == []
