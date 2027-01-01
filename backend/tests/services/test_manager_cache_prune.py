# -*- coding: utf-8 -*-
"""经理深度分析缓存的热集保留 + LRU 上限（#4039）判据。

钉住四件事：

1. **保留集永不淘汰**：自选经理 / 持仓基金的在任经理，哪怕它的缓存比冷经理旧得多；
2. **两层上限都在生效**：每经理上限（挡「日更一行」）× 冷经理个数上限（挡「遍历全库」），
   任一单独存在都不够——只做 LRU，50 位经理就能把容量占满；
3. **写入路径自带上限**：新指纹落库后压掉本经理的历史，避免「等到超线才收敛」期间白写；
4. **拿不到保留集就不动手**：`HotSetUnavailable` 时一行都不删（否则最贵的缓存先没）。

变异探针（去掉保留 / 放松上限 / 关掉 trim 后必转红）写在对应用例的 docstring 里。
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta

import pytest

from app.core.time_utils import now_shanghai
from app.domains.funds.models import (
    Fund,
    FundManager,
    Manager,
    ManagerAnalysisCache,
    ManagerTenure,
)
from app.domains.positions.models import Position
from app.domains.watchlist.models import WatchlistItem
from app.services.manager import manager_cache_prune as svc

HOT_MGR = 'hot000000001'
COLD_MGR = 'cold00000002'
NOW = now_shanghai().replace(tzinfo=None)


def _row(row_id: int, mgr: str, days_ago: int = 0) -> svc.CacheRow:
    return svc.CacheRow(id=row_id, mgr_code=mgr, computed_at=NOW - timedelta(days=days_ago))


# ── 1. 判定（纯函数）──


def test_hot_manager_keeps_newest_rows_only():
    """同一经理超过每人上限时，只留最新的几份；旧指纹随窗口前移已不可能命中。

    变异探针：把 `hot_per_manager` 调大（或去掉切片）→ `drop_ids` 变空，本用例转红。
    """
    rows = [_row(1, HOT_MGR, 0), _row(2, HOT_MGR, 1), _row(3, HOT_MGR, 2), _row(4, HOT_MGR, 3)]
    plan = svc.plan_prune(rows, {HOT_MGR}, hot_per_manager=3)
    assert plan.keep_ids == [1, 2, 3]
    assert plan.drop_ids == [4]
    assert plan.stats['dropped_by_manager_cap'] == 1


def test_hot_manager_is_kept_even_if_oldest():
    """保留集优先于 LRU：热经理的缓存再旧也不淘汰（它的重算最贵、回看最频繁）。

    变异探针：把 `hot_managers` 传空（等于去掉保留规则）→ 热经理掉进 LRU 排序尾部被删。
    """
    rows = [_row(1, HOT_MGR, 90), _row(2, COLD_MGR, 0)]
    plan = svc.plan_prune(rows, {HOT_MGR}, lru_cap=0)
    assert plan.keep_ids == [1]
    assert plan.drop_ids == [2]


def test_cold_managers_follow_lru_order():
    """冷经理按「最近一次计算」排 LRU；超出容量的整位淘汰（每人只留 1 份）。"""
    rows = [
        _row(1, 'c1', 5),
        _row(2, 'c2', 1),
        _row(3, 'c3', 3),
        _row(4, 'c2', 2),  # c2 的旧份：本人最新是 2 号（1 天前）
    ]
    plan = svc.plan_prune(rows, set(), lru_cap=2)
    assert plan.keep_ids == [2, 3]
    assert sorted(plan.drop_ids) == [1, 4]
    assert plan.stats['kept_cold_managers'] == 2


def test_cold_keeps_only_one_row_per_manager():
    """冷经理本人也按每人上限收敛：连看三天就有三行，留最新一份足够。"""
    rows = [_row(1, 'c1', 0), _row(2, 'c1', 1), _row(3, 'c1', 2)]
    plan = svc.plan_prune(rows, set(), lru_cap=10, cold_per_manager=1)
    assert plan.keep_ids == [1]
    assert sorted(plan.drop_ids) == [2, 3]


def test_zero_capacity_drops_all_cold_but_keeps_hot():
    """容量为 0 的边界：冷经理全删、保留集照旧——不能因为 cap=0 把热集也带走。"""
    rows = [_row(1, HOT_MGR, 10), _row(2, COLD_MGR, 0)]
    plan = svc.plan_prune(rows, {HOT_MGR}, lru_cap=0)
    assert plan.keep_ids == [1]


def test_plan_is_stable_for_missing_computed_at():
    """`computed_at` 缺失按最旧处理，且不得抛异常（历史行 / 老库可能为 NULL）。"""
    rows = [
        svc.CacheRow(id=1, mgr_code='c1', computed_at=None),
        _row(2, 'c1', 0),
    ]
    plan = svc.plan_prune(rows, set(), lru_cap=10)
    assert plan.keep_ids == [2]
    assert plan.drop_ids == [1]


def test_stats_split_explains_why_rows_were_dropped():
    """两个删除来源必须分开报：一个是「同经理留太多份」，一个是「冷经理太多」。"""
    rows = [_row(i, HOT_MGR, i) for i in range(1, 6)] + [_row(9, 'c9', 0)]
    plan = svc.plan_prune(rows, {HOT_MGR}, hot_per_manager=2, lru_cap=0)
    assert plan.stats['dropped_by_manager_cap'] == 3
    assert plan.stats['dropped_by_lru'] == 1


# ── 2. 落库：prune / trim / 巡检 ──


def _seed_cache(db, mgr: str, count: int, days_ago_start: int = 0, fingerprint_prefix: str = 'fp'):
    for idx in range(count):
        db.add(
            ManagerAnalysisCache(
                mgr_code=mgr,
                fingerprint=f'{fingerprint_prefix}-{mgr}-{idx}',
                algo_version='v1',
                as_of='2026-12-24',
                payload_json={'available': True},
                computed_at=NOW - timedelta(days=days_ago_start + idx),
            )
        )
    db.commit()


def test_prune_deletes_rows_and_commits(db):
    _seed_cache(db, HOT_MGR, 4)
    _seed_cache(db, COLD_MGR, 1)
    stats = svc.prune(db, hot_managers={HOT_MGR})
    assert stats['deleted'] == 1
    assert db.query(ManagerAnalysisCache).filter(ManagerAnalysisCache.mgr_code == HOT_MGR).count() == 3
    assert db.query(ManagerAnalysisCache).filter(ManagerAnalysisCache.mgr_code == COLD_MGR).count() == 1


def test_prune_with_no_drop_writes_nothing(db):
    _seed_cache(db, HOT_MGR, 2)
    stats = svc.prune(db, hot_managers={HOT_MGR})
    assert stats['deleted'] == 0
    assert db.query(ManagerAnalysisCache).count() == 2


def test_trim_manager_keeps_newest_three(db):
    """写入路径逐位压缩：新指纹一落库，旧的就压掉（不等表涨到触发线）。

    变异探针：把 `after_write` 里的 `trim_manager` 去掉 → 本用例转红。
    """
    _seed_cache(db, HOT_MGR, 6)
    deleted = svc.trim_manager(db, HOT_MGR)
    assert deleted == 3
    left = db.query(ManagerAnalysisCache.fingerprint).filter(ManagerAnalysisCache.mgr_code == HOT_MGR).all()
    assert len(left) == svc.HOT_ROWS_PER_MANAGER


def test_after_write_swallows_failures(db, monkeypatch):
    """清理是维护动作：它失败不该把「看深度分析」这个主操作弄失败。"""

    def _boom(*args, **kwargs):
        raise RuntimeError('prune 炸了')

    monkeypatch.setattr(svc, 'trim_manager', _boom)
    svc.after_write(db, HOT_MGR)  # 不抛即通过


def test_after_write_respects_switch(db, monkeypatch):
    monkeypatch.setenv('MANAGER_ANALYSIS_PRUNE_ENABLED', '0')
    _seed_cache(db, HOT_MGR, 6)
    svc.after_write(db, HOT_MGR)
    assert db.query(ManagerAnalysisCache).count() == 6, '开关关停时不得删除任何行'


def test_maybe_prune_only_when_over_trigger(db, monkeypatch):
    monkeypatch.setattr(svc, 'PRUNE_TRIGGER_ROWS', 3)
    svc.reset_state()
    _seed_cache(db, HOT_MGR, 2)
    assert svc.maybe_prune(db) is None
    _seed_cache(db, COLD_MGR, 5)
    stats = svc.maybe_prune(db)
    assert stats is not None and stats['deleted'] > 0


def test_maybe_prune_is_throttled(db, monkeypatch):
    """热集本身逼近触发线时，不能让每次请求都扫全表。"""
    monkeypatch.setattr(svc, 'PRUNE_TRIGGER_ROWS', 1)
    svc.reset_state()
    _seed_cache(db, HOT_MGR, 4)
    assert svc.maybe_prune(db, force=True) is not None
    assert svc.maybe_prune(db) is None, '节流窗口内第二次不应再判'


# ── 3. 热集口径（user 域）──


def test_hot_set_covers_watchlist_and_held_funds(db):
    """自选里的经理 ∪ 持仓/自选基金的在任经理。"""
    comp = Manager(mgr_code=HOT_MGR, name='热经理')
    db.add(comp)
    db.flush()
    fund = Fund(fund_code='100001', name='测试基金')
    db.add(fund)
    db.flush()
    db.add(FundManager(fund_id=fund.id, mgr_id=comp.id))
    db.add(
        ManagerTenure(
            fund_id=fund.id,
            mgr_id=comp.id,
            start_date=datetime(2020, 1, 1).date(),
            current=True,
        )
    )
    db.add(WatchlistItem(symbol='MGR_' + COLD_MGR.upper(), name='自选经理', asset_type='manager'))
    db.add(WatchlistItem(symbol='100001', name='自选基金', asset_type='fund'))
    db.add(Position(symbol='100001', symbol_norm='OTC:100001', name='持仓基金'))
    db.commit()

    hot = svc.hot_manager_codes(db)
    assert HOT_MGR in hot, '持仓基金的在任经理必须进保留集'
    assert COLD_MGR in hot, '自选里的经理必须进保留集'


def test_watchlist_manager_keyed_by_asset_type_not_symbol_prefix(db):
    """自选经理的判据是 `asset_type='manager'`：symbol 是裸码（无 `MGR_` 前缀）也要读出裸小写码。

    这是本次改动的关键收益——热集**不依赖 symbol 前缀写法**。若按前缀筛，将来把自选里的
    经理 symbol 迁成裸码时会「读空热集」⇒ 自动 prune 把仍在用的经理深度分析缓存当冷集删掉。
    变异探针：把查询改回 `WHERE symbol LIKE 'MGR%'`（或按前缀过滤）→ 本用例转红。
    """
    db.add(WatchlistItem(symbol=HOT_MGR.upper(), name='裸码自选经理', asset_type='manager'))
    db.commit()

    assert svc.read_watchlist_manager_codes(db) == {HOT_MGR}


def test_watchlist_manager_ignores_non_manager_rows_even_with_prefix(db):
    """`asset_type` 是权威判据：非经理行即使 symbol 带前缀也不得算进经理热集。

    取舍见 `read_watchlist_manager_codes` docstring：不为「asset_type 为空但 symbol 带前缀」
    的历史行保留前缀兜底——那等于把本次要收口的前缀判据原样搬回来。
    """
    db.add(WatchlistItem(symbol='MGR_' + HOT_MGR, name='带前缀但非经理', asset_type='fund'))
    db.add(WatchlistItem(symbol='100001', name='自选基金', asset_type='fund'))
    db.commit()

    assert svc.read_watchlist_manager_codes(db) == set()


def test_watchlist_manager_codes_raises_when_table_missing(db, monkeypatch):
    """拿不到 watchlist 表时抛 `HotSetUnavailable`，不得退化成空热集（空热集 ⇒ 误删）。"""
    monkeypatch.setattr(svc, '_has_table', lambda _db, _table: False)
    with pytest.raises(svc.HotSetUnavailable):
        svc.read_watchlist_manager_codes(db)


def test_missing_source_table_raises_instead_of_empty_hot_set(db, monkeypatch):
    """缺表时不能退化成空集——「全库皆冷集」会让最贵的缓存先被删。"""
    monkeypatch.setattr(svc, 'HOT_SOURCE_TABLES', ('positions', 'watchlist', 'no_such_table'))
    with pytest.raises(svc.HotSetUnavailable):
        svc.read_hot_fund_codes(db)


def test_prune_refuses_to_run_when_hot_set_unavailable(db, monkeypatch):
    _seed_cache(db, HOT_MGR, 4)

    def _boom(*args, **kwargs):
        raise svc.HotSetUnavailable('user 库不可用')

    monkeypatch.setattr(svc, 'hot_manager_codes', _boom)
    with pytest.raises(svc.HotSetUnavailable):
        svc.prune(db)
    assert db.query(ManagerAnalysisCache).count() == 4, '拿不到保留集时一行都不能删'


# ── 4. 巡检：只读 + 落审计 ──


def test_measure_is_read_only(db, monkeypatch):
    monkeypatch.setattr(svc, 'FLAG_ROWS', 1)
    _seed_cache(db, HOT_MGR, 3)
    stats = svc.measure(db)
    assert stats['rows'] == 3
    assert stats['flagged'] is True
    assert db.query(ManagerAnalysisCache).count() == 3, '体检不得删除任何行'


def test_check_records_ok_and_is_read_back(db, monkeypatch):
    """落库能被读回：读不回 ⇒ 判定永远停在「首次巡检」（#3078 的教训）。"""
    from app.services.common import cold_set_guard  # noqa: F401 - 仅为确保同模块加载

    _seed_cache(db, HOT_MGR, 2)
    out = svc.run_check_and_record(db)
    assert out['status'] == svc.STATUS_OK
    rows = db.execute(
        __import__('sqlalchemy').text('SELECT stats FROM sync_logs WHERE job_name = :j'), {'j': svc.JOB_NAME}
    ).fetchall()
    assert rows and json.loads(rows[-1][0])['rows'] == 2


def test_check_flags_when_over_flag_line(db, monkeypatch):
    monkeypatch.setattr(svc, 'FLAG_ROWS', 2)
    _seed_cache(db, HOT_MGR, 3)
    out = svc.run_check_and_record(db)
    assert out['status'] == svc.STATUS_FLAGGED
    assert out['stats']['flagged'] is True


def test_capacity_constants_are_pinned():
    """上限本身要被钉住：悄悄调大就等于没有上限，而且不会有别的用例转红。

    变异探针：把 `LRU_MANAGER_CAP` 改成 5000 / `HOT_ROWS_PER_MANAGER` 改成 50 →
    本用例立刻失败。（口径依据见模块 docstring 的真库实测：单行 9.2KB、冷经理重算最贵 22.9s。）
    """
    assert svc.HOT_ROWS_PER_MANAGER <= 3
    assert svc.LRU_MANAGER_CAP <= 200
    assert svc.COLD_ROWS_PER_MANAGER <= 1
    assert svc.PRUNE_TRIGGER_ROWS <= 2000
    assert svc.FLAG_ROWS <= 2400
