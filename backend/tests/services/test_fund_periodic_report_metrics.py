# -*- coding: utf-8 -*-
"""P6-1 #4194：定期报告正文扩展指标的解析、入库、事实层接线与指纹单测。

钉死五条纪律：
1. **科目文案 + 章节窗口匹配**，目录与正文重复时取正文，不按列序号猜；
2. **正文分页不完整即放弃整份报告**，不把半截正文解析入库；
3. **幂等 upsert**：按 `(fund_code, report_date)` 覆盖，不堆重复行；
4. **区间语义保留**：经理自持按万份上下限结构化，不折算点估计、不冒充占比；
5. **缺值显式 null + reason**，资金加权与份额净值增长率分列，不估算不填 0。
"""

from __future__ import annotations

from datetime import date

from app.domains.funds.models import (
    Fund,
    FundHolderStructure,
    FundPeriodicReportMetrics,
    FundProfitStatement,
    FundScaleHistory,
)
from app.services.adapters.em_f10_periodic_report import (
    PARSE_VERSION,
    PeriodicReportAdapter,
    parse_periodic_report,
    parse_range_bounds,
    parse_report_list,
)
from app.services.fund_periodic_report_store import save_periodic_report_metrics
from app.services.manager import manager_deep_analysis as deep
from app.services.manager import manager_fact_dimensions as dims
from app.services.manager.manager_holder_financial import build_holder_structure, build_profit_fees
from app.services.sync.jobs.fund_periodic_report_job import FundPeriodicReportJob

FUND = '001513'
MGR = 'mgr_periodic_001'

TITLE = '易方达信息产业混合型证券投资基金2026年中期报告'
ANN_CODE = 'AN202608311828748622'

# 目录段在前（仅标题），正文段在后（含数值）：用于验证 _section 取最后一次出现；
# 正文为公告接口返回的纯文本版式（无 HTML 标签，A/C 分级同行）。
REPORT_BODY = (
    '目录 §8 基金份额持有人信息 8.1 期末基金份额持有人户数及持有人结构 '
    '8.2 盈利投资者数量占比 8.3 期末基金管理人的从业人员持有本基金的情况 '
    '§7 投资组合报告 买入股票的成本总额及卖出股票的收入总额 §9 开放式基金份额变动 '
    * 8
    + '§8 基金份额持有人信息 8.1 期末基金份额持有人户数及持有人结构 单位：份 '
    '合计 838,132 2,308.15 1,934,532,172.11 17.83% 82.17% '
    '8.2 盈利投资者数量占比 96.65% 本期加权平均净值利润率 84.86% '
    '本期基金份额净值增长率 102.90% '
    '8.3 期末基金管理人的从业人员持有本基金的情况 '
    '合计 2,729,191.55 0.1411% '
    '8.4 期末基金管理人的从业人员持有本开放式基金份额总量区间情况 '
    '本公司高级管理人员、基金投资和研究部门负责人持有本开放式基金 合计 50~100 '
    '本基金基金经理持有本开放式基金 基金经理 郑希 合计 10~50 '
    '§7.3 买入股票的成本总额及卖出股票的收入总额 单位：人民币元 '
    '买入股票成本（成交）总额 28,831,029,524.36 '
    '卖出股票收入（成交）总额 26,373,730,124.70 '
    '§9 开放式基金份额变动 单位：份 项目 A C '
    '本报告期期初基金份额总额 870,550,912.30 581,980,565.52 '
    '本报告期基金总申购份额 1,049,018,206.60 816,213,412.34 '
    '减：本报告期基金总赎回份额 734,259,074.50 648,971,850.15 '
    '本报告期期末基金份额总额 1,185,619,044.40 748,913,127.71 ' + '补充正文 ' * 200
)

JJGG_RESPONSE = {
    'Data': [
        {'ID': 'AN202608311828748622', 'TITLE': '易方达信息产业混合2026年中期报告', 'PUBLISHDATEDesc': '2026-08-31'},
        {'ID': 'AN202603311820890862', 'TITLE': '易方达信息产业混合2025年年度报告', 'PUBLISHDATEDesc': '2026-03-31'},
        {'ID': 'AN202610251234567890', 'TITLE': '易方达信息产业混合2026年第3季度报告', 'PUBLISHDATEDesc': '2026-10-25'},
    ]
}


