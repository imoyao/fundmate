# -*- coding: utf-8 -*-
"""测试 FundDetailEnrichJob 的费率规则复用、容错和分批提交"""

from datetime import date
from unittest.mock import MagicMock

import pytest

from app.domains.funds.models import FeeRatio, Fund, PurchaseRule, RedeemRule
from app.services.common.job_base import JobStatus
from app.services.sync.jobs.fund_detail_enrich_job import FundDetailEnrichJob


class TestFundDetailEnrichJob:
    @pytest.fixture
    def job(self, db):
        akshare_mock = MagicMock()
        xalpha_mock = MagicMock()
        return FundDetailEnrichJob(akshare_mock, xalpha_mock, db)

    @pytest.fixture
    def funds(self, db):
        """准备两只待补充的基金"""
        fund_a = Fund(fund_code='000001', name='华夏成长')
        fund_b = Fund(fund_code='002001', name='华夏回报')
        db.add_all([fund_a, fund_b])
        db.commit()
        return [fund_a, fund_b]

    def test_enrich_basic_info(self, job, funds):
        """验证基本信息正确写入"""
        job.akshare_adapter.fetch_fund_detail.side_effect = [
            {
                'fund_type_raw': '混合型',
                'company_name': '华夏基金管理有限公司',
                'create_time': date(2001, 12, 18),
                'benchmark': '沪深300指数收益率×80%',
                'risk_level': 4,
                'fund_full_name': '华夏成长证券投资基金',
            },
            {},
        ]
        job.xalpha_adapter.fetch_fund_fee.side_effect = [
            {
                'purchase_rate': 0.15,
                'redemption_schedule': [
                    {'start_day': 0, 'end_day': 7, 'rate': 1.5},
                    {'start_day': 7, 'end_day': None, 'rate': 0.5},
                ],
            },
            {'purchase_rate': 0.12, 'redemption_schedule': []},
        ]

        job.batch_size = 2
        job.run(targets=['000001', '002001'])

        fund1 = job.db.query(Fund).filter_by(fund_code='000001').first()
        assert fund1.fund_type_id is not None
        assert fund1.company_id is not None
        assert fund1.risk_level == 4
        assert fund1.benchmark == '沪深300指数收益率×80%'
        assert fund1.full_name == '华夏成长证券投资基金'
        assert fund1.pinyin_abbr == 'HXCZ'

        fund2 = job.db.query(Fund).filter_by(fund_code='002001').first()
        assert fund2.fund_type_id is None

        purchase_rules = job.db.query(PurchaseRule).all()
        assert len(purchase_rules) == 1
        redeem_rules = job.db.query(RedeemRule).all()
        assert len(redeem_rules) == 2
        fee_ratios = job.db.query(FeeRatio).all()
        assert len(fee_ratios) == 4

    def test_rule_reuse(self, job, db):
        """相同的费率阶梯应复用已有规则"""
        db.add(RedeemRule(start_day=0, end_day=7))
        db.commit()

        fund = Fund(fund_code='000001', name='华夏成长')
        db.add(fund)
        db.commit()

        job.akshare_adapter.fetch_fund_detail.return_value = {}
        job.xalpha_adapter.fetch_fund_fee.return_value = {
            'purchase_rate': 0.15,
            'redemption_schedule': [{'start_day': 0, 'end_day': 7, 'rate': 1.5}],
        }

        job.run(targets=['000001'])

        redeem_rules = db.query(RedeemRule).all()
        assert len(redeem_rules) == 1

    def test_adapter_failure_does_not_crash(self, job, funds):
        """适配器抛出异常时，Job 不应崩溃"""
        job.akshare_adapter.fetch_fund_detail.side_effect = Exception('网络故障')
        job.xalpha_adapter.fetch_fund_fee.side_effect = Exception('费率获取失败')

        job.run(targets=['000001', '002001'])

        assert len(job.stats.get('errors', [])) == 2

    def test_batch_commit(self, job, funds):
        """设置 batch_size=1，验证分批次提交"""
        job.akshare_adapter.fetch_fund_detail.return_value = {
            'fund_type_raw': '股票型',
            'company_name': '华夏基金',
        }
        job.xalpha_adapter.fetch_fund_fee.return_value = {}

        job.batch_size = 1
        job.run(targets=['000001', '002001'])

        fund1 = job.db.query(Fund).filter_by(fund_code='000001').first()
        fund2 = job.db.query(Fund).filter_by(fund_code='002001').first()
        assert fund1.company_id is not None
        assert fund2.company_id is not None

    def test_skip_already_processed_today(self, job, db):
        """last_nav_check 为今天时，应跳过"""
        fund = Fund(fund_code='000001', name='华夏成长', last_nav_check=date.today())
        db.add(fund)
        db.commit()

        job.akshare_adapter.fetch_fund_detail.return_value = {}
        job.xalpha_adapter.fetch_fund_fee.return_value = {}

        job.run(targets=['000001'])

        assert job.akshare_adapter.fetch_fund_detail.call_count == 0
        assert job.stats['skipped'] == 1

    # ── 费率写入的三条硬规则（2026-10-18 缺陷修复的回归网） ──

    def test_fee_rate_is_upserted_not_duplicated(self, job, db):
        """上游费率变了必须能改回来（旧实现只插不更新，错的费率永不自愈）"""
        db.add(Fund(fund_code='000001', name='华夏成长'))
        db.commit()

        job._update_fund_fees('000001', {'redemption_schedule': [{'start_day': 0, 'end_day': 7, 'rate': 1.5}]})
        job._update_fund_fees('000001', {'redemption_schedule': [{'start_day': 0, 'end_day': 7, 'rate': 0.75}]})
        db.commit()

        rows = db.query(FeeRatio).filter_by(fund_code='000001', fee_type='redeem').all()
        assert len(rows) == 1, '同一档位重复同步不应新增行'
        assert float(rows[0].rate) == 0.0075, '费率应被更新为上游的新值'

    def test_stale_fee_tier_is_removed(self, job, db):
        """上游不再给出的档位要删除（阶梯是上游镜像，不是只增不减的日志）"""
        db.add(Fund(fund_code='000001', name='华夏成长'))
        db.commit()

        job._update_fund_fees(
            '000001',
            {
                'redemption_schedule': [
                    {'start_day': 0, 'end_day': 7, 'rate': 1.5},
                    {'start_day': 7, 'end_day': None, 'rate': 0.5},
                ]
            },
        )
        db.commit()
        assert len(db.query(FeeRatio).filter_by(fund_code='000001', fee_type='redeem').all()) == 2

        job._update_fund_fees('000001', {'redemption_schedule': [{'start_day': 0, 'end_day': 7, 'rate': 1.5}]})
        db.commit()

        rows = db.query(FeeRatio).filter_by(fund_code='000001', fee_type='redeem').all()
        assert len(rows) == 1, '上游已不存在的档位应被删除'
        assert float(rows[0].rate) == 0.015

    def test_invalid_schedule_is_refused(self, job, db):
        """结构非法的阶梯必须拒写，且**不动既有数据**（宁可缺费率，也不要错的费率）

        这里喂的正是 000513 曾经落库的形态：同区间两行 + end_day 小于 start_day。
        """
        db.add(Fund(fund_code='000001', name='华夏成长'))
        db.commit()
        job._update_fund_fees('000001', {'redemption_schedule': [{'start_day': 0, 'end_day': 7, 'rate': 1.5}]})
        db.commit()

        job._update_fund_fees(
            '000001',
            {
                'redemption_schedule': [
                    {'start_day': 0, 'end_day': 7, 'rate': 1.5},
                    {'start_day': 0, 'end_day': 7, 'rate': 0.75},
                    {'start_day': 7, 'end_day': 1, 'rate': 0.3},
                ]
            },
        )
        db.commit()

        rows = db.query(FeeRatio).filter_by(fund_code='000001', fee_type='redeem').all()
        assert len(rows) == 1, '拒写时不得新增任何行'
        assert float(rows[0].rate) == 0.015, '拒写时既有数据必须原样保留'

    def test_operating_fees_are_written_and_updated(self, job, db):
        """管理费/托管费/销售服务费随详情任务写入 fee_ratios，并可自愈更新"""
        db.add(Fund(fund_code='000001', name='华夏成长'))
        db.commit()

        job._update_fund_fees(
            '000001',
            {
                'purchase_rate': 1.5,
                'redemption_schedule': [{'start_day': 0, 'end_day': 7, 'rate': 1.5}],
                'management_fee': 0.5,
                'custody_fee': 0.1,
                'sales_service_fee': 0.0,
            },
        )
        job.db.commit()
        rows = {
            row.fee_type: float(row.rate)
            for row in db.query(FeeRatio).filter(FeeRatio.fund_code == '000001').all()
            if row.fee_type in ('management', 'custody', 'sales_service')
        }
        assert rows == {'management': 0.005, 'custody': 0.001, 'sales_service': 0.0}

        job._update_fund_fees('000001', {'management_fee': 0.3})
        job.db.commit()
        management = db.query(FeeRatio).filter(FeeRatio.fund_code == '000001', FeeRatio.fee_type == 'management').all()
        assert len(management) == 1
        assert float(management[0].rate) == 0.003

    def test_operating_fee_missing_is_not_written_as_zero(self, job, db):
        db.add(Fund(fund_code='000001', name='华夏成长'))
        db.commit()

        job._update_fund_fees('000001', {'management_fee': 0.5, 'custody_fee': ''})
        job.db.commit()

        rows = db.query(FeeRatio).filter(FeeRatio.fund_code == '000001').all()
        assert [row.fee_type for row in rows] == ['management']

    # ── 「静默空跑」防线（2026-10-18 实测踩到） ──

    def test_all_targets_missing_is_reported_and_failed(self, job, db):
        """目标代码一个都没匹配上 → 必须记账 + 判 FAILED

        实测事故：用 `--target-file` 跑修复性重同步时 `DATABASE_URL` 没生效、连到了另一个库，
        334 只全部走 `if not fund: continue` 静默跳过，整轮报
        `enriched 0 / skipped 0 / errors 0` 的**假成功**——看起来跑完了，实际什么都没做。
        """
        job.akshare_adapter.fetch_fund_detail.return_value = {}
        job.xalpha_adapter.fetch_fund_fee.return_value = {}

        job.run(targets=['999998', '999999'])

        assert job.stats['not_found'] == ['999998', '999999']
        assert job.stats['enriched'] == 0
        assert job.stats.get('errors'), '全部未匹配时必须留下错误，不能宣称成功'
        assert job.status == JobStatus.FAILED

    def test_partial_missing_is_warned_but_succeeds(self, job, funds):
        """部分未匹配 → 记账 + 告警，但不算失败（真实同步仍完成了）"""
        job.akshare_adapter.fetch_fund_detail.return_value = {}
        job.xalpha_adapter.fetch_fund_fee.return_value = {}

        job.run(targets=['000001', '999999'])

        assert job.stats['not_found'] == ['999999']
        assert job.stats['enriched'] == 1
        assert job.status == JobStatus.SUCCESS
