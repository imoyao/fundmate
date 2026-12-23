# -*- coding: utf-8 -*-
"""`GET /api/products/manager-score/` 契约测试（经理详情页「经理评分」区块）。

覆盖：

1. 未登录 / 未连接 → 200 + 两个源 ``not_connected``（零上游调用，不伪造数据）；
2. 缺参 → 422；经理不存在 → 404；
3. 已连接且命中/拉取成功 → ``status='ok'`` + 归一化 payload + 落库；
4. 出参不含内部编号 ``personal_code``。
"""

from __future__ import annotations

from contextlib import closing

from app.core.db_factory import market_session_factory
from app.domains.funds.models import FundCompany, Manager, ManagerScore
from app.services.manager import manager_score as score
from app.services.manager import manager_score_sources as sources

SCORE_URL = '/api/products/manager-score/'
MGR_CODE = '4202a53a90fb'


def _seed():
    with closing(market_session_factory()()) as db:
        comp = db.query(FundCompany).filter(FundCompany.name == '易方达基金').first()
        if comp is None:
            comp = FundCompany(code='T9001', name='易方达基金')
            db.add(comp)
            db.flush()
        mgr = db.query(Manager).filter(Manager.mgr_code == MGR_CODE).first()
        if mgr is None:
            mgr = Manager(mgr_code=MGR_CODE, name='张坤', company_id=comp.id)
            db.add(mgr)
        db.commit()


def test_missing_param_returns_422(client):
    resp = client.get(SCORE_URL)
    assert resp.status_code == 422


def test_unknown_manager_returns_404(client):
    resp = client.get(SCORE_URL, query_string={'mgr_code': 'no_such_code'})
    assert resp.status_code == 404


def test_not_connected_returns_honest_empty_without_upstream(client, monkeypatch):
    _seed()

    def boom(*a, **k):
        raise AssertionError('未连接时不得打上游')

    monkeypatch.setattr(sources, 'fetch_htbr', boom)
    monkeypatch.setattr(sources, 'fetch_ttfund', boom)
    resp = client.get(SCORE_URL, query_string={'mgr_code': 'MGR_' + MGR_CODE.upper()})
    assert resp.status_code == 200
    data = resp.get_json()['data']
    assert data['mgr_code'] == MGR_CODE
    assert [s['provider'] for s in data['sources']] == ['htbr', 'ttfund']
    for src in data['sources']:
        assert src['status'] == 'not_connected'
        assert src['connected'] is False
        assert src['payload'] is None


def test_connected_source_returns_normalized_payload_and_persists(client, monkeypatch):
    _seed()
    monkeypatch.setattr(score, '_connected_set', lambda user_id: frozenset({'htbr'}))
    monkeypatch.setattr(score, '_resolve_htbr_code', lambda db_, manager, user_id: '101001615')
    # 后台取数改成同步执行：首访仍回 pending，落库在本次请求内完成
    monkeypatch.setattr(
        score,
        '_start_background',
        lambda bind, mgr_code, provider, user_id: score._background_fetch(bind, mgr_code, provider, user_id),
    )
    score._INFLIGHT.clear()
    score._FAILED.clear()

    def fake_htbr(user_id, *, personal_code, invoke=None):
        rows = [
            ('综合评价', 1978, 3513),
            ('盈利能力', 2906, 3161),
            ('业绩稳定性', 2539, 3158),
            ('选股', 1568, 1654),
            ('择时', 856, 1654),
            ('风险控制能力', 768, 3010),
            ('个人能力', 36, 3513),
        ]
        payload = sources.normalize_htbr(
            {
                'records': [
                    {
                        'aspect': aspect,
                        'top': top,
                        'num': num,
                        'enddate': '2026-12-18',
                        'typename': '全部基金',
                    }
                    for aspect, top, num in rows
                ]
            }
        )
        payload['personal_code'] = personal_code
        return payload

    monkeypatch.setattr(sources, 'fetch_htbr', fake_htbr)

    # 首访：pending（不再让浏览器等 10 秒以上的冷启动）
    cold = client.get(SCORE_URL, query_string={'mgr_code': MGR_CODE}, headers={'X-User-Id': '1'})
    assert cold.status_code == 200
    assert {s['provider']: s['status'] for s in cold.get_json()['data']['sources']}['htbr'] == 'pending'

    resp = client.get(SCORE_URL, query_string={'mgr_code': MGR_CODE}, headers={'X-User-Id': '1'})
    assert resp.status_code == 200
    data = resp.get_json()['data']
    by_provider = {s['provider']: s for s in data['sources']}
    htbr = by_provider['htbr']
    assert htbr['status'] == 'ok'
    assert htbr['as_of'] == '2026-12-18'
    assert len(htbr['payload']['dimensions']) == 7
    assert htbr['payload']['dimensions'][0]['label'] == '综合评分'
    assert 'personal_code' not in htbr['payload']
    # 未连接的另一源不泄露数据
    assert by_provider['ttfund']['status'] == 'not_connected'
    assert by_provider['ttfund']['payload'] is None
    with closing(market_session_factory()()) as db:
        assert db.query(ManagerScore).filter_by(mgr_code=MGR_CODE, provider='htbr').count() == 1
