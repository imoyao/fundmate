# -*- coding: utf-8 -*-
"""测试每日调度：AssetSnapshotJob（#1182）与 PositionPriceSyncJob（#1104）的注册与落账。"""

import datetime as dt
from zoneinfo import ZoneInfo

from app.domains.ledgers.models import Ledger
from app.domains.summary.models import AssetSnapshot
from app.services.daily_scheduler import (
    _JOB_TEMPLATES,
    _NOT_SCHEDULED,
    REST_DAY_JOB_NAMES,
    runs_on_rest_day,
    today_fire_time,
)
from app.services.sync.jobs.periodic_review_job import _due_period_key
from app.services.sync.orchestrator import DataSyncOrchestrator

# #3716：基金经理画像三项季度排期
_MANAGER_QUARTERLY_JOBS = ('fund_manager', 'fund_scale', 'manager_tenure')


class TestDailyScheduler:
    def test_asset_snapshot_job_registered(self, db):
        """Orchestrator 必须注册 asset_snapshot job（run_all_jobs 才会在末尾触发）。"""
        orch = DataSyncOrchestrator(db)
        assert 'asset_snapshot' in orch.jobs
        assert orch.jobs['asset_snapshot'].get_name() == 'asset_snapshot'

    def test_position_price_job_registered(self, db):
        """#1104：持仓现价回写必须注册，且能经编排器统一入口被调度器/CLI 触发。"""
        orch = DataSyncOrchestrator(db)
        assert 'position_price' in orch.jobs
        assert orch.jobs['position_price'].get_name() == 'position_price'

    def test_periodic_review_job_registered(self, db):
        """#875：定期复盘报告生成必须注册（挂进每日调度，fund_nav 之后触发）。"""
        orch = DataSyncOrchestrator(db)
        assert 'periodic_review' in orch.jobs
        assert orch.jobs['periodic_review'].get_name() == 'periodic_review'

    def test_run_position_price_success_on_empty_db(self, db):
        """空库无持仓 → 幂等 no-op，返回 success（不报错、不抛异常）。"""
        orch = DataSyncOrchestrator(db)
        result = orch.run_job('position_price')
        assert result['status'] == 'success'
        assert result['stats']['total'] == 0

    def test_run_asset_snapshot_success_on_empty_db(self, db):
        """空库无 family → 幂等 no-op，仍返回 success（不报错、不抛异常）。"""
        orch = DataSyncOrchestrator(db)
        result = orch.run_job('asset_snapshot')
        assert result['status'] == 'success'
        # 幂等 no-op：空库未写入任何快照行
        assert db.query(AssetSnapshot).count() == 0

    def test_run_periodic_review_success_on_empty_db(self, db):
        """空库无 family → 幂等 no-op，仍返回 success。"""
        orch = DataSyncOrchestrator(db)
        result = orch.run_job('periodic_review')
        assert result['status'] == 'success'
        assert result['stats']['total'] == 0

    def test_run_asset_snapshot_writes_family_snapshot(self, db):
        """有 ledger(family_id=1) 时，应为该家庭落当日快照（家庭级 + 账户级）。"""
        ledger = Ledger(name='测试账户', ledger_type='bank', family_id=1)
        db.add(ledger)
        db.commit()

        orch = DataSyncOrchestrator(db)
        result = orch.run_job('asset_snapshot')
        assert result['status'] == 'success'
        assert result.get('stats', {}).get('success') == 1

        snap = db.query(AssetSnapshot).filter(AssetSnapshot.family_id == 1).first()
        assert snap is not None
        # #863 P1-5：本测试家庭仅有银行台账、无货基持仓，write_asset_snapshot 对无货基
        # 家庭写 None（展示层再按 0.0 处理，见 summary_service._snapshot_payload）。
        assert snap.money_fund_income_cents is None