class TestParsing:
    def test_parse_report_list_filters_quarterly(self):
        rows = parse_report_list(JJGG_RESPONSE)
        assert [r['report_date'] for r in rows] == ['2026-06-30', '2025-12-31']
        assert rows[0]['art_code'] == ANN_CODE
        assert parse_report_list('not json') == []

    def test_parse_range_bounds_semantics(self):
        assert parse_range_bounds('10~50') == (10.0, 50.0)
        assert parse_range_bounds('>100') == (100.0, None)
        assert parse_range_bounds('50以上') == (50.0, None)
        assert parse_range_bounds('0~10') == (0.0, 10.0)
        assert parse_range_bounds(None) == (None, None)

    def test_parse_full_report_fields(self):
        row = parse_periodic_report(REPORT_BODY, TITLE, ANN_CODE)
        assert row is not None
        assert row['report_date'] == '2026-06-30'
        assert row['parse_version'] == PARSE_VERSION
        assert row['holder_accounts'] == 838132
        assert row['avg_shares_per_account'] == 2308.15
        assert row['institution_share_ratio'] == 17.83
        assert row['retail_share_ratio'] == 82.17
        assert row['profitable_investor_ratio'] == 96.65
        assert row['weighted_avg_nav_profit_rate'] == 84.86
        assert row['nav_growth_rate'] == 102.90
        assert row['employee_shares'] == 2729191.55
        assert row['employee_share_ratio'] == 0.1411
        assert row['executive_holding_range'] == '50~100'
        assert row['manager_holding_range'] == '10~50'
        assert row['manager_holding_lower_wan'] == 10.0
        assert row['manager_holding_upper_wan'] == 50.0
        assert row['stock_buy_cost'] == 28831029524.36
        assert row['stock_sell_income'] == 26373730124.70
        # 份额合计恒等式：期初 + 申购 − 赎回 = 期末
        assert round(row['begin_shares'] + row['subscribe_shares'] - row['redeem_shares'], 2) == row['end_shares']

    def test_parse_missing_fields_stay_null(self):
        row = parse_periodic_report('目录 §8 持有人结构 ' * 300, TITLE)
        assert row is not None
        assert row['report_date'] == '2026-06-30'
        for key in (
            'holder_accounts',
            'manager_holding_range',
            'profitable_investor_ratio',
            'weighted_avg_nav_profit_rate',
        ):
            assert row[key] is None

    def test_incomplete_or_unknown_title_returns_none(self):
        assert parse_periodic_report('短正文', TITLE) is None
        assert parse_periodic_report(REPORT_BODY, '易方达信息产业混合2026年第3季度报告') is None

    def test_adapter_identity(self):
        assert PeriodicReportAdapter().get_name() == 'eastmoney_notice'
        assert PeriodicReportAdapter().get_version() == PARSE_VERSION


class TestStoreAndJob:
    def test_upsert_idempotent(self, db):
        row = parse_periodic_report(REPORT_BODY, TITLE, ANN_CODE)
        assert save_periodic_report_metrics(db, FUND, [row]) == (1, 0)
        assert save_periodic_report_metrics(db, FUND, [row, row]) == (0, 1)
        assert db.query(FundPeriodicReportMetrics).count() == 1
        assert db.query(FundPeriodicReportMetrics).one().manager_holding_range == '10~50'

    def test_overwrite_clears_stale_optional_field(self, db):
        row = parse_periodic_report(REPORT_BODY, TITLE, ANN_CODE)
        save_periodic_report_metrics(db, FUND, [row])
        save_periodic_report_metrics(db, FUND, [{**row, 'manager_holding_range': None}])
        assert db.query(FundPeriodicReportMetrics).one().manager_holding_range is None

    def test_job_pool_and_error_isolation(self, db):
        class FakeAdapter:
            def fetch_report_list(self, code):
                if code == '999999':
                    raise RuntimeError('upstream down')
                return [{'art_code': ANN_CODE, 'title': TITLE}]

            def fetch_periodic_report(self, code, notice):
                return parse_periodic_report(REPORT_BODY, TITLE, ANN_CODE)

        job = FundPeriodicReportJob(FakeAdapter(), db)
        assert job.resolve_pool(['__full__', FUND, FUND, 'bad']) == [FUND]
        result = job.run(full_sync=False, targets=['__full__', FUND, '999999'])
        assert result['status'] == 'success'
        assert job.stats['periodic_report'] == {'inserted': 1, 'updated': 0}
        assert any(e['target'] == '999999' for e in job.stats['errors'])
        assert job.run(full_sync=False, targets=[])['status'] == 'success'
        assert db.query(FundPeriodicReportMetrics).count() == 1


