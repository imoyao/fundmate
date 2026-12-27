# -*- coding: utf-8 -*-
"""`GET /api/products/manager-say-do/` 端点契约（P2 说与做一致性，#4037）。

本端点与 `manager-deep-analysis` 最大的差别是**会触达外部源**，因此除了三态（200/403/404）
还要钉住两件「不能用错误码表达」的事：

1. 上游失败一律 **200 + `available=false` + `reason`**，绝不 500——前端那一块独立降级，
   不能因为它在页面上把整张深度分析卡掉。
2. 关停开关生效时**一次请求都不发**，但端点仍返回 200（功能降级 ≠ 接口故障）。
"""

from __future__ import annotations

from contextlib import closing
from datetime import datetime

import pytest

from app.core.db_factory import market_session_factory
from app.domains.entitlements.models import Entitlement
from app.domains.funds.models import Fund, FundCompany, FundManager, Manager
from app.services.manager import manager_say_do as say_do

URL = '/api/products/manager-say-do/'
MGR_CODE = 'abcdef123456'
FUND = '002863'

_CONTENT = (
    '报告期内基金投资策略和运作分析\n'
    '2026年三季度，其中TMT、高端制造行业出口、医药生物产业BD授权保持双位数甚至三位数增长。\n'
    '本基金重点配置于泛科技领域。'
)

_RECORD = {
    'report_date': '2026-09-30',
    'report_type_des': '季报',
    'fund_name': '测试成长A',
    'content': _CONTENT,
    'mentioned_industry_count': 1,
    'consistent_count': 0,
    'inconsistent_count': 1,
    'analysis_detail': [
        {
            'node_type': '经理提及行业',
            'action_tag': '反向清仓',
            'consistency_status': '不一致',
            'manager_view': '看好医药生物产业BD授权带来的机会。',
            'industry_name': '医药生物',
            'industry_data': [
                {
                    'name': '医药生物',
                    'tier': '一级行业',
                    'ratio_in_nv': 0.0,
                    'change_label': '清仓',
                    'ratio_change': -0.05,
                }
            ],
        }
    ],
}


def _seed(db, grant: bool = True):
    """经理与基金在 market 域，权益在 user 域（`db` 夹具即 user 域）。"""
    with closing(market_session_factory()()) as mdb:
        comp = FundCompany(code='T9001', name='测试基金')
        mdb.add(comp)
        mdb.flush()
        mgr = Manager(mgr_code=MGR_CODE, name='测试经理', company_id=comp.id)
        mdb.add(mgr)
        mdb.flush()
        fund = Fund(fund_code=FUND, name='测试成长A')
        mdb.add(fund)
        mdb.flush()
        mdb.add(FundManager(fund_id=fund.id, mgr_id=mgr.id))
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


@pytest.fixture(autouse=True)
def _reset_state():
    say_do.reset_state()
    yield
    say_do.reset_state()


def test_returns_block_with_locatable_quote(client, db, monkeypatch):
    _seed(db)
    monkeypatch.setattr(say_do, 'fetch_consistency', lambda code: ([_RECORD], None))
    resp = client.get(URL, query_string={'mgr_code': 'MGR_' + MGR_CODE.upper()})
    assert resp.status_code == 200, resp.get_json()
    data = resp.get_json()['data']
    assert data['available'] is True
    assert data['label'] == say_do.LABEL_DRIFT
    node = data['nodes'][0]
    assert node['quote'] and node['quote'] in _CONTENT
    assert 'fundfof' in data['source_note']


def test_upstream_failure_returns_200_and_degrades(client, db, monkeypatch):
    """上游失败不能 500：本块独立降级，不该带走整张深度分析卡。"""
    _seed(db)
    monkeypatch.setattr(say_do, 'fetch_consistency', lambda code: (None, '上游 HTTP 503'))
    resp = client.get(URL, query_string={'mgr_code': MGR_CODE})
    assert resp.status_code == 200
    data = resp.get_json()['data']
    assert data['available'] is False
    assert '503' in data['reason']


def test_disabled_switch_never_calls_upstream(client, db, monkeypatch):
    _seed(db)
    calls = []
    monkeypatch.setattr(say_do, 'fetch_consistency', lambda code: calls.append(code) or ([], None))
    monkeypatch.setenv('MANAGER_SAY_DO_ENABLED', '0')
    resp = client.get(URL, query_string={'mgr_code': MGR_CODE})
    assert resp.status_code == 200
    assert resp.get_json()['data']['available'] is False
    assert calls == []


def test_unknown_manager_404(client, db):
    _seed(db)
    resp = client.get(URL, query_string={'mgr_code': 'MGR_NO_SUCH_CODE'})
    assert resp.status_code == 404


def test_without_entitlement_is_gated(client, db):
    """未开通权益 → 403 + 1007（付费墙），与深度分析同档，不能被 404 掩盖。"""
    _seed(db, grant=False)
    resp = client.get(URL, query_string={'mgr_code': MGR_CODE})
    assert resp.status_code == 403
    assert resp.get_json()['error_code'] == 1007