class TestManagerQuarterlySchedule:
    """#3716：基金经理画像三项必须真正排进季度调度，且撞休市日不漏跑。"""

    def test_three_jobs_in_schedule_not_in_excluded(self):
        names = {t[0] for t in _JOB_TEMPLATES}
        for job in _MANAGER_QUARTERLY_JOBS:
            assert job in names, f'{job} 必须进 _JOB_TEMPLATES'
            assert job not in _NOT_SCHEDULED, f'{job} 已排期，不能同时登记为「不调度」'

    def test_quarterly_jobs_run_on_rest_days(self):
        # 季度触发日落在周末/节假日时，skip_non_trading_day 会整日跳过；
        # 三项必须休市照跑，否则一年 4 次里可能漏 1~2 次、数据 stale 一整季。
        for job in _MANAGER_QUARTERLY_JOBS:
            assert job in REST_DAY_JOB_NAMES, f'{job} 必须休市照跑'
            assert runs_on_rest_day(job) is True

    def test_quarterly_cron_fires_on_weekend(self):
        # 2027-01-02 是周六；季度 cron 仍应判定「今天触发」（配合休市照跑才不漏）。
        tz = ZoneInfo('Asia/Shanghai')
        saturday = dt.datetime(2027, 1, 2, 3, 0, tzinfo=tz)
        templates = {t[0]: t for t in _JOB_TEMPLATES}
        for job in _MANAGER_QUARTERLY_JOBS:
            default_cron = templates[job][3]
            assert today_fire_time(default_cron, tz, saturday) is not None, f'{job} 周六季度触发不能漏'

    def test_manager_tenure_uses_fund_pool(self):
        # 任期逐只 F10，必须限持仓∪自选池； fund_manager/fund_scale 不依赖目标池。
        templates = {t[0]: t for t in _JOB_TEMPLATES}
        assert templates['manager_tenure'][4] == 'fund'
        assert templates['fund_manager'][4] is None
        assert templates['fund_scale'][4] is None


class TestIndexCatalogSchedule:
    """#3817：指数名录必须真正排进调度，且月度触发日撞休市不漏跑。"""

    def test_scheduled_not_excluded(self):
        names = {t[0] for t in _JOB_TEMPLATES}
        assert 'index_catalog' in names, 'index_catalog 必须进 _JOB_TEMPLATES'
        assert 'index_catalog' not in _NOT_SCHEDULED, '已排期，不能再登记为「不调度」'

    def test_runs_on_rest_day(self):
        # 月度触发日撞周末/节假日若整日跳过，要等 2 个月才有下一次窗口。
        assert 'index_catalog' in REST_DAY_JOB_NAMES
        assert runs_on_rest_day('index_catalog') is True

    def test_cron_is_monthly_on_first_day(self):
        tz = ZoneInfo('Asia/Shanghai')
        templates = {t[0]: t for t in _JOB_TEMPLATES}
        default_cron = templates['index_catalog'][3]
        # 2026-12-20 起算：下一次应落在 2027-01-01 03:30（月度，不是每日）
        fire = today_fire_time(default_cron, tz, dt.datetime(2027, 1, 1, 4, 0, tzinfo=tz))
        assert fire is not None and (fire.hour, fire.minute) == (3, 30)
        assert today_fire_time(default_cron, tz, dt.datetime(2026, 12, 20, 4, 0, tzinfo=tz)) is None


class TestDuePeriodKey:
    """#875：就绪判定——「今天所属周期」是否已到最后一个交易日。"""

    def test_before_last_trading_day_not_due(self):
        # 2026-11-26（周四）还不是本周最后交易日（周五 11-27），周报不 due
        assert _due_period_key(dt.date(2026, 11, 26), 'week') is None

    def test_on_last_trading_day_due(self):
        # 2026-11-27（周五）是本周最后交易日 → 周报 due（「周五汇总」落地）
        assert _due_period_key(dt.date(2026, 11, 27), 'week') == '2026-W48'

    def test_weekend_still_due_until_next_week(self):
        # 周末仍在「本周最后交易日之后」，仍 due（幂等由服务层兜）
        assert _due_period_key(dt.date(2026, 11, 28), 'week') == '2026-W48'
        assert _due_period_key(dt.date(2026, 11, 29), 'week') == '2026-W48'

    def test_next_week_resets(self):
        # 11-30（周一）进入新一周 W49，其最后交易日未到 → 不 due
        assert _due_period_key(dt.date(2026, 11, 30), 'week') is None

    def test_month_due_on_last_day(self):
        # 2026-11-30 是 11 月最后交易日（周一，交易日）→ 月报 due
        assert _due_period_key(dt.date(2026, 11, 30), 'month') == '2026-11'

    def test_year_not_due_mid_year(self):
        assert _due_period_key(dt.date(2026, 6, 15), 'year') is None
