# -*- coding: utf-8 -*-
"""经理深度报告热集动态表与离线预生成（#4150，设计稿 §6）。"""

from datetime import date

from app.domains.funds.models import Fund, FundManager, Manager, ManagerAnalysisCache, ManagerScore
from app.domains.usage.models import UserUsage
from app.domains.watchlist.models import WatchlistItem
from app.models.manager_report_hotset import ManagerReportHotset
from app.services.manager import manager_narrative, manager_narrative_generate, manager_report_hotset
from tests.services.test_manager_narrative import BUNDLE, FINGERPRINT, _payload


def _seed_managers(db):
    fund = Fund(fund_code='005827', name='易方达蓝筹精选')
    db.add(fund)
    db.flush()
    star = Manager(
        mgr_code='aaaaaaaaaaaa',
        name='高规模经理',
        sum_scale=800.0,
        appointment_date=date(2012, 1, 1),
        best_return=10.0,
    )
    newcomer = Manager(
        mgr_code='bbbbbbbbbbbb',
        name='高收益小规模',
        sum_scale=1.0,
        appointment_date=date(2025, 1, 1),
        best_return=300.0,
    )
    db.add_all([star, newcomer])
    db.flush()
    db.add_all(
        [
            FundManager(fund_id=fund.id, mgr_id=star.id),
            ManagerAnalysisCache(
                mgr_code=star.mgr_code,
                fingerprint='f' * 64,
                algo_version='test',
                payload_json=dict(BUNDLE),
                as_of=date.today(),
            ),
            ManagerScore(mgr_code=star.mgr_code, provider='htbr', payload_json={}),
        ]
    )
    db.commit()
    return star, newcomer


def test_hotset_not_sorted_by_return_and_cold_start_has_no_behavior(db):
    star, newcomer = _seed_managers(db)
    rows = manager_report_hotset.compute_hotset(db)
    assert rows
    assert rows[0]['mgr_code'] == star.mgr_code  # 高收益但小规模/缺数据的经理排不到首位
    assert rows[0]['behavior_score'] == 0.0  # 冷启动零行为，权重为 0
    assert rows[0]['completeness_score'] == 0.75
    assert all('best_return' not in row for row in rows)
    assert db.query(ManagerReportHotset).count() == len(rows)
    # 周重算幂等
    again = manager_report_hotset.compute_hotset(db)
    assert [r['mgr_code'] for r in again] == [r['mgr_code'] for r in rows]


def test_behavior_dimension_activates_after_watchlist_data(db):
    star, newcomer = _seed_managers(db)
    db.add(WatchlistItem(symbol=f'MGR_{newcomer.mgr_code.upper()}', asset_type='manager'))
    db.commit()
    rows = {r['mgr_code']: r for r in manager_report_hotset.compute_hotset(db)}
    assert rows[newcomer.mgr_code]['behavior_score'] == 1.0
    assert rows[star.mgr_code]['behavior_score'] == 0.0


def test_behavior_counts_bare_code_manager_symbol(db):
    """自选经理 symbol 为裸码（无 `MGR_` 前缀）时，行为维度照样生效。

    判据是 `asset_type='manager'` 而非 symbol 前缀——否则将来迁裸码后行为维度会静默归零
    （权重悄悄退回冷启动的 60/40，没有任何报错）。变异探针：把过滤改回
    `WatchlistItem.symbol.like('MGR_%')` → 本用例的 behavior_score 变成 0.0，转红。
    """
    star, newcomer = _seed_managers(db)
    db.add(WatchlistItem(symbol=newcomer.mgr_code, asset_type='manager'))
    db.commit()
    rows = {r['mgr_code']: r for r in manager_report_hotset.compute_hotset(db)}
    assert rows[newcomer.mgr_code]['behavior_score'] == 1.0
    assert rows[newcomer.mgr_code]['reasons_json']['behavior_hits'] == 1
    assert rows[star.mgr_code]['behavior_score'] == 0.0


def test_pregenerate_respects_cap_skips_cache_and_charges_no_user_quota(db, monkeypatch):
    star, _ = _seed_managers(db)
    manager_report_hotset.compute_hotset(db)
    monkeypatch.setattr(
        'app.services.manager.manager_deep_analysis.build_manager_deep_analysis',
        lambda *args, **kwargs: {**BUNDLE, 'fact_fingerprint': FINGERPRINT},
    )
    monkeypatch.setattr(manager_narrative_generate, 'invoke_and_parse', lambda *args, **kwargs: _payload())
    stats = manager_report_hotset.pregenerate_hotset(db, cap=2)
    assert stats['generated'] == 2
    assert db.query(manager_narrative_generate.ManagerNarrativeCache).count() == 2
    assert db.query(UserUsage).filter_by(feature=manager_narrative_generate.NARRATIVE_FEATURE).count() == 0
    # 第二次命中缓存、零模型调用
    stats2 = manager_report_hotset.pregenerate_hotset(db, cap=2)
    assert stats2['cached'] == 2
    assert stats2['generated'] == 0


def test_pregenerate_qc_failure_not_cached(db, monkeypatch):
    _seed_managers(db)
    manager_report_hotset.compute_hotset(db)
    monkeypatch.setattr(
        'app.services.manager.manager_deep_analysis.build_manager_deep_analysis',
        lambda *args, **kwargs: {**BUNDLE, 'fact_fingerprint': FINGERPRINT},
    )
    monkeypatch.setattr(
        manager_narrative_generate,
        'invoke_and_parse',
        lambda *args, **kwargs: (_ for _ in ()).throw(manager_narrative.NarrativeQCError(['json: bad'])),
    )
    stats = manager_report_hotset.pregenerate_hotset(db, cap=5)
    assert stats['degraded'] >= 1
    assert db.query(manager_narrative_generate.ManagerNarrativeCache).count() == 0
