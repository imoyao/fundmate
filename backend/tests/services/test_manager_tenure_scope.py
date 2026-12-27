# -*- coding: utf-8 -*-
"""自选经理的任期覆盖回归（#3982 后续）。

守的是「配了提醒却永不响」这一族：`manager_tenure` job 的目标池此前只来自
「持仓 ∪ 自选**基金**」，而 `orchestrator.resolve_targets` 按 6 位数字判 fund
⇒ 自选里跟的**经理**（`MGR_<mgr_code>`）被直接丢掉，他名下的基金一次都没被抓过。

真库实测（2026-12-23）：冯汉杰 / 谭丽 / 余懿 的 `manager_tenures` 均为 **0 行**，
而逐只 F10 视察 8/8、12/12、11/11 都现任命中 —— 缺的是「去抓」，不是「抓不到」。
"""

from datetime import date

import pytest

from app.domains.families.models import Family
from app.domains.funds.models import ChannelLink, Fund, FundManager, Manager, ManagerTenure
from app.domains.watchlist.models import WatchlistItem
from app.services.adapters.manager_tenure import ManagerTenureAdapter
from app.services.manager import manager_fund_scope as scope
from app.services.sync.jobs.manager_tenure_job import ManagerTenureSyncJob


def _ensure_family(db, family_id: int = 1) -> None:
    if db.query(Family.id).filter(Family.id == family_id).first() is None:
        db.add(Family(id=family_id, name=f'家庭{family_id}'))
        db.flush()


def _seed_fund(db, code: str, name: str = '测试基金') -> Fund:
    fund = db.query(Fund).filter(Fund.fund_code == code).first()
    if fund is None:
        fund = Fund(fund_code=code, name=name)
        db.add(fund)
        db.flush()
    return fund


def _seed_manager(db, mgr_code: str, name: str) -> Manager:
    mgr = db.query(Manager).filter(Manager.mgr_code == mgr_code).first()
    if mgr is None:
        mgr = Manager(mgr_code=mgr_code, name=name)
        db.add(mgr)
        db.flush()
    return mgr


def _watch_manager(db, mgr_code: str, name: str, family_id: int = 1) -> WatchlistItem:
    _ensure_family(db, family_id)
    item = WatchlistItem(
        symbol=f'MGR_{mgr_code.upper()}',
        name=name,
        family_id=family_id,
        asset_type='manager',
        venue='',
        market='',
    )
    db.add(item)
    db.flush()
    return item


@pytest.fixture(autouse=True)
def _clean(db):
    yield
    db.query(WatchlistItem).delete()
    db.query(ManagerTenure).delete()
    db.query(FundManager).delete()
    db.query(Manager).delete()
    db.query(Fund).delete()
    db.query(ChannelLink).filter(ChannelLink.link_type == 'share_class').delete()
    db.commit()


def test_no_watchlisted_manager_means_no_extra_codes(db):
    """没人跟经理 ⇒ 原样返回，不额外抓任何基金。"""
    assert scope.manager_fund_codes(db)['codes'] == []
    assert scope.extend_codes_with_manager_funds(db, ['005827']) == ['005827']


def test_watchlisted_manager_funds_are_added(db):
    mgr = _seed_manager(db, '595bd7bccc33', '冯汉杰')
    for code in ('000477', '020168'):
        fund = _seed_fund(db, code)
        db.add(FundManager(fund_id=fund.id, mgr_id=mgr.id))
    _watch_manager(db, '595bd7bccc33', '冯汉杰')
    db.flush()

    merged = scope.extend_codes_with_manager_funds(db, ['005827'])
    assert merged == ['005827', '000477', '020168'], '原有顺序在前，新增按代码升序附后'


def test_merge_is_idempotent(db):
    mgr = _seed_manager(db, '595bd7bccc33', '冯汉杰')
    fund = _seed_fund(db, '000477')
    db.add(FundManager(fund_id=fund.id, mgr_id=mgr.id))
    _watch_manager(db, '595bd7bccc33', '冯汉杰')
    db.flush()

    once = scope.extend_codes_with_manager_funds(db, ['005827'])
    twice = scope.extend_codes_with_manager_funds(db, once)
    assert once == twice


def test_scope_merges_across_families(db):
    """任期表是市场域共享数据：A 家跟的经理对 B 家同样有价值，不按家庭过滤。"""
    mgr = _seed_manager(db, '595bd7bccc33', '冯汉杰')
    fund = _seed_fund(db, '000477')
    db.add(FundManager(fund_id=fund.id, mgr_id=mgr.id))
    _watch_manager(db, '595bd7bccc33', '冯汉杰', family_id=2)
    db.flush()

    assert scope.manager_fund_codes(db)['codes'] == ['000477']


def test_truncation_is_visible_not_silent(db):
    """超限必须报出来（截断悄悄发生时，等于悄悄漏提醒）。"""
    mgr = _seed_manager(db, '595bd7bccc33', '冯汉杰')
    for i in range(3):
        fund = _seed_fund(db, f'00000{i}')
        db.add(FundManager(fund_id=fund.id, mgr_id=mgr.id))
    _watch_manager(db, '595bd7bccc33', '冯汉杰')
    db.flush()

    payload = scope.manager_fund_codes(db, limit=2)
    assert payload['truncated'] is True
    assert payload['total'] == 3
    assert len(payload['codes']) == 2


def test_share_class_siblings_are_added(db):
    """只跟/只持 C 份额时，A 份额也要进目标池（各有独立 fund_id，任期不会共享）。

    真实库 2026-12-27：519771(C) 有任期，519770(A) 0 行 ⇒ 519770 上的已卸任经理
    被读成「在任」。份额兄弟须由 ``channel_links.share_class`` 补齐。
    """
    _seed_fund(db, '519770', '交银优择回报灵活配置混合A')
    _seed_fund(db, '519771', '交银优择回报灵活配置混合C')
    db.add(
        ChannelLink(
            link_type='share_class',
            from_symbol='519770',
            to_symbol='519771',
            from_name='交银优择回报灵活配置混合A',
            to_name='交银优择回报灵活配置混合C',
            match_type='share_class_suffix',
            source='auto',
        )
    )
    db.flush()

    merged = scope.extend_codes_with_manager_funds(db, ['519771'])
    assert merged == ['519771', '519770'], '只持 C 也要抓 A 的任期'
    assert scope.extend_codes_with_manager_funds(db, merged) == merged, '幂等'


def test_job_fetches_manager_funds_even_with_empty_targets(db, monkeypatch):
    """空 targets 也要抓自选经理的基金——否则「只跟了经理」的用户永远没有任期行。

    这是**唯一**允许的补充来源（上限 250 只）；全库兜底仍被禁。
    """
    mgr = _seed_manager(db, '595bd7bccc33', '冯汉杰')
    fund = _seed_fund(db, '000477', '广发主题领先混合A')
    db.add(FundManager(fund_id=fund.id, mgr_id=mgr.id))
    _watch_manager(db, '595bd7bccc33', '冯汉杰')
    db.flush()

    job = ManagerTenureSyncJob(ManagerTenureAdapter(), db)
    fetched = []

    def fake_fetch(code):
        fetched.append(code)
        return [{'manager_name': '冯汉杰', 'start_date': date(2024, 1, 1), 'end_date': None}]

    monkeypatch.setattr(job.adapter, 'fetch_tenures', fake_fetch)
    data = job._fetch_data(False, [])

    assert fetched == ['000477']
    assert [item['fund_code'] for item in data] == ['000477']
