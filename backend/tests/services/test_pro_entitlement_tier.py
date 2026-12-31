# -*- coding: utf-8 -*-
"""Pro 单档继承判据的纯函数测试（``services/pro/pro_entitlement_tier.py``，D196 源 CNB #1941）。

HTTP 层的三态契约由 ``tests/domains/products/test_pro_entitlement_gate.py`` 钉；
本文件只测判据本体（不建 app）：继承、显式撤销优先、过期优先、状态位同口径。
"""

from datetime import datetime, timedelta

from app.domains.entitlements.models import Entitlement
from app.services.entitlements.check import PRO_FEATURES, check_entitlement, get_pro_status
from app.services.pro.pro_entitlement_tier import resolve


def _row(db, feature, *, granted=True, expires_at=None):
    db.add(
        Entitlement(
            family_id=1,
            feature=feature,
            granted=granted,
            granted_at=datetime.utcnow(),
            expires_at=expires_at,
            source='test',
        )
    )
    db.commit()


def test_missing_feature_inherits_any_active_pro_row(db):
    """只有 pro-insight ⇒ 没有行的 pro-diagnosis 继承放行（不新增一道墙）。"""
    _row(db, 'pro-insight')

    r = check_entitlement(db, 1, 'pro-diagnosis')
    assert (r.granted, r.reason) == (True, 'ok')


def test_no_rows_at_all_is_not_granted(db):
    assert check_entitlement(db, 1, 'pro-diagnosis').reason == 'not_granted'


def test_own_row_wins_even_when_revoked(db):
    """自己那行 granted=False ⇒ 以行为准，不被别的有效 feature 继承绕过。"""
    _row(db, 'pro-insight')
    _row(db, 'pro-diagnosis', granted=False)

    r = check_entitlement(db, 1, 'pro-diagnosis')
    assert (r.granted, r.reason) == (False, 'not_granted')


def test_own_row_expired_reports_expired(db):
    _row(db, 'pro-insight')
    _row(db, 'pro-diagnosis', expires_at=datetime.utcnow() - timedelta(days=1))

    r = check_entitlement(db, 1, 'pro-diagnosis')
    assert (r.granted, r.reason) == (False, 'expired')


def test_only_expired_rows_grant_nothing(db):
    _row(db, 'pro-insight', expires_at=datetime.utcnow() - timedelta(days=1))

    r = check_entitlement(db, 1, 'pro-risk')
    assert (r.granted, r.reason) == (False, 'not_granted')


def test_direct_tier_call_matches_wrapper(db):
    """包装层只做白名单校验 + 透传，判据本体与 resolve 同一结论。"""
    _row(db, 'pro-risk')

    assert resolve(db, 1, 'pro-diagnosis', PRO_FEATURES)[0] is True
    assert resolve(db, 1, 'pro-diagnosis', PRO_FEATURES)[2] == 'ok'


def test_status_map_matches_gate_verdict(db):
    """状态位不得与门禁说两套话：只开一位 ⇒ 其余位同样 granted。"""
    _row(db, 'pro-insight')

    status = get_pro_status(db, 1)
    assert set(status) == set(PRO_FEATURES)
    assert all(item['granted'] is True for item in status.values())
