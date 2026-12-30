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
from app.services.fund.fund_periodic_report_store import save_periodic_report_metrics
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


# v2 真实公告纯文本关键片段（来自 4 份完整页缓存的逐字摘录）：
# PDF 转文本会拆散表头、交银系占比列头标「（%）」而数值无 `%`。
_REAL_ANNUAL_SPLIT = (
    '3.1.1 期间 2025 年 2024 年 2023 年 数据和指 易方达新收 益混合 A 益混合 C '
    '本 期 已 实 现 收 80,708,598.54 17,303,045.89 '
    '加 权 平 均 基 金 0.3823 0.3477 份 额 本 期利润 '
    '本 期 加 权 平 均 13.29% 12.52% -0.92% -0.92% -11.37% -11.13% '
    '净 值 利 润率 本 期 基 金 份 额 14.82% 14.59% -0.38% -0.55% -11.08% -11.30% '
    '净 值 增 长率 3.1.2 期末 2025 年末 '
    '§9 基金份额持有人信息 9.1 期末基金份额持有人户数及持有人结构 份额单位：份 '
    '合计 120,214 7,336.20 31,187,732.06 3.54% 850,726,725.24 96.46% '
    '9.2 期末基金管理人的从业人员持有本基金的情况 合计 7,789,026.32 0.8832% '
    '9.3 期末基金管理人的从业人员持有本开放式基金份额总量区间情况 '
    '本公司高级管理人员、基金投资和研究部门负责人持有本开放式基金 合计 10~50 '
    '本基金基金经理持有本开放式基金 合计 >100 §10 开放式基金份额变动 ' + '正文填充 ' * 400
)

_REAL_INTERIM_CONTINUOUS = (
    '3.1.1 期间数据和指标 易方达新收益混合 A 易方达新收益混合 C '
    '本期加权平均净值利润率 59.71% 59.45% 本期基金份额净值增长率 79.90% 79.72% '
    '3.1.2 期末数据和指标 '
    '§8 基金份额持有人信息 8.1 期末基金份额持有人户数及持有人结构 '
    '合计 86,398 6,078.30 28,584,526.36 5.44% 496,568,763.50 94.56% '
    '8.2 盈利投资者数量占比 项目 过去一年 盈利投资者数量占比 99.43% '
    '注：盈利投资者数量占比=盈利投资者数量/投资者总数 '
    '8.3 期末基金管理人的从业人员持有本基金的情况 合计 3,606,081.79 0.6867% '
    '8.4 期末基金管理人的从业人员持有本开放式基金份额总量区间情况 '
    '本基金基金经理持有本开放式基金 合计 >100 §9 开放式基金份额变动 ' + '正文填充 ' * 400
)

_REAL_INTERIM_NO_PCT = (
    '3.1.1 期间数据和指标 交银启明混合 A 交银启明混合 C '
    '本期加权平均净 76.24% 88.51% 值利润率 本期基金份额净 103.12% 101.91% 值增长率 '
    '3.1.2 期末数据 '
    '§8 基金份额持有人信息 8.1 期末基金份额持有人户数及持有人结构 '
    '合计 135,238 5,844.54 105,533,678.98 13.35 684,869,920.69 86.65 '
    '8.2 盈利投资者数量占比 项目 过去一年 盈利投资者数量占比（%） 97.97 '
    '8.3 期末基金管理人的从业人员持有本基金的情况 '
    '合计 872,042.07 0.11 '
    '8.4 期末基金管理人的从业人员持有本开放式基金份额总量区间情况 '
    '本基金基金经理持有 交银启明混合 A - 本开放式基金 合计 - §9 开放式基金份额变动 ' + '正文填充 ' * 400
)


_REAL_INTERIM_SPLIT_TOTAL = (
    '3.1.1 期间数据和指标 易方达信息产业混合 A 易方达信息产业混合 C '
    '本期加权平均净值利润率 84.86% 83.12% 本期基金份额净值增长率 102.90% 101.20% '
    '3.1.2 期末数据和指标 '
    '§8 基金份额持有人信息 8.1 期末基金份额持有人户数及持有人结构 '
    '易方达信息产业 1,077,076,483. 414,306 2,860.95 108,233,561.32 9.13% 90.87% 混合 A 08 '
    '合计 1,589,683,481. 838,132 2,308.15 344,848,691.11 17.83% 82.17% 00 '
    '8.2 盈利投资者数量占比 盈利投资者数量占比 96.65% 注：盈利投资者数量占比=盈利投资者数量/投资者总数 '
    '8.3 期末基金管理人的从业人员持有本基金的情况 合计 2,729,191.55 0.1411% '
    '8.4 期末基金管理人的从业人员持有本开放式基金份额总量区间情况 '
    '本基金基金经理持有本开放式基金 合计 10~50 §9 开放式基金份额变动 ' + '正文填充 ' * 400
)


