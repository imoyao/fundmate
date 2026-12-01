# -*- coding: utf-8 -*-
"""策略状态跃迁预警 job 回归（#2225 P1 / 设计 §9 T02 验收三条 + 四处登记）。

覆盖：
1. 逐家庭独立事务：3 个家庭里第 2 个抛异常 ⇒ 家庭 1、3 的通知与快照仍在库；
2. 幂等：同家庭同一天跑两次 ⇒ 第二次 `signal_created=0` 且 `skipped_same_asof>0`；
3. 空持仓家庭计入 `skipped_no_holding`；
4. 四处登记齐全（`_JOB_TEMPLATES` / `REST_DAY_JOB_NAMES` / `build_execution_plan` /
   `orchestrator._register_jobs`）——`periodic_review` 当年漏了第 3 处，于是
   一次性进程路径上「看起来在跑其实没跑」。
"""

from datetime import date, datetime, timedelta

import pytest

from app.services.daily_scheduler import (
    REST_DAY_JOB_NAMES,
    _JOB_TEMPLATES,
    load_config,
)
from app.services.strategy_engine import signal_alerts as sa
from app.services.strategy_engine.signal_alerts import SOURCE_TYPE
from app.services.sync.jobs.strategy_signal_job import StrategySignalJob
from app.services.sync.orchestrator import DataSyncOrchestrator, build_execution_plan

D0 = date(2025, 1, 1)

#: 先涨后跌：最后 60 个点里净值跌破 20 日线但仍高于/低于 60 日线，
#: 让 trend_following 落到 reduce 或 sell（只关心「在预警区间内」，不锁死是哪一档）。
FALLING = [
    1.0 + i * (0.30 / 199) if i < 200 else 1.30 - (i - 200) * 0.004 for i in range(260)
]


def _seed_nav(db, symbol: str, values) -> None:
    from app.domains.funds.models import DailyWorth

    for i, value in enumerate(values):
        db.add(DailyWorth(fund_code=symbol, date=D0 + timedelta(days=i), unit_nav=round(value, 6)))
    db.flush()


def _ensure_family(db, family_id: int) -> None:
    """确保家庭存在（模板库已 seed 家庭 1，重复插入会撞主键）。"""
    from app.domains.families.models import Family

    if db.query(Family.id).filter(Family.id == family_id).first() is None:
        db.add(Family(id=family_id, name=f'家庭{family_id}'))
        db.flush()


def _seed_family(db, family_id: int, symbol: str, name: str = '测试基金') -> None:
    from app.domains.positions.models import Position

    _ensure_family(db, family_id)
    db.add(
        Position(
            family_id=family_id,
            symbol=symbol,
            name=name,
            asset_type='fund',
            quantity=1000_0000,
            avg_price=100_0000,
        )
    )
    db.flush()


def _seed_holding_family(db, family_id: int, symbol: str) -> None:
    _seed_nav(db, symbol, FALLING)
    _seed_family(db, family_id, symbol)


def _notifications(db, family_id: int):
    from app.domains.notification.models import Notification

    return db.query(Notification).filter(Notification.family_id == family_id).all()


def _states(db, family_id: int):
    from app.domains.strategy.models import StrategySignalState

    return db.query(StrategySignalState).filter(StrategySignalState.family_id == family_id).all()


def test_first_run_seeds_baseline_without_notification(app, db):
    """首次运行（快照表为空）处于预警区间 ⇒ **0 条**通知，但快照落基线（验收 6）。"""
    _seed_holding_family(db, 1, '000001')
    db.commit()

    job = StrategySignalJob(db)
    result = job.run()

    assert result['status'] == 'success'
    assert result['stats']['signal_created'] == 0, '首次出现没有「上次」，不存在跃迁'
    rows = _states(db, 1)
    assert rows, '快照必须落基线，否则下一轮永远判不出跃迁'
    assert all(r.last_action in ('buy', 'hold', 'reduce', 'sell') for r in rows)
    assert _notifications(db, 1) == []


def test_second_transition_creates_one_notification_then_idempotent(app, db, monkeypatch):
    """已有 hold 基线 → 跨进预警区间 ⇒ 1 条；同一天再跑 ⇒ 0 条且 skipped_same_asof>0。"""
    from app.domains.strategy.models import StrategySignalState

    _seed_holding_family(db, 1, '000001')
    # 先人为种一条 hold 基线（as_of 早于今天），模拟「昨天持有区间」
    db.add(
        StrategySignalState(
            family_id=1,
            symbol='000001',
            strategy_code='trend_following',
            last_action='hold',
            changed_on=D0,
            last_as_of=D0,
        )
    )
    db.commit()

    first = StrategySignalJob(db).run()
    assert first['stats']['signal_created'] == 1
    rows = _notifications(db, 1)
    assert len(rows) == 1
    row = rows[0]
    assert row.level == 'P1'
    assert row.category == 'strategy'
    assert row.source_type == SOURCE_TYPE == 'strategy_signal'
    assert row.source_key == '000001:trend_following'
    assert '000001' in row.dedup_key and 'trend_following' in row.dedup_key

    second = StrategySignalJob(db).run()
    assert second['stats']['signal_created'] == 0, '同一份净值不重复判定，也不重复通知'
    assert second['stats']['skipped_same_asof'] > 0
    assert len(_notifications(db, 1)) == 1