class TestFactLayerIntegration:
    def test_holder_and_profit_fields_and_caliber_separation(self, db):
        db.add(Fund(fund_code=FUND, name='测试产业混合'))
        db.add(
            FundScaleHistory(
                fund_code=FUND,
                report_date=date(2025, 12, 31),
                net_assets=100.0,
            )
        )
        db.add(
            FundScaleHistory(
                fund_code=FUND,
                report_date=date(2026, 6, 30),
                net_assets=200.0,
            )
        )
        db.add(
            FundProfitStatement(
                fund_code=FUND,
                report_date=date(2026, 6, 30),
                net_profit=5000000000.0,
                management_fee=10000000.0,
            )
        )
        db.add(
            FundHolderStructure(
                fund_code=FUND,
                report_date=date(2026, 6, 30),
                institution_ratio=17.83,
                retail_ratio=82.17,
                employee_holding_ratio=0.1411,
            )
        )
        save_periodic_report_metrics(db, FUND, [parse_periodic_report(REPORT_BODY, TITLE, ANN_CODE)])
        db.commit()

        holder = build_holder_structure(db, FUND)
        assert holder['coverage'] == 'available'
        assert holder['holder_accounts'] == 838132
        assert holder['avg_shares_per_account'] == 2308.15
        assert holder['profitable_investor_ratio'] == 96.65
        assert holder['manager_holding']['range_text'] == '10~50'
        assert holder['manager_holding']['lower_wan'] == 10.0
        assert holder['manager_holding']['upper_wan'] == 50.0
        # 区间不等于占比：manager_holding_ratio 恒 null，理由明确
        assert holder['manager_holding_ratio'] is None
        assert '未披露' in holder['reason']
        assert holder['executive_holding']['range_text'] == '50~100'

        profit = build_profit_fees(db, FUND)
        assert profit['weighted_avg_nav_profit_rate'] == 84.86
        assert profit['nav_growth_rate'] == 102.90
        assert '资金加权' in profit['return_caliber_note'] and '时间加权' in profit['return_caliber_note']
        # 200 − 100 − 50 = 50 亿元净申赎倒轧
        assert profit['scale_decomposition']['net_subscription_implied_yi'] == 50.0
        assert profit['scale_decomposition']['net_share_change'] == 482000694.29
        assert profit['trading_discipline']['stock_buy_cost'] == 28831029524.36
        assert profit['trading_discipline']['annualized_side_turnover_pct'] is not None
        assert profit['trading_discipline']['weighted_pb'] is None
        assert '个股级历史估值' in profit['trading_discipline']['unavailable_reason']

    def test_periodic_metrics_enter_fingerprint(self, db):
        db.add(Fund(fund_code=FUND, name='测试产业混合'))
        db.commit()
        marks = dims.collect_fact_marks(db, MGR, FUND)
        assert marks[f'periodic:{FUND}'] is None
        base = deep.AnalysisInputs(MGR, FUND, date(2024, 1, 1), date(2026, 12, 27), marks)
        fp1 = deep.build_fingerprint(base)

        save_periodic_report_metrics(db, FUND, [parse_periodic_report(REPORT_BODY, TITLE, ANN_CODE)])
        db.commit()
        newer = dims.collect_fact_marks(db, MGR, FUND)
        assert newer[f'periodic:{FUND}'] == '2026-06-30'
        fp2 = deep.build_fingerprint(deep.AnalysisInputs(MGR, FUND, date(2024, 1, 1), date(2026, 12, 27), newer))
        assert fp1 != fp2
