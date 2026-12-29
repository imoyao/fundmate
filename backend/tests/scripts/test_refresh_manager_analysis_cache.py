# -*- coding: utf-8 -*-
"""旧缓存刷新入口的单测（P5-1 #4180）。

钉死三条纪律：
1. **只认当前版本**：算法版本落后或六维度缺 `coverage` 的行一律判旧，不靠时间猜；
2. **只认真实重算**：没有产出当前版本行就一行不删，失败经理的旧行原样保留；
3. **删除范围受限**：只清「本次重算成功的经理」名下旧行，不碰其他经理，重复执行幂等。
"""

from __future__ import annotations

import os
import sys

_SCRIPTS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..', 'scripts'))
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

import refresh_manager_analysis_cache as cli  # noqa: E402

from app.domains.funds.models import ManagerAnalysisCache  # noqa: E402
from app.services.manager import manager_cache_refresh as svc  # noqa: E402

MGR_A = 'aaa000000001'
MGR_B = 'bbb000000002'


def _payload(*, complete: bool = True) -> dict:
    block = {'coverage': 'unavailable', 'available': False}
    data = {dim: dict(block) for dim in svc.FACT_DIMENSIONS}
    if not complete:
        data.pop('holdings_detail')
    return data


def _seed(db, mgr: str, algo: str, *, complete: bool = True, fp: str = 'fp') -> ManagerAnalysisCache:
    row = ManagerAnalysisCache(
        mgr_code=mgr,
        fingerprint=fp,
        algo_version=algo,
        payload_json=_payload(complete=complete),
    )
    db.add(row)
    db.commit()
    return row


def test_is_current_payload_requires_algo_and_all_six_dimensions():
    assert svc.is_current_payload(_payload(), svc.ALGO_VERSION)
    assert not svc.is_current_payload(_payload(complete=False), svc.ALGO_VERSION)
    assert not svc.is_current_payload(_payload(), 'v3')
    assert not svc.is_current_payload({'holdings_detail': {'available': True}}, svc.ALGO_VERSION)
    assert not svc.is_current_payload(None, svc.ALGO_VERSION)


def test_stale_summary_is_read_only_and_groups_by_algo(db):
    current = svc.ALGO_VERSION
    _seed(db, MGR_A, 'v3', fp='old-a1')
    _seed(db, MGR_A, current, complete=False, fp='current-incomplete')
    _seed(db, MGR_B, current, fp='new-b')
    before = db.query(ManagerAnalysisCache).count()
    stats = svc.stale_summary(db)
    assert stats['total_rows'] == before == 3
    assert stats['stale_rows'] == 2
    assert stats['stale_managers'] == [MGR_A]
    assert stats['stale_by_algo'] == {'v3': 1, current: 1}
    assert db.query(ManagerAnalysisCache).count() == before


def test_refresh_manager_deletes_only_own_stale_rows_and_is_idempotent(db):
    _seed(db, MGR_A, 'v3', fp='old-a')
    _seed(db, MGR_B, 'v3', fp='old-b')

    def fake_rebuild(session, mgr_code, refresh=False):
        assert refresh is True
        fp = 'current-' + mgr_code
        row = (
            session.query(ManagerAnalysisCache)
            .filter(ManagerAnalysisCache.mgr_code == mgr_code, ManagerAnalysisCache.fingerprint == fp)
            .first()
        )
        if row is None:
            row = _seed(session, mgr_code, svc.ALGO_VERSION, fp=fp)
        return row.payload_json

    res = svc.refresh_manager(db, MGR_A, rebuild=fake_rebuild)
    assert res['ok'] and res['deleted'] == 1
    rows = db.query(ManagerAnalysisCache).all()
    assert sorted((r.mgr_code, r.algo_version) for r in rows) == [(MGR_A, svc.ALGO_VERSION), (MGR_B, 'v3')]

    again = svc.refresh_manager(db, MGR_A, rebuild=fake_rebuild)
    assert again['ok'] and again['deleted'] == 0
    assert db.query(ManagerAnalysisCache).count() == 2


def test_refresh_manager_keeps_stale_rows_on_failure(db):
    _seed(db, MGR_A, 'v3', fp='old-a')

    def bad_rebuild(session, mgr_code, refresh=False):
        raise RuntimeError('上游数据源超时')

    res = svc.refresh_manager(db, MGR_A, rebuild=bad_rebuild)
    assert not res['ok']
    assert '上游数据源超时' in res['error']
    assert res['deleted'] == 0
    assert db.query(ManagerAnalysisCache).count() == 1


def test_refresh_all_continues_after_one_manager_fails(db):
    _seed(db, MGR_A, 'v3', fp='old-a')
    _seed(db, MGR_B, 'v2', fp='old-b')

    def partial_rebuild(session, mgr_code, refresh=False):
        if mgr_code == MGR_A:
            raise ValueError('经理不存在')
        return _seed(session, mgr_code, svc.ALGO_VERSION, fp='cur-b').payload_json

    stats = svc.refresh_all(db, rebuild=partial_rebuild)
    assert stats['attempted'] == 2
    assert stats['refreshed'] == 1
    assert stats['deleted'] == 1
    assert [f['mgr_code'] for f in stats['failed']] == [MGR_A]
    assert stats['after']['stale_rows'] == 1
    assert stats['after']['stale_managers'] == [MGR_A]
    text = cli.format_text(stats, applied=True)
    assert '已删旧行' in text and MGR_A in text