def test_empty_holding_family_is_skipped(app, db):
    """空持仓家庭：计入 `skipped_no_holding`，不产生任何诊断与写入。"""
    _ensure_family(db, 7)
    db.commit()

    result = StrategySignalJob(db).run()
    assert result['stats']['skipped_no_holding'] >= 1
    assert result['stats']['families_scanned'] == 0
    assert _notifications(db, 7) == []
    assert _states(db, 7) == []


def test_one_family_failure_does_not_rollback_others(app, db, monkeypatch):
    """逐家庭事务：第 2 个家庭抛异常，家庭 1、3 的通知与快照必须仍在库。"""
    from app.domains.strategy.models import StrategySignalState

    for family_id, symbol in ((1, '000001'), (2, '000002'), (3, '000003')):
        _seed_holding_family(db, family_id, symbol)
        db.add(
            StrategySignalState(
                family_id=family_id,
                symbol=symbol,
                strategy_code='trend_following',
                last_action='hold',
                changed_on=D0,
                last_as_of=D0,
            )
        )
    db.commit()

    real_refresh = sa.refresh_signal_alerts

    def _boom(db_, family_id, **kwargs):
        if family_id == 2:
            raise RuntimeError('模拟家庭 2 扫描失败')
        return real_refresh(db_, family_id, **kwargs)

    monkeypatch.setattr(
        'app.services.sync.jobs.strategy_signal_job.refresh_signal_alerts',
        _boom,
    )

    result = StrategySignalJob(db).run()

    assert result['status'] == 'failed', '有家庭失败即 FAILED（与 PeriodicReviewJob 同口径）'
    assert result['stats']['failed'] == 1
    assert any('family_id=2' in e for e in result['stats']['errors'])
    assert len(_notifications(db, 1)) == 1, '家庭 1 的通知不得被家庭 2 的失败回滚掉'
    assert len(_notifications(db, 3)) == 1
    assert _notifications(db, 2) == []
    assert _states(db, 1) and _states(db, 3)


def test_max_families_truncation_is_reported(app, db):
    """命中家庭上限时显式记 `truncated`，绝不静默截断。"""
    for family_id, symbol in ((1, '000001'), (2, '000002')):
        _seed_holding_family(db, family_id, symbol)
    db.commit()

    job = StrategySignalJob(db, max_families=1)
    result = job.run()

    assert result['stats']['truncated'] is True
    assert result['stats']['total'] == 1
    assert len(_states(db, 1)) > 0
    assert _states(db, 2) == []


def test_family_pages_are_keyset_paginated(app, db):
    """keyset 分页：页长小于家庭数时能取全、升序、不重复。"""
    from app.domains.families.models import Family

    for family_id in (2, 3, 4, 5):
        _ensure_family(db, family_id)
    db.commit()

    job = StrategySignalJob(db, page_size=2)
    pages = list(job._family_id_pages(2))
    assert all(len(page) <= 2 for page in pages)
    flat = [fid for page in pages for fid in page]
    all_ids = [fid for (fid,) in db.query(Family.id).order_by(Family.id.asc()).all()]
    assert flat == all_ids, '分页必须覆盖全部家庭且不重不漏'
    assert flat == sorted(set(flat))


def test_job_is_registered_in_all_four_places(app, db):
    """四处登记齐全（缺一处就有「看起来在跑其实没跑」）。"""
    template_names = [t[0] for t in _JOB_TEMPLATES]
    assert 'strategy_signal' in template_names, '必须在 _JOB_TEMPLATES 里（APScheduler 入口）'

    spec = next(t for t in _JOB_TEMPLATES if t[0] == 'strategy_signal')
    assert spec[4] is None, 'target_kind 必须是 None：目标池是家庭表，不是 fund/stock 代码池'

    assert 'strategy_signal' in REST_DAY_JOB_NAMES, '休市日必须照跑，否则周五的跃迁要等到周一'

    plan = [name for name, _ in build_execution_plan({})]
    assert 'strategy_signal' in plan, '一次性进程只认 build_execution_plan'
    assert plan.index('strategy_signal') < plan.index('asset_snapshot'), '必须排在资产快照之前'

    from app.services.sync.orchestrator import DataSyncOrchestrator

    orchestrator = DataSyncOrchestrator(db)
    assert 'strategy_signal' in orchestrator.jobs
    assert isinstance(orchestrator.jobs['strategy_signal'], StrategySignalJob)


def test_cron_defaults_to_2245():
    """默认 cron = 45 22 * * *（晚于净值/现价/回填，早于资产快照）。"""
    spec = next(s for s in load_config({}).jobs if s.job_name == 'strategy_signal')
    assert spec.cron == '45 22 * * *'
    assert spec.target_kind is None