# v3 真实公告版式变体（来自 006567 2026 中报与 009402 2025 年报逐字摘录）：
# ① §8.1 表下注释含「对合计数」，rfind('合计') 会错落注释；
# ② §3.1.1 标签可在百分比序列前拆成「本期加权 平均净值 … 利润率」，
#    或在百分比序列前仅拆单字「净」，或在标签内部拆「净 值利润率」。
_REAL_HOLDER_NOTE_TOTAL = (
    '3.1.1 期间数据和指标 中泰星元灵活配置混合A 中泰星元灵活配置混合C '
    '本期加权平均净值利润率 -7.65% -7.60% 本期基金份额净值增长率 -8.31% -8.50% '
    '3.1.2 期末数据和指标 '
    '§8 基金份额持有人信息 8.1 期末基金份额持有人户数及持有人结构 '
    '合计 842,036 1,818.45 391,576,357.96 25.57% 1,139,622,587.16 74.43% '
    '注：本表列示“占总份额比例”中,对下属分级基金,为占各自级别份额的比例;对合计数, '
    '为占期末基金份额总额的比例。 '
    '8.2 盈利投资者数量占比 盈利投资者数量占比 38.23% '
    '8.3 期末基金管理人的从业人员持有本基金的情况 合计 6,311,099.97 0.41% '
    '8.4 期末基金管理人的从业人员持有本开放式基金份额总量区间情况 '
    '本基金基金经理持有本开放式基金 合计 >100 §9 开放式基金份额变动 ' + '正文填充 ' * 400
)

_REAL_ANNUAL_SPLIT_LABEL = (
    '3.1.1 期 2025 年 2024 年 2023 年 间数据和 交银启明 交银启明 指标 混合 A 混合 C '
    '本期利润 559,371,261.05 94,825,346.46 '
    '本期加权 平均净值 37.32% 59.02% 1.39% -11.54% 利润率 '
    '本期基金 份额净值 42.83% 41.92% 5.68% 4.95% 增长率 '
    '3.1.2 期 末数据和 2025 年末 '
    '§9 基金份额持有人信息 9.1 期末基金份额持有人户数及持有人结构 '
    '合计 119,142 7,307.84 86,251,240.46 9.91 784,419,076.51 90.09 '
    '9.2 期末基金管理人的从业人员持有本基金的情况 合计 534,143.28 0.06 '
    '9.3 期末基金管理人的从业人员持有本开放式基金份额总量区间情况 '
    '本基金基金经理持有本开放式基金 合计 - §10 开放式基金份额变动 ' + '正文填充 ' * 400
)

_REAL_ANNUAL_SPLIT_LABEL_INNER = (
    '3.1.1 期间数据和 2025年 2024年 指标 中泰星元灵活配置混合A 中泰星元灵活配置混合C '
    '本期加权平均净 值利润率 7.65% 6.52% 15.97% 14.49% '
    '本期基金份额净 值增长率 8.13% 7.70% 18.24% 17.77% '
    '3.1.2 期末数据和 2025年末 '
    '§9 基金份额持有人信息 9.1 期末基金份额持有人户数及持有人结构 '
    '合计 778,836 2,266.09 470,863,646.01 26.68% 1,294,051,728.58 73.32% '
    '本表列示"占总份额比例"中,对下属分级基金,为占各自级别份额的比例;对合计数,为占期末基金份额总额的比例。 '
    '9.2 期末基金管理人的从业人员持有本基金的情况 合计 1,234,567.89 0.03% '
    '9.3 期末基金管理人的从业人员持有本开放式基金份额总量区间情况 '
    '本基金基金经理持有本开放式基金 合计 >100 §10 开放式基金份额变动 ' + '正文填充 ' * 400
)


