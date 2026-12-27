# -*- coding: utf-8 -*-
"""`GET /api/products/manager-deep-analysis/` 端点契约测试。

重点钉住 **`MGR_<code>` 前缀形态**：前端详情页传的是自选 symbol（大写带前缀），
而 `managers.mgr_code` 存裸小写码。漏剥前缀 ⇒ 视图 `abort(404)` ⇒ 前端显示
「深度分析暂时取不到，稍后再试。」（2026-12-23 实测每个经理详情页都中招）。
"""

from __future__ import annotations

from contextlib import closing
from datetime import datetime

from app.core.db_factory import market_session_factory
from app.domains.entitlements.models import Entitlement
from app.domains.funds.models import FundCompany, Manager

URL = '/api/products/manager-deep-analysis/'
MGR_CODE = 'abcdef123456'


def _seed(db, grant: bool = True):
    """经理在 market 域、权益在 user 域（`db` 夹具即 user 域），分别落库。"""
    with closing(market_session_factory()()) as mdb:
        comp = FundCompany(code='T9001', name='测试基金')
        mdb.add(comp)
        mdb.flush()
        mdb.add(Manager(mgr_code=MGR_CODE, name='测试经理', company_id=comp.id))
        mdb.commit()
    if grant:
        db.add(
            Entitlement(
                family_id=1,
                feature='manager-deep-analysis',
                granted=True,
                granted_at=datetime.utcnow(),
                source='test',
            )
        )
        db.commit()


def test_prefixed_symbol_returns_200_not_404(client, db):
    """`MGR_<code>`（大写带前缀）必须解析到同一位经理，而不是「经理不存在」。"""
    _seed(db)
    resp = client.get(URL, query_string={'mgr_code': 'MGR_' + MGR_CODE.upper()})
    assert resp.status_code == 200, resp.get_json()
    data = resp.get_json()['data']
    assert data['mgr_code'] == MGR_CODE
    assert data['name'] == '测试经理'


def test_bare_code_also_returns_200(client, db):
    """裸码（小写 / 大写）同样要通，避免只修了一种形态。"""
    _seed(db)
    for code in (MGR_CODE, MGR_CODE.upper()):
        resp = client.get(URL, query_string={'mgr_code': code})
        assert resp.status_code == 200, resp.get_json()


def test_unknown_manager_still_404(client, db):
    _seed(db)
    resp = client.get(URL, query_string={'mgr_code': 'MGR_NO_SUCH_CODE'})
    assert resp.status_code == 404


def test_without_entitlement_still_gated(client, db):
    """未开通权益 → 403 + 1007（付费墙），不能被 404 掩盖。"""
    _seed(db, grant=False)
    resp = client.get(URL, query_string={'mgr_code': 'MGR_' + MGR_CODE.upper()})
    assert resp.status_code == 403
    assert resp.get_json()['error_code'] == 1007


def _usage_count(db, family_id: int = 1) -> int:
    from app.domains.usage.models import UserUsage
    from app.services.manager.manager_deep_quota import QUOTA_FEATURE, month_period

    row = (
        db.query(UserUsage)
        .filter(
            UserUsage.user_id == family_id,
            UserUsage.feature == QUOTA_FEATURE,
            UserUsage.period_date == month_period(),
        )
        .first()
    )
    return row.count if row else 0


def test_same_manager_cache_hit_zero_charge(client, db):
    """#4038：同一经理重复打开命中缓存，只扣一次「首次分析」。"""
    _seed(db)
    for _ in range(2):
        resp = client.get(URL, query_string={'mgr_code': MGR_CODE})
        assert resp.status_code == 200, resp.get_json()
    assert _usage_count(db) == 1


def test_new_manager_charges_one_more(client, db):
    """#4038：新经理首次计算 +1（按 family_id 家庭共享计数）。"""
    _seed(db)
    assert client.get(URL, query_string={'mgr_code': MGR_CODE}).status_code == 200
    assert _usage_count(db) == 1
    with closing(market_session_factory()()) as mdb:
        mdb.add(Manager(mgr_code='fedcba654321', name='另一位经理', company_id=1))
        mdb.commit()
    assert client.get(URL, query_string={'mgr_code': 'fedcba654321'}).status_code == 200
    assert _usage_count(db) == 2


def test_over_quota_returns_explicit_429(client, db, monkeypatch):
    """#4038：超限返回 3004 / 429 明确错误码，且不写新缓存。"""
    monkeypatch.setenv('MANAGER_DEEP_ANALYSIS_MONTHLY_QUOTA', '1')
    _seed(db)
    assert client.get(URL, query_string={'mgr_code': MGR_CODE}).status_code == 200
    with closing(market_session_factory()()) as mdb:
        mdb.add(Manager(mgr_code='fedcba654321', name='另一位经理', company_id=1))
        mdb.commit()
    resp = client.get(URL, query_string={'mgr_code': 'fedcba654321'})
    assert resp.status_code == 429
    assert resp.get_json()['error_code'] == 3004
    assert _usage_count(db) == 1


def test_default_unlimited_row_at_old_cap_still_200(client, db, monkeypatch):
    """2026-12-27 起默认不设上限：旧 20/月 写满的行（count=20/quota=20）仍能继续首次分析。"""
    from app.domains.usage.models import UserUsage
    from app.services.manager.manager_deep_quota import QUOTA_FEATURE, month_period

    monkeypatch.delenv('MANAGER_DEEP_ANALYSIS_MONTHLY_QUOTA', raising=False)
    _seed(db)
    db.add(
        UserUsage(
            user_id=1,
            feature=QUOTA_FEATURE,
            period_date=month_period(),
            count=20,
            quota=20,
        )
    )
    db.commit()
    resp = client.get(URL, query_string={'mgr_code': MGR_CODE})
    assert resp.status_code == 200, resp.get_json()
    assert _usage_count(db) == 21
