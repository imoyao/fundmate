# -*- coding: utf-8 -*-
"""`GET /api/products/manager-series/` 端点契约测试（#4056）。

报告页序列端点是「派生」而非「并列」：结论走 `manager-deep-analysis`（有指纹缓存、
扣首次分析额度），序列走本端点（不缓存、不扣额度）。这里钉住四件事：
前缀归一化、付费门禁、经理不存在 404、以及**不消耗分析额度**。
"""

from __future__ import annotations

from contextlib import closing
from datetime import datetime

from app.core.db_factory import market_session_factory
from app.domains.entitlements.models import Entitlement
from app.domains.funds.models import FundCompany, Manager
from app.domains.usage.models import UserUsage
from app.services.manager.manager_deep_quota import QUOTA_FEATURE, month_period

URL = '/api/products/manager-series/'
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
    """`MGR_<code>`（大写带前缀）必须解析到同一位经理。"""
    _seed(db)
    resp = client.get(URL, query_string={'mgr_code': 'MGR_' + MGR_CODE.upper()})
    assert resp.status_code == 200, resp.get_json()
    data = resp.get_json()['data']
    assert data['manager']['mgr_code'] == MGR_CODE
    # 无净值数据时显式给 available=False，不伪造空曲线
    assert data['available'] is False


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


def test_series_does_not_consume_analysis_quota(client, db):
    """序列是纯派生数据：反复打开报告页不能把「首次分析」额度扣光。"""
    _seed(db)
    for _ in range(3):
        resp = client.get(URL, query_string={'mgr_code': MGR_CODE})
        assert resp.status_code == 200, resp.get_json()
    row = (
        db.query(UserUsage)
        .filter(
            UserUsage.user_id == 1,
            UserUsage.feature == QUOTA_FEATURE,
            UserUsage.period_date == month_period(),
        )
        .first()
    )
    assert row is None or row.count == 0
