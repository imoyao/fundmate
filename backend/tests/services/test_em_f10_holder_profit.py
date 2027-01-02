# -*- coding: utf-8 -*-
"""P5-2 #4181：持有人结构与利润表的解析、幂等入库、事实层接线与渲染单测。

钉死四条纪律：
1. **按表头/科目文案匹配**，不按列序号猜；表头改版宁可返回空，不错位；
2. **幂等 upsert**：按 `(fund_code, report_date)` 覆盖，不堆重复行；
3. **费率快照与实际计提分列**：`fees` 是年化 %，`actual_fees` 是本期金额（元）；
4. **缺值显式 null + reason**：经理自持无源、交易费用缺分母，绝不填 0 或估算。
"""

from __future__ import annotations

from datetime import date

from app.domains.funds.models import (
    FeeRatio,
    Fund,
    FundHolderStructure,
    FundProfitStatement,
    FundScaleHistory,
)
from app.services.adapters.em_f10_holder_profit import (
    HolderProfitAdapter,
    parse_holder_structure,
    parse_profit_statement,
)
from app.services.fund.fund_holder_profit_store import save_holder_structure, save_profit_statement
from app.services.manager import manager_fact_dimensions as dims
from app.services.manager.manager_holder_financial import build_holder_structure, build_profit_fees
from app.services.manager.manager_report_html import render_manager_report_html

FUND = '110011'

CYRJ_RESPONSE = (
    "var apidata={ content:\"<table class='w782 comm cyrjg'><thead><tr>"
    '<th>公告日期</th><th>机构持有比例</th><th>个人持有比例</th>'
    '<th>内部持有比例</th><th>总份额（亿份）</th></tr></thead><tbody>'
    '<tr><td>2026-06-30</td><td>0.43%</td><td>99.57%</td><td>0.17%</td><td>17.04</td></tr>'
    '<tr><td>2025-12-31</td><td>0.37%</td><td>99.63%</td><td>0.19%</td><td>21.44</td></tr>'
    '<tr><td>说明：* 表示该日数据为估算</td><td>---</td></tr>'
    '</tbody></table>",summary:"截至2026-06-30"};'
)

LRFPB_RESPONSE = (
    "var apidata={ content:\"<div><table class='w782 comm lrb'><thead><tr>"
    "<th class='first title'></th><th>2026-06-30</th><th>2025-12-31</th>"
    '</tr></thead><tbody>'
    "<tr class='high'><td class='tol'>一、收入：</td><td>-2,386,634,564.80</td><td>1,384,073,616.80</td></tr>"
    "<tr><td class='tol'>2.投资收益<br /><span>（损失以'-'填列）</span></td>"
    '<td>-642,542,314.23</td><td>-497,214,888.93</td></tr>'
    "<tr><td class='tol'>3.公允价值变动收益<br /><span>（损失以'-'填列）</span></td>"
    '<td>-1,714,240,503.88</td><td>---</td></tr>'
    "<tr><td class='tol'>减：二、费用</td><td>66,762,873.82</td><td>77,000,000.00</td></tr>"
    "<tr><td class='tol'>1.管理人报酬</td><td>57,020,712.28</td><td>60,000,000.00</td></tr>"
    "<tr><td class='tol'>2.托管费</td><td>9,503,452.04</td><td>10,000,000.00</td></tr>"
    "<tr><td class='tol'>3.销售服务费</td><td>---</td><td>---</td></tr>"
    "<tr><td class='tol'>4.交易费用</td><td>238,709.50</td><td>---</td></tr>"
    "<tr><td class='tol'>三、利润总额（亏损总额以'-'号填列）</td>"
    '<td>-2,453,397,438.62</td><td>1,198,238,645.50</td></tr>'
    "<tr><td class='tol'>减：所得税费用</td><td>---</td><td>---</td></tr>"
    "<tr><td class='tol'>四、净利润（亏损总额以'-'号填列）</td>"
    '<td>-2,453,397,438.62</td><td>1,198,238,645.50</td></tr>'
    '</tbody></table></div>",arryear:[2026,2025]};'
)


class TestF10Parsing:
    def test_parse_holder_matches_header_and_filters_footnotes(self):
        rows = parse_holder_structure(CYRJ_RESPONSE)
        assert len(rows) == 2
        assert rows[0] == {
            'report_date': '2026-06-30',
            'institution_ratio': 0.43,
            'retail_ratio': 99.57,
            'employee_holding_ratio': 0.17,
            'total_shares_yi': 17.04,
        }
        assert rows[1]['report_date'] == '2025-12-31'

    def test_parse_profit_matches_label_and_period_columns(self):
        rows = parse_profit_statement(LRFPB_RESPONSE)
        assert [r['report_date'] for r in rows] == ['2026-06-30', '2025-12-31']
        latest = rows[0]
        assert latest['net_profit'] == -2453397438.62
        assert latest['investment_income'] == -642542314.23
        assert latest['fair_value_change'] == -1714240503.88
        assert latest['management_fee'] == 57020712.28
        assert latest['trading_fee'] == 238709.50
        assert latest['sales_service_fee'] is None

    def test_unknown_header_returns_empty_instead_of_guessing(self):
        assert (
            parse_holder_structure('var apidata={ content:"<table><tr><th>未知</th></tr></table>",summary:""};') == []
        )
        assert (
            parse_profit_statement('var apidata={ content:"<table><tr><th>未知</th></tr></table>",arryear:[]};') == []
        )

    def test_adapter_identity(self):
        assert HolderProfitAdapter().get_name() == 'tiantian_f10'
        assert HolderProfitAdapter().get_version() == 'f10-cyrjg-lrfpb-v1'


