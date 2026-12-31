# -*- coding: utf-8 -*-
"""经理深度报告异步任务状态机与就绪通知（#4150，设计稿 §5）。"""

import json
from datetime import timedelta

import pytest

from app.core import db_factory as db_f
from app.core.exceptions import ErrorCode, SBException
from app.core.notification_categories import NotificationCategory, NotificationSourceType
from app.domains.funds.models import Manager
from app.domains.notification.models import Notification
from app.models.manager_narrative_cache import ManagerNarrativeCache
from app.models.manager_report_task import STATUS_DRAFTING, STATUS_FAILED, STATUS_READY, ManagerReportTask
from app.services.manager import manager_narrative, manager_narrative_generate, manager_report_task
from tests.services.test_manager_narrative import BUNDLE, FINGERPRINT, _payload

MGR_CODE = 'abcdef123456'
LEGACY_OWNER = 1


@pytest.fixture(autouse=True)
def _clear_llm_rate_limit_buckets():
    """多用例共用 LEGACY_OWNER，清掉进程内固定窗口限流桶，避免跨用例串扰。"""
    from app.services.ai_recognizer import guards

    guards._RATE_LIMIT_BUCKETS.clear()
    yield
    guards._RATE_LIMIT_BUCKETS.clear()


@pytest.fixture
def fake_facts(monkeypatch):
    bundle = dict(BUNDLE)
    bundle['fact_fingerprint'] = FINGERPRINT
    monkeypatch.setattr(
        'app.services.manager.manager_deep_analysis.build_manager_deep_analysis',
        lambda *args, **kwargs: dict(bundle),
    )
    return bundle


@pytest.fixture
def no_spawn(monkeypatch):
    monkeypatch.setattr(manager_report_task, '_spawn', lambda task_id: None)


@pytest.fixture
def manager_row():
    """就绪通知需要经理姓名（market 域 managers 表）。"""
    with db_f.market_session_factory()() as market_db:
        market_db.add(Manager(mgr_code=MGR_CODE, name='梁辰'))
        market_db.commit()


def _valid_raw() -> str:
    return json.dumps(_payload(), ensure_ascii=False)


def _notifications(db, family_id: int = LEGACY_OWNER):
    return (
        db.query(Notification)
        .filter(
            Notification.family_id == family_id,
            Notification.source_type == NotificationSourceType.MANAGER_REPORT_READY.value,
        )
        .all()
    )


def test_enqueue_idempotent_and_ready_notification(fake_facts, no_spawn, manager_row, monkeypatch):
    monkeypatch.setattr(manager_report_task, '_spawn', lambda task_id: None)
    first = manager_report_task.enqueue(user_id=LEGACY_OWNER, family_id=LEGACY_OWNER, mgr_code=MGR_CODE, legs='default')
    second = manager_report_task.enqueue(
        user_id=LEGACY_OWNER, family_id=LEGACY_OWNER, mgr_code=MGR_CODE, legs='default'
    )
    assert first['status'] == 'facts_ready'
    assert first['reused'] is False
    assert second['task_id'] == first['task_id']
    assert second['reused'] is True

    # worker 认领并跑完；重复 spawn 因 started_at 已落库被 CAS 拒绝
    manager_report_task._run(first['task_id'], call_llm_fn=lambda *args, **kwargs: _valid_raw())
    assert manager_report_task._claim(first['task_id']) is False

    done = manager_report_task.get_task(first['task_id'], LEGACY_OWNER)
    assert done['status'] == STATUS_READY
    assert done['result']['status'] == 'ok'
    assert done['result']['narrative']['representative_products'] is None
    assert done['notified'] is True

    with db_f.user_session_factory()() as db:
        rows = _notifications(db)
        assert len(rows) == 1
        assert rows[0].category == NotificationCategory.REPORT.value
        # 消息盒必须一眼看出是哪位经理：名称进标题与正文，不是裸 MGR_ 编码
        assert '梁辰' in rows[0].title
        assert rows[0].body.startswith('梁辰')
        assert rows[0].source_key == MGR_CODE
    # 重复 _run 不会重复发通知
    manager_report_task._run(first['task_id'], call_llm_fn=lambda *args, **kwargs: _valid_raw())
    with db_f.user_session_factory()() as db:
        assert len(_notifications(db)) == 1


def test_ready_notification_refuses_missing_manager_name(fake_facts, no_spawn):
    """名称查不到时不发「MGR_xxx 的研究报告」这种分不清人的通知。"""
    created = manager_report_task.enqueue(
        user_id=LEGACY_OWNER, family_id=LEGACY_OWNER, mgr_code=MGR_CODE, legs='default'
    )
    manager_report_task._run(created['task_id'], call_llm_fn=lambda *args, **kwargs: _valid_raw())
    done = manager_report_task.get_task(created['task_id'], LEGACY_OWNER)
    assert done['status'] == STATUS_READY
    assert done['notified'] is False
    with db_f.user_session_factory()() as db:
        assert _notifications(db) == []