class TestRealNoticeLayouts:
    def test_parse_version_bumped(self):
        assert PARSE_VERSION == 'em-notice-periodic-v5'

    def test_pdf_no_total_row_holder_table(self):
        """易方达亚洲精选 2026 中报：§8.1 无「合计」行，仅单表数据行。"""
        body = (
            '§8 基金份额持有人信息 8.1 期末基金份额持有人户数及持有人结构 份额单位：份 '
            '持有人结构 户均持有的基 机构投资者 个人投资者 持有人户数(户) 金份额 占总份额 '
            '占总份额 持有份额 持有份额 比例 比例 '
            '231,488 9,009.93 321,714,280.00 15.42% 1,763,975,982.86 84.58% '
            '8.2 盈利投资者数量占比 90.55% '
            '8.4 期末基金管理人的从业人员持有本开放式基金份额总量区间情况 '
            '本基金基金经理持有本开放式基金 >100 §9 开放式基金份额变动 ' + '正文填充 ' * 400
        )
        row = parse_periodic_report(body, '易方达亚洲精选股票型证券投资基金2026年中期报告', 'CSRC1568909')
        assert row is not None
        assert row['holder_accounts'] == 231488
        assert row['institution_share_ratio'] == 15.42
        assert row['retail_share_ratio'] == 84.58
        assert row['profitable_investor_ratio'] == 90.55
        assert row['manager_holding_range'] == '>100'

    def test_pdf_84_label_with_de(self):
        """博时新收益 2026 中报：§8.4 标题为「总量区间的情况」，且经理行标签跨列拆字。"""
        body = (
            '8.4 期末基金管理人的从业人员持有本开放式基金份额总量区间的情况 '
            '项目 份额级别 持有基金份额总量的数量区间（万份） '
            '本公司高级管理人员、基 博时新收益混合A - 金投资和研究部门负责人 '
            '博时新收益混合C - 持有本开放式基金 合计 - '
            '博时新收益混合A >100 本基金基金经理持有本开 博时新收益混合C - 放式基金 合计 >100 '
            '注：本公司高级管理人员未持有本基金。 §9 开放式基金份额变动 ' + '正文填充 ' * 400
        )
        row = parse_periodic_report(body, '博时新收益灵活配置混合型证券投资基金2026年中期报告', 'CSRC1563108')
        assert row is not None
        assert row['executive_holding_range'] == '-'
        assert row['manager_holding_range'] == '>100'

    def test_pdf_page_footer_splits_financial_label(self):
        """兴全合宜 LOF 2026 中报：页脚插在 §3.1.1 标签中间，不能把标签劈断导致漏项。"""
        body = (
            '3.1.1 期间数据和指标 兴全合宜混合A 兴全合宜混合C '
            '本期已实现收益 2,721,701,251.69 206,931,481.14 '
            '本期加权平均净 18.75% 18.77% '
            '第 6页 共 60页 兴全合宜灵活配置混合型证券投资基金(LOF)2026年中期报告 '
            '值利润率 本期基金份额净 20.71% 20.36% 值增长率 '
            '3.1.2 期末数据和指标 期末基金资产净值 12,324,054,574.05 804,032,505.68 ' + '正文填充 ' * 400
        )
        row = parse_periodic_report(body, '兴全合宜灵活配置混合型证券投资基金(LOF)2026年中期报告', 'CSRC1570847')
        assert row is not None
        assert row['weighted_avg_nav_profit_rate'] == 18.75
        assert row['nav_growth_rate'] == 20.71

    def test_pdf_label_wrapped_three_lines(self):
        """嘉实新消费 2025 年报：§3.1.1 标签三行折行，末字「率」被甩到百分比序列之后。"""
        body = (
            '3.1.1 期间数据和指标 本期已实现收益 41,840,833.85 4,109.56 '
            '本期加权平\n\n均净值利润\n\n -6.03% -5.85% 12.96% -0.19%\n率 '
            '本期基金份\n\n额净值增长\n\n -5.28% -2.09% 14.83% 1.68%\n率 '
            '3.1.2 期末数据和指标 期末基金资产净值 1,525,558,846.32 51,252,933.17 ' + '正文填充 ' * 400
        )
        row = parse_periodic_report(body, '嘉实新消费股票型证券投资基金2025年年度报告', 'AN202603301820843926')
        assert row is not None
        assert row['weighted_avg_nav_profit_rate'] == -6.03
        assert row['nav_growth_rate'] == -5.28

    def test_pdf_label_wrapped_at_last_line(self):
        """易方达亚洲精选 2025 年报：§3.1.1 标签末尾单字折行（「净值利润 / 率 35.38%」）。"""
        body = (
            '3.1.1 期间数据和指标 2025年 2024年 2023年 '
            '本期已实现收益 472,925,230.94 -629,317,438.51 -142,751,602.08 '
            '本期加权平均净值利润\n率 35.38% 12.56% -8.24% '
            '本期基金份额净值增长\n率 41.87% 12.00% -9.09% '
            '3.1.2 期末数据和指标 期末基金资产净值 3,392,387,554.70 ' + '正文填充 ' * 400
        )
        row = parse_periodic_report(body, '易方达亚洲精选股票型证券投资基金2025年年度报告', 'CSRC1458119')
        assert row is not None
        assert row['weighted_avg_nav_profit_rate'] == 35.38
        assert row['nav_growth_rate'] == 41.87

    def test_annual_split_table_head(self):
        row = parse_periodic_report(_REAL_ANNUAL_SPLIT, '易方达新收益混合2025年年度报告', 'AN202603311820890817')
        assert row is not None
        assert row['institution_shares'] == 31187732.06
        assert row['institution_share_ratio'] == 3.54
        assert row['retail_shares'] == 850726725.24
        assert row['retail_share_ratio'] == 96.46
        assert row['weighted_avg_nav_profit_rate'] == 13.29
        assert row['nav_growth_rate'] == 14.82
        assert row['employee_shares'] == 7789026.32
        assert row['employee_share_ratio'] == 0.8832
        assert row['manager_holding_range'] == '>100'
        # 年报未新增「盈利投资者数量占比」章节，显式留空
        assert row['profitable_investor_ratio'] is None

    def test_interim_continuous_and_profit_investor(self):
        row = parse_periodic_report(_REAL_INTERIM_CONTINUOUS, '易方达新收益混合2026年中期报告', 'AN202608311828748553')
        assert row is not None
        assert row['institution_share_ratio'] == 5.44
        assert row['retail_share_ratio'] == 94.56
        assert row['profitable_investor_ratio'] == 99.43
        assert row['weighted_avg_nav_profit_rate'] == 59.71
        assert row['nav_growth_rate'] == 79.90

    def test_interim_pdf_split_total_share_does_not_break_ratios(self):
        row = parse_periodic_report(
            _REAL_INTERIM_SPLIT_TOTAL, '易方达信息产业混合2026年中期报告', 'AN202608311828748622'
        )
        assert row is not None
        assert row['holder_accounts'] == 838132
        assert row['avg_shares_per_account'] == 2308.15
        assert row['institution_share_ratio'] == 17.83
        assert row['retail_share_ratio'] == 82.17
        assert row['profitable_investor_ratio'] == 96.65
        assert row['weighted_avg_nav_profit_rate'] == 84.86
        assert row['manager_holding_range'] == '10~50'

    def test_interim_header_unit_without_pct_and_dash_range(self, db):
        row = parse_periodic_report(_REAL_INTERIM_NO_PCT, '交银启明混合2026年中期报告', 'AN202608311828774349')
        assert row is not None
        assert row['institution_shares'] == 105533678.98
        assert row['institution_share_ratio'] == 13.35
        assert row['retail_shares'] == 684869920.69
        assert row['retail_share_ratio'] == 86.65
        assert row['profitable_investor_ratio'] == 97.97
        assert row['weighted_avg_nav_profit_rate'] == 76.24
        assert row['nav_growth_rate'] == 103.12
        assert row['employee_shares'] == 872042.07
        assert row['employee_share_ratio'] == 0.11
        # 原文「合计 -」保留原文，事实层转 null + reason
        assert row['manager_holding_range'] == '-'
        save_periodic_report_metrics(db, '009402', [row])
        holder = build_holder_structure(db, '009402')
        assert holder['manager_holding'] is None
        assert '披露为' in holder['manager_holding_reason']
        assert '披露为' in holder['reason']


