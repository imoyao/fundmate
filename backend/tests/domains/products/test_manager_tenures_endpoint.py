# -*- coding: utf-8 -*-
"""#3719 ``GET /api/products/manager-tenures/`` 契约测试。

验证只读端点：本地有段走本地、禁用/失败时空段降级、日期参数裁剪、非法入参 400。
一律不触网：``_fetch_fundfof`` monkeypatch；本地种子写 market 域隔离库。
"""

from contextlib import closing
from datetime import date

import pytest

from app.core.cache import CacheService
from app.core.db_factory import market_session_factory
from app.domains.funds.models import Fund, Manager, ManagerTenure
from app.services.manager import manager_tenure_overlay as mod

URL = '/api/products/manager-tenures/'


@pytest.fixture(autouse=True)
def _isolated(monkeypatch):
    monkeypatch.setattr(mod, '_cache', CacheService(namespace='test_tenure_endpoint'))
    mod.reset_state()
    monkeypatch.setenv('FUNDFOF_TENURE_ENABLED', '0')  # 默认禁远端，端点测试只验本地/降级
    yield
    mod.reset_state()


def _seed_local():
    with closing(market_session_factory()()) as db:
        fund = Fund(fund_code='001763', name='测试基金')
        db.add(fund)
        db.flush()
        mgr = Manager(name='刘晓龙', mgr_code='HSPN001')
        db.add(mgr)
        db.flush()
        db.add(
            ManagerTenure(
                fund_id=fund.id,
                mgr_id=mgr.id,
                start_date=date(2016, 1, 1),
                end_date=date(2018, 1, 1),
                current=False,
            )
        )
        db.commit()


def test_endpoint_local_segments(client):
    """本地有任期 → 200 + data 含 segments/bands/source，信封合规。"""
    _seed_local()
    resp = client.get(URL, query_string={'symbol': '001763'})
    assert resp.status_code == 200
    body = resp.get_json()
    assert body['message'] == 'ok'
    data = body['data']
    assert data['source'] == 'local'
    assert data['fund_code'] == '001763'
    assert data['segments'][0]['manager_name'] == '刘晓龙'
    assert data['bands'][0]['is_co_managed'] is False


def test_endpoint_empty_degrades_without_error(client):
    """无任期数据的基金 → 200 + 空段空带（不 404、不报错）。"""
    resp = client.get(URL, query_string={'symbol': '999999'})
    assert resp.status_code == 200
    data = resp.get_json()['data']
    assert data['segments'] == []
    assert data['bands'] == []
    assert data['source'] == ''


def test_endpoint_clips_bands_to_date_window(client):
    """传 start/end → 色带裁到窗口，窗口外的段不出现在 bands。"""
    _seed_local()
    resp = client.get(
        URL,
        query_string={'symbol': '001763', 'start': '2017-01-01', 'end': '2017-12-31'},
    )
    assert resp.status_code == 200
    data = resp.get_json()['data']
    assert len(data['bands']) == 1
    assert data['bands'][0]['start'] == '2017-01-01'
    assert data['bands'][0]['end'] == '2017-12-31'


def test_endpoint_outside_window_no_bands(client):
    resp = client.get(
        URL,
        query_string={'symbol': '001763', 'start': '2020-01-01', 'end': '2020-12-31'},
    )
    assert resp.status_code == 200
    assert resp.get_json()['data']['bands'] == []


def test_endpoint_missing_symbol_422(client):
    """parse_query 校验失败走 APIFlask 标准 422（与产品域其他端点一致）。"""
    resp = client.get(URL)
    assert resp.status_code == 422


def test_endpoint_invalid_date_422(client):
    resp = client.get(URL, query_string={'symbol': '001763', 'start': 'not-a-date'})
    assert resp.status_code == 422
