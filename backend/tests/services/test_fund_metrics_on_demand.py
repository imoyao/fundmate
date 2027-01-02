# -*- coding: utf-8 -*-
"""基金收益/风险指标「缺则现算 + 落快照」按需回填（#4303）回归网。

判据重点：
1. 已有当前口径 acc_nav 快照 → 零派发（快路径）；
2. 缺快照只丢后台任务，不在主请求写库；``compare_funds`` / ``build_manager_compare``
   信封携带 ``metrics_pending``（前端据此区分「准备中 / 确实没有」）；
3. worker 全链路：净值入库 → ``FundRiskMetricsSyncJob`` 同一管线现算落快照，
   ``caliber_version`` / ``basis='acc_nav'`` 与池内基金完全一致；
4. 上游拿不到净值（无此基金 / 零新增且存量陈旧）→ 负缓存，绝不反复打外部源；
5. ``FUND_METRICS_ONDEMAND_ENABLED=0`` 一键关停，零派发。

⚠️ 一律不触网：``async_backfill._backfill_fund_nav`` 与 ``_dispatch_backfill``
在本文件内被 monkeypatch 替换；worker 全链路测试用本地种出的净值序列。
"""

from __future__ import annotations

from contextlib import closing
from datetime import timedelta

import pytest

from app.core.cache import CacheService
from app.core.db_factory import market_session_factory
from app.core.time_utils import now_shanghai
from app.services.common import async_backfill
from app.services.fund import fund_metrics_on_demand as mod
from app.services.sync.jobs.fund_risk_metrics_job import CALIBER_VERSION

CODE_A = '012414'
CODE_B = '015021'
#: 只在 manager 用例里使用：routing 测试库跨用例持久，避免与其它用例种下的快照串味
CODE_M1 = '021431'
CODE_M2 = '021432'


@pytest.fixture(autouse=True)
def _isolated(monkeypatch, request):
    """负缓存换独立命名空间：模块级实例 import 期绑定 CACHE_FILE_DIR 会读全局目录，
    文件层 TTL 又跨 pytest 进程持久，故按用例名隔离，杜绝用例间互相放负缓存。"""
    monkeypatch.setattr(mod, '_cache', CacheService(namespace=f'test_fund_metrics_on_demand_{request.node.name}'))


@pytest.fixture(autouse=True)
def _no_nav_fetch(monkeypatch):
    """worker 里的净值抓取一律替换为 no-op：全链路测试用本地种出的净值。"""
    monkeypatch.setattr(async_backfill, '_backfill_fund_nav', lambda code: None)


def _market_db():
    return market_session_factory()()


def _seed_nav(code: str, *, rows: int = 820, offset_days: int = 1):
    """种一条平滑上行的日净值序列（含 acc_nav），终点 = 昨天。"""
    today = now_shanghai().date()
    with closing(_market_db()) as db:
        for i in range(rows):
            db.add(
                DailyWorthRow(
                    code,
                    today - timedelta(days=offset_days + (rows - 1 - i)),
                    1.0 + i * 0.0005,
                )
            )
        db.commit()


def DailyWorthRow(code: str, day, nav: float):
    from app.domains.funds.models import DailyWorth

    return DailyWorth(fund_code=code, date=day, unit_nav=nav, acc_nav=nav)


def _snapshot_row(code: str):
    from app.domains.funds.models import FundRiskMetrics

    with closing(_market_db()) as db:
        return (
            db.query(FundRiskMetrics)
            .filter(
                FundRiskMetrics.fund_code == code,
                FundRiskMetrics.caliber_version == CALIBER_VERSION,
                FundRiskMetrics.basis == 'acc_nav',
            )
            .first()
        )


def _seed_snapshot(db, code: str):
    from app.domains.funds.models import FundRiskMetrics

    db.add(
        FundRiskMetrics(
            fund_code=code,
            as_of=now_shanghai().date(),
            fund_type_id=7,
            sharpe=1.0,
            annual_return=5.0,
            sample_points=100,
            basis='acc_nav',
            window_label='近3年',
            caliber_version=CALIBER_VERSION,
        )
    )
    db.commit()


def _compare(db, code_a=CODE_A, code_b=CODE_B):
    from app.services.fund.fund_compare import compare_funds

    return compare_funds(db, 1, code_a, code_b)


