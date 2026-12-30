# -*- coding: utf-8 -*-
"""#3719 任期数据出口：本地优先 / fundfof 兜底 / 禁用 / 降级 / 缓存。

一律不触网：``_fetch_fundfof`` 在本文件被 monkeypatch；本地路径用 db 夹具写入
真实 ``Manager`` / ``Fund`` / ``ManagerTenure`` 行（不是 mock 数据）。
"""

from contextlib import closing
from datetime import date

import pytest

from app.core.cache import CacheService
from app.core.db_factory import market_session_factory
from app.domains.funds.models import Fund, Manager, ManagerTenure
from app.services.manager import manager_tenure_overlay as mod

CODE = '001763'


@pytest.fixture(autouse=True)
def _isolated(monkeypatch):
    monkeypatch.setattr(mod, '_cache', CacheService(namespace='test_manager_tenure_overlay'))
    mod.reset_state()
    monkeypatch.delenv('FUNDFOF_TENURE_ENABLED', raising=False)
    yield
    mod.reset_state()


def _patch_fundfof(monkeypatch, payload, calls):
    def _fake(code):
        calls.append(code)
        if isinstance(payload, Exception):
            raise payload
        return payload

    monkeypatch.setattr(mod, '_fetch_fundfof', _fake)


def _fundfof_payload():
    """fundfof 001763.OF 实测形态（6 段，含 in_current 与重复姓名）。"""
    return [
        {
            'manager_name': '刘晓龙',
            'manager_code': 'A',
            'begin_date': '2015-12-09',
            'end_date': '2017-03-28',
            'is_current': 0,
            'days_in_office': 475,
        },
        {
            'manager_name': '刘晓龙',
            'manager_code': 'B',
            'begin_date': '2015-12-09',
            'end_date': '2017-03-28',
            'is_current': 0,
            'days_in_office': 475,
        },
        {
            'manager_name': '邱璟旻',
            'manager_code': 'C',
            'begin_date': '2016-04-20',
            'end_date': '2018-08-06',
            'is_current': 0,
            'days_in_office': 838,
        },
        {
            'manager_name': '林英睿',
            'manager_code': 'D',
            'begin_date': '2016-12-16',
            'end_date': '2026-07-10',
            'is_current': 0,
            'days_in_office': 3493,
        },
        {
            'manager_name': '丁一凡',
            'manager_code': 'E',
            'begin_date': '2025-10-16',
            'end_date': None,
            'is_current': 1,
            'days_in_office': 377,
        },
        {
            'manager_name': '陈宇庭',
            'manager_code': 'F',
            'begin_date': '2026-07-10',
            'end_date': None,
            'is_current': 1,
            'days_in_office': 110,
        },
    ]


def _seed_local(db):
    fund = Fund(fund_code=CODE, name='广发多因子')
    db.add(fund)
    db.flush()
    mgr = Manager(name='本地经理', mgr_code='LOCAL001')
    db.add(mgr)
    db.flush()
    db.add(ManagerTenure(fund_id=fund.id, mgr_id=mgr.id, start_date=date(2020, 1, 1), end_date=None, current=True))
    db.commit()


def test_local_first_no_remote(monkeypatch):
    """本地有段时零外部请求，source=local。"""
    with closing(market_session_factory()()) as write_db:
        _seed_local(write_db)
    calls = []
    _patch_fundfof(monkeypatch, _fundfof_payload(), calls)
    with closing(market_session_factory()()) as fresh:
        result = mod.build_manager_tenure_overlay(fresh, CODE)
    assert result['source'] == 'local'
    assert [s['manager_name'] for s in result['segments']] == ['本地经理']
    assert calls == []


def test_remote_when_no_local(monkeypatch):
    """本地 0 段 → fundfof 兜底，6 段归一、含在任段、共管合并。"""
    calls = []
    _patch_fundfof(monkeypatch, _fundfof_payload(), calls)
    with closing(market_session_factory()()) as fresh:
        result = mod.build_manager_tenure_overlay(
            db=fresh, fund_code=CODE, view_start=date(2015, 1, 1), view_end=date(2026, 12, 31)
        )
    assert calls == [CODE]
    assert result['source'] == 'fundfof'
    assert len(result['segments']) == 6
    current = [s for s in result['segments'] if s['is_current']]
    assert len(current) >= 1
    assert any(b['is_co_managed'] for b in result['bands'])


def test_disabled_skips_remote(monkeypatch):
    """FUNDFOF_TENURE_ENABLED=0 时不打网络，返回空。"""
    monkeypatch.setenv('FUNDFOF_TENURE_ENABLED', '0')
    calls = []
    _patch_fundfof(monkeypatch, _fundfof_payload(), calls)
    result = mod.build_manager_tenure_overlay(db=None, fund_code=CODE)
    assert result['segments'] == [] and result['bands'] == [] and result['source'] == ''
    assert calls == []


def test_remote_failure_degrades(monkeypatch):
    """fundfof 抛异常 → 静默降级为空，不外抛。"""
    calls = []
    _patch_fundfof(monkeypatch, RuntimeError('boom'), calls)
    result = mod.build_manager_tenure_overlay(db=None, fund_code=CODE)
    assert result['source'] == ''
    assert result['segments'] == [] and result['bands'] == []
    assert calls == [CODE]


def test_remote_empty_degrades(monkeypatch):
    """fundfof 空 data → 空段。"""
    _patch_fundfof(monkeypatch, [], [])
    result = mod.build_manager_tenure_overlay(db=None, fund_code=CODE)
    assert result['segments'] == [] and result['source'] == ''


def test_negative_cache_skips_repeat_fetch(monkeypatch):
    """失败进负缓存，第二次不再打网络。"""
    calls = []
    _patch_fundfof(monkeypatch, RuntimeError('boom'), calls)
    mod.build_manager_tenure_overlay(db=None, fund_code=CODE)
    mod.build_manager_tenure_overlay(db=None, fund_code=CODE)
    assert calls == [CODE]


def test_success_cache_skips_repeat_fetch(monkeypatch):
    """成功结果进缓存，第二次不再打网络。"""
    calls = []
    _patch_fundfof(monkeypatch, _fundfof_payload(), calls)
    mod.build_manager_tenure_overlay(db=None, fund_code=CODE)
    mod.build_manager_tenure_overlay(db=None, fund_code=CODE)
    assert calls == [CODE]


def test_invalid_code_returns_empty():
    result = mod.build_manager_tenure_overlay(db=None, fund_code='abc')
    assert result['fund_code'] == '' and result['segments'] == []


class TestEnabled:
    @pytest.mark.parametrize('raw', ['0', 'false', 'no', 'OFF'])
    def test_disabled(self, monkeypatch, raw):
        monkeypatch.setenv('FUNDFOF_TENURE_ENABLED', raw)
        assert mod.enabled() is False

    def test_default_on(self, monkeypatch):
        monkeypatch.delenv('FUNDFOF_TENURE_ENABLED', raising=False)
        assert mod.enabled() is True