class TestStoreAndBuild:
    def test_upsert_is_idempotent(self, db):
        rows = parse_holder_structure(CYRJ_RESPONSE)
        assert save_holder_structure(db, FUND, rows) == (2, 0)
        assert save_holder_structure(db, FUND, rows) == (0, 2)
        assert db.query(FundHolderStructure).count() == 2
        profits = parse_profit_statement(LRFPB_RESPONSE)
        assert save_profit_statement(db, FUND, profits) == (2, 0)
        assert save_profit_statement(db, FUND, profits) == (0, 2)
        assert db.query(FundProfitStatement).count() == 2

    def test_overlapping_report_periods_dedup(self, db):
        """相邻年份 F10 响应重叠同一报告期时按报告期去重，不撞唯一索引。"""
        rows = parse_profit_statement(LRFPB_RESPONSE) * 2
        assert save_profit_statement(db, FUND, rows) == (2, 0)
        assert db.query(FundProfitStatement).count() == 2

    def test_no_source_all_null_with_reason(self, db):
        holder = build_holder_structure(db, FUND)
        assert holder['coverage'] == 'unavailable'
        assert holder['institution_ratio'] is None and '无持有人结构数据源' in holder['reason']
        profit = build_profit_fees(db, FUND)
        assert profit['coverage'] == 'unavailable'
        assert profit['period_profit'] is None and profit['actual_fees'] is None
        assert profit['annualized_total_cost_pct'] is None
        assert '利润表' in profit['annualized_total_cost']['reason']

    def test_annualized_total_cost_missing_scale_stays_null_with_reason(self, db):
        """分母（同报告期规模）缺失时不估算，显式 null + reason。"""
        save_profit_statement(db, FUND, parse_profit_statement(LRFPB_RESPONSE))
        profit = build_profit_fees(db, FUND)
        assert profit['annualized_total_cost_pct'] is None
        cost = profit['annualized_total_cost']
        assert cost['total_expense_yuan'] == 66762873.82
        assert cost['net_assets_yi'] is None
        assert cost['annualization_factor'] == 2.0
        assert '净资产' in cost['reason']

    def test_available_source_fills_contract_and_separates_fee_snapshot(self, db):
        db.add(Fund(fund_code=FUND, name='测试基金'))
        db.add_all(
            [
                FeeRatio(fund_code=FUND, fee_type='management', rate=0.012),
                FeeRatio(fund_code=FUND, fee_type='custody', rate=0.002),
                FeeRatio(fund_code=FUND, fee_type='sales_service', rate=0.0),
            ]
        )
        db.add(
            FundScaleHistory(
                fund_code=FUND,
                report_date=date(2026, 6, 30),
                net_assets=66.84,
            )
        )
        save_holder_structure(db, FUND, parse_holder_structure(CYRJ_RESPONSE))
        save_profit_statement(db, FUND, parse_profit_statement(LRFPB_RESPONSE))

        holder = build_holder_structure(db, FUND)
        assert holder['coverage'] == 'available'
        assert holder['period'] == '2026-06-30'
        assert holder['institution_ratio'] == 0.43
        assert holder['employee_holding_ratio'] == 0.17
        assert holder['manager_holding_ratio'] is None and '未披露' in holder['reason']

        profit = build_profit_fees(db, FUND)
        assert profit['coverage'] == 'available'
        assert profit['period'] == '2026-06-30'
        assert profit['period_profit'] == -2453397438.62
        assert profit['actual_fees']['management_fee'] == 57020712.28
        assert profit['fees']['management_fee_pct'] == 1.2
        # 费率快照（%）与本期实际计提（元）分列，数值不同且语义明确
        assert profit['fees']['management_fee_pct'] != profit['actual_fees']['management_fee']
        assert profit['trading_fee_ratio'] is not None
        assert '不混用' in profit['basis']
        # #4215：年化总成本率 = 本期费用合计 ÷ 同报告期末净资产 × 半年报系数 2
        cost = profit['annualized_total_cost']
        assert cost['period'] == '2026-06-30'
        assert cost['total_expense_yuan'] == 66762873.82
        assert cost['net_assets_yi'] == 66.84
        assert cost['annualization_factor'] == 2.0
        assert cost['reason'] is None
        assert profit['annualized_total_cost_pct'] == round(66762873.82 / (66.84 * 1e8) * 100.0 * 2.0, 4)

        marks = dims.collect_fact_marks(db, 'MGR_X', FUND)
        assert marks[f'holders:{FUND}'] == '2026-06-30'
        assert marks[f'profit:{FUND}'] == '2026-06-30'

        html = render_manager_report_html(
            {
                'name': '测试经理',
                'holder_structure': holder,
                'profit_fees': profit,
            },
            {},
        )
        assert '-2,453,397,438.62' in html
        assert '0.43%' in html
        assert '本期实际计提' in html