def test_run_day_uses_shanghai_today(app, db):
    """业务日一律 `today_shanghai()`，不用 `date.today()`（跨时区会差一天）。"""
    from app.core.time_utils import today_shanghai

    job = StrategySignalJob(db)
    job.run()
    assert job.run_day == today_shanghai()


def test_multi_account_same_symbol_yields_single_notification(app, db):
    """同一标的多账户持仓：只诊断一次、只出一条提醒（不得撞唯一键把整批回滚）。"""
    from app.domains.strategy.models import StrategySignalState

    _seed_nav(db, '000001', FALLING)
    _seed_family(db, 1, '000001')
    from app.domains.positions.models import Position

    db.add(
        Position(family_id=1, symbol='000001', name='测试基金', asset_type='fund', quantity=500_0000, avg_price=100_0000)
    )
    db.add(
        StrategySignalState(
            family_id=1,
            symbol='000001',
            strategy_code='trend_following',
            last_action='hold',
            changed_on=D0,
            last_as_of=D0,
        )
    )
    db.commit()

    result = StrategySignalJob(db).run()
    assert result['stats']['failed'] == 0
    assert result['stats']['signal_created'] == 1
    assert len(_notifications(db, 1)) == 1


@pytest.mark.parametrize('bad_value', ['not-a-number', '', '0'])
def test_max_families_env_is_defensive(monkeypatch, bad_value):
    """脏环境变量不得让整轮调度抛错（退化为默认上限）。"""
    from app.services.sync.jobs import strategy_signal_job as mod

    monkeypatch.setenv(mod.ENV_MAX_FAMILIES, bad_value)
    assert mod._max_families_from_env() >= 1


def test_job_never_raises_when_pipeline_breaks(app, db, monkeypatch):
    """job 从不外抛：枚举家庭阶段炸掉也要返回 FAILED 结果，而不是把异常冒给调度线程。"""

    def _boom(self, page_size):
        raise RuntimeError('枚举炸了')

    monkeypatch.setattr(StrategySignalJob, '_family_id_pages', _boom)
    result = StrategySignalJob(db).run()
    assert result['status'] == 'failed'
    assert any('pipeline' in e for e in result['stats']['errors'])


def test_notification_body_is_compliant(app, db):
    """正文含合规声明且不含祈使表达（PRD 5.2 / 验收 14/15）。"""
    from app.domains.strategy.models import StrategySignalState

    _seed_holding_family(db, 1, '000001')
    db.add(
        StrategySignalState(
            family_id=1,
            symbol='000001',
            strategy_code='trend_following',
            last_action='hold',
            changed_on=D0,
            last_as_of=D0,
        )
    )
    db.commit()
    StrategySignalJob(db).run()

    row = _notifications(db, 1)[0]
    assert '不是买卖建议' in row.body
    for banned in ('建议买入', '建议卖出', '应该买', '应该卖', '赶紧', '赶快'):
        assert banned not in row.title and banned not in row.body


def test_transition_day_is_deduped_by_run_day(app, db):
    """去重键用运行日（不是 as_of）：同一天内两轮扫描只留一条。"""
    from app.core.time_utils import today_shanghai
    from app.domains.strategy.models import StrategySignalState

    _seed_holding_family(db, 1, '000001')
    db.add(
        StrategySignalState(
            family_id=1,
            symbol='000001',
            strategy_code='trend_following',
            last_action='hold',
            changed_on=D0,
            last_as_of=D0,
        )
    )
    db.commit()
    StrategySignalJob(db).run()

    row = _notifications(db, 1)[0]
    assert row.dedup_key.endswith(today_shanghai().isoformat())
    assert len(row.dedup_key) <= 120, 'dedup_key 列宽 120，超了要改 sha1 方案'
    assert row.created_at is not None


def test_run_day_independent_from_as_of(app, db):
    """`as_of`（净值日）与 `run_day`（运行日）不同源是刻意的，不得统一。"""
    job = StrategySignalJob(db)
    _seed_holding_family(db, 1, '000001')
    job.run()

    row = _states(db, 1)[0]
    # 净值序列停在上一年，快照的 last_as_of 必须是**净值日**而不是运行日
    assert row.last_as_of == D0 + timedelta(days=len(FALLING) - 1)
    assert row.last_as_of < job.run_day
    assert row.changed_on == row.last_as_of, '首次落基线时 changed_on 与 as_of 同源'


def test_as_of_parsing_is_robust():
    """`signal.as_of` 是接口给的 ISO 串：解析必须稳健（缺失/脏值退回运行日）。"""
    assert sa._as_date('2026-11-28', date(2026, 12, 1)) == date(2026, 11, 28)
    assert sa._as_date(None, date(2026, 12, 1)) == date(2026, 12, 1)
    assert sa._as_date('2026-13-99', date(2026, 12, 1)) == date(2026, 12, 1)
    assert sa._as_date(datetime(2026, 11, 28, 12, 0), date(2026, 12, 1)) == date(2026, 11, 28)
