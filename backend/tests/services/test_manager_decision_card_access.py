# -*- coding: utf-8 -*-
"""私人决策卡数据库层授权与审核流程（#4157，设计稿 §7）。"""

from __future__ import annotations

from datetime import timedelta

import pytest

from app.core.exceptions import SBException
from app.core.time_utils import now_shanghai
from app.models.manager_decision_card_access import (
    BASIS_HIGH_WEIGHT,
    STATUS_APPROVED,
    STATUS_PENDING,
    STATUS_REJECTED,
    STATUS_REVOKED,
    ManagerDecisionCardAccess,
)
from app.models.manager_decision_card_audit import (
    ACTION_APPROVE,
    ACTION_REJECT,
    ACTION_REQUEST,
    ACTION_REVOKE,
    ManagerDecisionCardAudit,
)
from app.services.manager import manager_decision_card_access as access
from app.services.manager import manager_narrative
from tests.services.test_manager_narrative import _payload

USER_ID = 42
REVIEWER_ID = 7


@pytest.fixture
def reviewer(monkeypatch):
    monkeypatch.setenv(access.ENV_REVIEWER_IDS, str(REVIEWER_ID))


def _audits(db):
    return db.query(ManagerDecisionCardAudit).filter(ManagerDecisionCardAudit.user_id == USER_ID).all()


def test_no_row_and_non_approved_states_fail_closed(db):
    assert access.get_access(db, USER_ID)['granted'] is False
    with pytest.raises(SBException) as exc:
        access.require_private_access(db, USER_ID)
    assert exc.value.status_code == 403

    for status in (STATUS_PENDING, STATUS_REJECTED, STATUS_REVOKED):
        db.add(ManagerDecisionCardAccess(user_id=USER_ID, status=status))
        db.commit()
        assert access.get_access(db, USER_ID)['granted'] is False
        with pytest.raises(SBException):
            access.require_private_access(db, USER_ID)
        db.query(ManagerDecisionCardAccess).filter_by(user_id=USER_ID).delete()
        db.commit()


def test_approved_grants_private_and_expired_revokes(db, reviewer):
    state = access.request_access(db, USER_ID, BASIS_HIGH_WEIGHT, '长期跟踪')
    assert state['status'] == STATUS_PENDING
    assert state['granted'] is False
    assert [_a.action for _a in _audits(db)] == [ACTION_REQUEST]

    state = access.review_access(db, target_user_id=USER_ID, decision=ACTION_APPROVE, actor=REVIEWER_ID)
    assert state['status'] == STATUS_APPROVED
    assert state['granted'] is True
    assert access.require_private_access(db, USER_ID)['granted'] is True
    assert manager_narrative.strip_for_audience(_payload(), 'private')['representative_products'] is not None

    row = db.query(ManagerDecisionCardAccess).filter_by(user_id=USER_ID).first()
    row.expires_at = now_shanghai() - timedelta(minutes=1)
    db.commit()
    assert access.get_access(db, USER_ID)['status'] == 'expired'
    with pytest.raises(SBException):
        access.require_private_access(db, USER_ID)


def test_review_requires_env_whitelist_and_appends_audit(db, monkeypatch):
    monkeypatch.delenv(access.ENV_REVIEWER_IDS, raising=False)
    assert access.is_reviewer(REVIEWER_ID) is False
    with pytest.raises(SBException) as exc:
        access.review_access(db, target_user_id=USER_ID, decision=ACTION_APPROVE, actor=REVIEWER_ID)
    assert exc.value.status_code == 403

    monkeypatch.setenv(access.ENV_REVIEWER_IDS, f'{REVIEWER_ID},99')
    access.request_access(db, USER_ID, BASIS_HIGH_WEIGHT)
    access.review_access(db, target_user_id=USER_ID, decision=ACTION_REJECT, actor=REVIEWER_ID, note='材料不足')
    assert access.get_access(db, USER_ID)['status'] == STATUS_REJECTED
    access.review_access(db, target_user_id=USER_ID, decision=ACTION_APPROVE, actor=REVIEWER_ID)
    assert access.get_access(db, USER_ID)['granted'] is True
    # 已授权用户重复申请不会降级
    assert access.request_access(db, USER_ID, BASIS_HIGH_WEIGHT)['granted'] is True
    access.review_access(db, target_user_id=USER_ID, decision=ACTION_REVOKE, actor=REVIEWER_ID)
    assert access.get_access(db, USER_ID)['status'] == STATUS_REVOKED
    assert [a.action for a in _audits(db)] == [
        ACTION_REQUEST,
        ACTION_REJECT,
        ACTION_APPROVE,
        ACTION_REVOKE,
    ]