# ── ensure_*：主请求只读判定 + 派发 ──


def test_缺快照_派发后台(db, monkeypatch):
    dispatched = []

    def _fake_dispatch(key, target, code):
        dispatched.append((key, code))
        return True

    monkeypatch.setattr(async_backfill, '_dispatch_backfill', _fake_dispatch)
    assert mod.ensure_fund_metrics(db, CODE_A) is True
    assert dispatched == [(('fund_metrics', CODE_A), CODE_A)]
    # 批量入口：入参去重保序（B 重复出现只派发一次），返回派发成功的
    assert mod.ensure_fund_metrics_for(db, [CODE_B, CODE_B]) == [CODE_B]
    assert dispatched == [
        (('fund_metrics', CODE_A), CODE_A),
        (('fund_metrics', CODE_B), CODE_B),
    ]


def test_已有快照_零派发(monkeypatch):
    called = []

    def _fail_dispatch(key, target, code):
        called.append(code)
        return True

    monkeypatch.setattr(async_backfill, '_dispatch_backfill', _fail_dispatch)
    _seed_nav(CODE_A)
    with closing(_market_db()) as mdb:
        assert mod.backfill_fund_metrics(CODE_A, db=mdb) is True
        # 快照已固化：ensure 走快路径，绝不派发（同一 market 世界内判定）
        assert mod.ensure_fund_metrics(mdb, CODE_A) is False
    assert _snapshot_row(CODE_A) is not None
    assert called == []


def test_负缓存_不重复打外部源(db, monkeypatch):
    monkeypatch.setattr(async_backfill, '_dispatch_backfill', lambda *a: True)
    assert mod.ensure_fund_metrics(db, CODE_A) is True
    mod._remember_miss(CODE_A)
    assert mod.ensure_fund_metrics(db, CODE_A) is False


def test_跳变剔除快照同样视为已算过_不再反复派发(db, monkeypatch):
    """`basis='distorted'`（净值跳变剔除）是终态快照，不能当「缺快照」反复回填。

    修复前 `_has_snapshot` 只认 `acc_nav`：跳变基金每次请求都派发一次全历史抓取 +
    重算 + 落库，`metrics_pending` 永不收口且与请求线程争写锁。job 对这类基金照写
    一行 `distorted`（详情页也照读并带 caveat），故快路径必须认它为「已有快照」。
    """
    from app.domains.funds.models import FundRiskMetrics

    called = []
    monkeypatch.setattr(async_backfill, '_dispatch_backfill', lambda *a: (called.append(a), True)[1])
    db.add(
        FundRiskMetrics(
            fund_code=CODE_A,
            as_of=now_shanghai().date(),
            fund_type_id=7,
            sharpe=None,
            annual_return=None,
            sample_points=100,
            basis='distorted',
            window_label='近3年',
            caliber_version=CALIBER_VERSION,
        )
    )
    db.commit()
    assert mod._has_snapshot(db, CODE_A) is True
    assert mod.ensure_fund_metrics(db, CODE_A) is False
    assert called == []


def test_开关关闭_零派发(db, monkeypatch):
    called = []
    monkeypatch.setattr(async_backfill, '_dispatch_backfill', lambda *a: called.append(a))
    monkeypatch.setenv('FUND_METRICS_ONDEMAND_ENABLED', '0')
    assert mod.ensure_fund_metrics(db, CODE_A) is False
    assert mod.ensure_fund_metrics_for(db, [CODE_A, CODE_B]) == []
    assert called == []


def test_非法代码_零派发(db, monkeypatch):
    monkeypatch.setattr(async_backfill, '_dispatch_backfill', lambda *a: True)
    assert mod.ensure_fund_metrics(db, '12ab') is False
    assert mod.ensure_fund_metrics(db, '') is False


# ── worker：净值入库 → 同一管线现算落快照 ──


def test_worker_全链路_落快照口径一致():
    _seed_nav(CODE_A)
    with closing(_market_db()) as mdb:
        assert mod.backfill_fund_metrics(CODE_A, db=mdb) is True
        # 幂等：已有快照后再跑直接退出
        assert mod.backfill_fund_metrics(CODE_A, db=mdb) is False
    row = _snapshot_row(CODE_A)
    assert row is not None
    # 口径与池内基金完全一致：同 caliber、同 acc_nav basis、指标有值而非空壳
    assert row.caliber_version == CALIBER_VERSION
    assert row.basis == 'acc_nav'
    assert row.sample_points and row.sample_points > 700
    assert row.annual_return is not None
    assert row.sharpe is not None
    assert row.ret_1m is not None