class TestStoreAndJob:
    def test_holder_note_does_not_steal_total_row(self):
        row = parse_periodic_report(
            _REAL_HOLDER_NOTE_TOTAL, '中泰星元灵活配置混合2026年中期报告', 'AN202608261828435282'
        )
        assert row is not None
        assert row['holder_accounts'] == 842036
        assert row['avg_shares_per_account'] == 1818.45
        assert row['institution_shares'] == 391576357.96
        assert row['institution_share_ratio'] == 25.57
        assert row['retail_shares'] == 1139622587.16
        assert row['retail_share_ratio'] == 74.43
        assert row['profitable_investor_ratio'] == 38.23
        assert row['weighted_avg_nav_profit_rate'] == -7.65
        assert row['nav_growth_rate'] == -8.31

    def test_annual_split_label_before_pcts(self):
        row = parse_periodic_report(_REAL_ANNUAL_SPLIT_LABEL, '交银启明混合2025年年度报告', 'AN202603281820830041')
        assert row is not None
        assert row['institution_share_ratio'] == 9.91
        assert row['retail_share_ratio'] == 90.09
        assert row['weighted_avg_nav_profit_rate'] == 37.32
        assert row['nav_growth_rate'] == 42.83
        assert row['profitable_investor_ratio'] is None

    def test_annual_split_label_inner_and_note_total(self):
        row = parse_periodic_report(
            _REAL_ANNUAL_SPLIT_LABEL_INNER, '中泰星元灵活配置混合2025年年度报告', 'AN202603301820841532'
        )
        assert row is not None
        assert row['institution_share_ratio'] == 26.68
        assert row['retail_share_ratio'] == 73.32
        assert row['weighted_avg_nav_profit_rate'] == 7.65
        assert row['nav_growth_rate'] == 8.13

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
        # #4211：指纹含正文指标内容摘要，报告日不变但核心字段补齐也要失效
        mark = newer[f'periodic:{FUND}']
        assert mark and mark.startswith('2026-06-30|n=1|') and len(mark.split('|')[-1]) == 16
        fp2 = deep.build_fingerprint(deep.AnalysisInputs(MGR, FUND, date(2024, 1, 1), date(2026, 12, 27), newer))
        assert fp1 != fp2