def test_stale_task_reaped_and_new_task_allowed(fake_facts, no_spawn):
    created = manager_report_task.enqueue(
        user_id=LEGACY_OWNER, family_id=LEGACY_OWNER, mgr_code=MGR_CODE, legs='default'
    )
    with db_f.user_session_factory()() as db:
        task = db.get(ManagerReportTask, created['task_id'])
        task.status = STATUS_DRAFTING
        task.started_at = manager_report_task._now() - timedelta(seconds=manager_report_task.RUNNING_TTL_SECONDS + 10)
        db.commit()
    stale = manager_report_task.get_task(created['task_id'], LEGACY_OWNER)
    assert stale['status'] == STATUS_FAILED
    assert stale['error'] == manager_report_task.TIMEOUT_MESSAGE
    fresh = manager_report_task.enqueue(user_id=LEGACY_OWNER, family_id=LEGACY_OWNER, mgr_code=MGR_CODE, legs='default')
    assert fresh['task_id'] != created['task_id']


def test_qc_failure_failed_without_cache_or_notification(fake_facts, no_spawn):
    created = manager_report_task.enqueue(
        user_id=LEGACY_OWNER, family_id=LEGACY_OWNER, mgr_code=MGR_CODE, legs='default'
    )
    manager_report_task._run(created['task_id'], call_llm_fn=lambda *args, **kwargs: '不是 JSON')
    done = manager_report_task.get_task(created['task_id'], LEGACY_OWNER)
    assert done['status'] == STATUS_FAILED
    assert done['result'] is None
    assert done['error'] == manager_report_task.QC_ERROR_MESSAGE
    assert '更换 LLM 源' in done['error']
    with db_f.market_session_factory()() as market_db:
        assert market_db.query(ManagerNarrativeCache).count() == 0
    with db_f.user_session_factory()() as db:
        assert _notifications(db) == []


def test_empty_upstream_response_has_distinct_message_and_refunds(fake_facts, no_spawn):
    """上游空正文与 QC 违规是两类故障：提示分开、配额退回、不缓存不发通知。"""
    created = manager_report_task.enqueue(
        user_id=LEGACY_OWNER, family_id=LEGACY_OWNER, mgr_code=MGR_CODE, legs='default'
    )
    manager_report_task._run(created['task_id'], call_llm_fn=lambda *args, **kwargs: None)
    done = manager_report_task.get_task(created['task_id'], LEGACY_OWNER)
    assert done['status'] == STATUS_FAILED
    assert done['error'] == manager_report_task.UPSTREAM_EMPTY_MESSAGE
    assert done['error'] != manager_report_task.QC_ERROR_MESSAGE
    assert done['error'] != manager_report_task.RUN_ERROR_FALLBACK
    assert '更换 LLM 源' in done['error']
    with db_f.market_session_factory()() as market_db:
        assert market_db.query(ManagerNarrativeCache).count() == 0
    with db_f.user_session_factory()() as db:
        assert _notifications(db) == []
        row = (
            db.query(manager_report_task.UserUsage)
            .filter_by(
                user_id=LEGACY_OWNER,
                feature=manager_narrative_generate.NARRATIVE_FEATURE,
                period_date=manager_report_task.now_shanghai().date(),
            )
            .first()
        )
        assert row is None or row.count == 0


def test_llm_error_refunds_quota_and_marks_failed(fake_facts, no_spawn):
    created = manager_report_task.enqueue(
        user_id=LEGACY_OWNER, family_id=LEGACY_OWNER, mgr_code=MGR_CODE, legs='default'
    )

    def _boom(*args, **kwargs):
        raise RuntimeError('upstream down')

    manager_report_task._run(created['task_id'], call_llm_fn=_boom)
    assert manager_report_task.get_task(created['task_id'], LEGACY_OWNER)['status'] == STATUS_FAILED
    with db_f.user_session_factory()() as db:
        row = (
            db.query(manager_report_task.UserUsage)
            .filter_by(
                user_id=LEGACY_OWNER,
                feature=manager_narrative_generate.NARRATIVE_FEATURE,
                period_date=manager_report_task.now_shanghai().date(),
            )
            .first()
        )
        assert row is None or row.count == 0