def test_worker_上游无净值_进负缓存():
    with closing(_market_db()) as mdb:
        assert mod.backfill_fund_metrics(CODE_A, db=mdb) is False  # 无净值、抓取 no-op
    assert mod._cache.get(f'fund_metrics_miss:{CODE_A}') is not None


def test_worker_抓取零新增且存量陈旧_进负缓存():
    # 只种 60 天前的几行：抓取 no-op ⇒ 零新增且 latest 陈旧 ⇒ 判上游失败
    _seed_nav(CODE_A, rows=3, offset_days=60)
    with closing(_market_db()) as mdb:
        assert mod.backfill_fund_metrics(CODE_A, db=mdb) is False
    assert mod._cache.get(f'fund_metrics_miss:{CODE_A}') is not None
    assert _snapshot_row(CODE_A) is None


def test_worker_负缓存期内不再触发():
    _seed_nav(CODE_A, rows=3, offset_days=60)
    with closing(_market_db()) as mdb:
        assert mod.backfill_fund_metrics(CODE_A, db=mdb) is False
        assert mod.backfill_fund_metrics(CODE_A, db=mdb) is False  # 第二次直接被负缓存挡住


# ── 信封：compare_funds / build_manager_compare 携带 metrics_pending ──


def test_compare_信封带_metrics_pending(db, monkeypatch):
    monkeypatch.setattr(async_backfill, '_dispatch_backfill', lambda *a: True)
    data = _compare(db)
    assert data['metrics_pending'] == [CODE_A, CODE_B]
    # 有快照的那只不再出现在 pending 里（区分「准备中」与「确实没有」）。
    # 判定世界一致：快照经 routing 会话种入（worker 落库正确性由 market 世界的
    # 全链路用例覆盖，两世界在测试环境是不同的库，不能混用）。
    _seed_snapshot(db, CODE_A)
    data = _compare(db)
    assert data['metrics_pending'] == [CODE_B]


def test_compare_全部有快照_metrics_pending为空(db, monkeypatch):
    called = []

    def _fail_dispatch(key, target, code):
        called.append(code)
        return True

    monkeypatch.setattr(async_backfill, '_dispatch_backfill', _fail_dispatch)
    _seed_snapshot(db, CODE_A)
    _seed_snapshot(db, CODE_B)
    data = _compare(db)
    assert data['metrics_pending'] == []
    assert called == []


def test_manager_compare_信封带_metrics_pending(db, monkeypatch):
    """经理对比复用同一机制：代表作缺快照时 pending 列出代表作代码。"""
    monkeypatch.setattr(async_backfill, '_dispatch_backfill', lambda *a: True)
    from app.domains.funds.models import Manager
    from app.services.manager import manager_compare as mc

    def _holdings(_db, mgr_code):
        code = CODE_M1 if mgr_code == 'A1' else CODE_M2
        return {'fund_code': code, 'basis': None, 'empty_reason': None}

    def _representative(_db, _mgr_id):
        return {'fund_code': None}

    monkeypatch.setattr(mc, 'build_manager_holdings', _holdings)
    monkeypatch.setattr(mc, 'build_manager_representative', _representative)
    monkeypatch.setattr(mc, 'get_fund_style_history', lambda *a, **k: {'points': []})
    db.add(Manager(mgr_code='A1', name='张三'))
    db.add(Manager(mgr_code='A2', name='李四'))
    db.commit()
    data = mc.build_manager_compare(db, 'MGR_A1,MGR_A2')
    assert data['metrics_pending'] == [CODE_M1, CODE_M2]


def test_派发异常不影响对比主流程(db, monkeypatch):
    def _boom(key, target, code):
        raise RuntimeError('dispatch boom')

    monkeypatch.setattr(async_backfill, '_dispatch_backfill', _boom)
    data = _compare(db)
    assert data['metrics_pending'] == []
    assert data['funds'][0]['xirr']['xirr_reason'] is not None