def test_llm_unavailable_guides_source_switch_but_quota_error_does_not(fake_facts, no_spawn):
    """LLM 服务不可用引导换源；配额耗尽属业务规则，不该误导用户换模型。"""
    from app.services.ai_recognizer.retry_policy import SERVICE_UNAVAILABLE_MESSAGE

    created = manager_report_task.enqueue(
        user_id=LEGACY_OWNER, family_id=LEGACY_OWNER, mgr_code=MGR_CODE, legs='default'
    )

    def _unavailable(*args, **kwargs):
        raise SBException(
            code=ErrorCode.OCR_SERVICE_UNAVAILABLE.code,
            message=SERVICE_UNAVAILABLE_MESSAGE,
            status_code=ErrorCode.OCR_SERVICE_UNAVAILABLE.http_status,
        )

    manager_report_task._run(created['task_id'], call_llm_fn=_unavailable)
    assert '更换 LLM 源' in manager_report_task.get_task(created['task_id'], LEGACY_OWNER)['error']

    _exhaust_quota(LEGACY_OWNER)
    with pytest.raises(SBException) as exc:
        manager_report_task.enqueue(user_id=LEGACY_OWNER, family_id=LEGACY_OWNER, mgr_code=MGR_CODE, legs='default')
    assert '更换 LLM 源' not in exc.value.message


def _exhaust_quota(user_id: int) -> None:
    manager_report_task._ensure_quota_row(user_id)
    with db_f.user_session_factory()() as db:
        row = (
            db.query(manager_report_task.UserUsage)
            .filter_by(
                user_id=user_id,
                feature=manager_narrative_generate.NARRATIVE_FEATURE,
                period_date=manager_report_task.now_shanghai().date(),
            )
            .first()
        )
        row.count = row.quota
        db.commit()


def test_quota_exhausted_enqueue_rejected_429_without_task(fake_facts, no_spawn):
    from app.core.exceptions import ErrorCode, SBException

    _exhaust_quota(LEGACY_OWNER)
    with pytest.raises(SBException) as exc:
        manager_report_task.enqueue(user_id=LEGACY_OWNER, family_id=LEGACY_OWNER, mgr_code=MGR_CODE, legs='default')
    assert exc.value.code == ErrorCode.USAGE_LIMIT_EXCEEDED.code
    assert exc.value.status_code == ErrorCode.USAGE_LIMIT_EXCEEDED.http_status
    assert '次数已用完' in exc.value.message
    with db_f.user_session_factory()() as db:
        assert db.query(ManagerReportTask).count() == 0


def test_worker_quota_exhausted_keeps_reason_in_error(fake_facts, no_spawn):
    created = manager_report_task.enqueue(
        user_id=LEGACY_OWNER, family_id=LEGACY_OWNER, mgr_code=MGR_CODE, legs='default'
    )
    # 任务已建好之后配额才被占满（并发或他处消耗）：worker 必须保留业务原因，而非通用「内部错误」
    _exhaust_quota(LEGACY_OWNER)
    manager_report_task._run(created['task_id'], call_llm_fn=lambda *args, **kwargs: _valid_raw())
    done = manager_report_task.get_task(created['task_id'], LEGACY_OWNER)
    assert done['status'] == STATUS_FAILED
    assert '次数已用完' in (done['error'] or '')
    assert done['error'] != manager_report_task.RUN_ERROR_FALLBACK


def test_private_audience_is_rejected(fake_facts, no_spawn):
    from app.core.exceptions import SBException

    with pytest.raises(SBException) as exc:
        manager_report_task.enqueue(
            user_id=LEGACY_OWNER,
            family_id=LEGACY_OWNER,
            mgr_code=MGR_CODE,
            legs='default',
            audience='private',
        )
    assert exc.value.status_code == 403


def test_cache_hit_fast_path_skips_worker(fake_facts, no_spawn, monkeypatch):
    def _never_spawn(task_id):
        raise AssertionError('缓存命中不应起 worker 线程')

    monkeypatch.setattr(manager_report_task, '_spawn', _never_spawn)
    payload = manager_narrative.parse_narrative(
        _valid_raw(), BUNDLE, expected_fingerprint=FINGERPRINT, expected_prompt_version=manager_narrative.PROMPT_VERSION
    ).model_dump()
    with db_f.market_session_factory()() as market_db:
        manager_narrative_generate.save_narrative_cache(
            market_db, MGR_CODE, 'default', FINGERPRINT, manager_narrative.PROMPT_VERSION, payload
        )
    result = manager_report_task.enqueue(
        user_id=LEGACY_OWNER, family_id=LEGACY_OWNER, mgr_code=MGR_CODE, legs='default'
    )
    assert result['status'] == STATUS_READY
    assert result['result']['narrative'] is not None
    assert result['result']['narrative']['representative_products'] is None
    assert result['notified'] is True


def test_task_is_user_isolated(fake_facts, no_spawn):
    created = manager_report_task.enqueue(
        user_id=LEGACY_OWNER, family_id=LEGACY_OWNER, mgr_code=MGR_CODE, legs='default'
    )
    assert manager_report_task.get_task(created['task_id'], 999999) is None
