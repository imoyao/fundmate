# -*- coding: utf-8 -*-
"""P6-2 证据深化事实与渲染判据（#4195）。

覆盖：多产品矩阵 / 基金层面收益口径与用户账户 XIRR 两块独立卡片 /
言行一致性四档判定 / 持仓分层 / 单文件 HTML 同步渲染 / 指纹失效。
"""

from datetime import date

import pytest

from app.domains.funds.models import (
    FeeRatio,
    Fund,
    FundHolderStructure,
    FundHolding,
    FundManager,
    FundPeriodicReportMetrics,
    FundRiskMetrics,
    FundScaleHistory,
    Manager,
    ManagerSayDoCache,
    ManagerTenure,
)
from app.services.manager.manager_evidence_account import build_account_return
from app.services.manager.manager_evidence_deep import (
    FRAGMENT_RATIO_THRESHOLD,
    build_evidence_deep,
    build_fund_return_caliber,
    build_holding_layers,
    build_product_matrix,
)
from app.services.manager.manager_evidence_verdicts import (
    VERDICT_PARTIAL,
    VERDICT_UNEXPLAINED,
    VERDICT_UNVERIFIED,
    VERDICT_VERIFIED,
    build_say_do_verdicts,
)
from app.services.manager.manager_fact_dimensions import (
    FACT_CALIBER_VERSION,
    FACT_DIMENSION_KEYS,
    collect_fact_marks,
)
from app.services.manager.manager_report_html_evidence import render_evidence_section
from app.services.manager.manager_report_html_evidence_deep import (
    render_account_return_caliber,
    render_fund_return_caliber,
)

FUND = '600001'
FUND_C = '600002'
MGR = 'mgr419500001'


def _seed(db):
    mgr = Manager(mgr_code=MGR, name='张证据')
    db.add(mgr)
    db.flush()
    for code, name in ((FUND, '证据混合A'), (FUND_C, '证据混合C')):
        db.add(
            Fund(
                fund_code=code,
                name=name,
                fund_type_id=1,
                fund_variety_id=1,
                company_id=1,
            )
        )
    db.flush()
    fund_a = db.query(Fund).filter(Fund.fund_code == FUND).one()
    fund_c = db.query(Fund).filter(Fund.fund_code == FUND_C).one()
    db.add(FundManager(fund_id=fund_a.id, mgr_id=mgr.id))
    db.add(FundManager(fund_id=fund_c.id, mgr_id=mgr.id))
    for fund_row in (fund_a, fund_c):
        db.add(
            ManagerTenure(
                fund_id=fund_row.id,
                mgr_id=mgr.id,
                start_date=date(2025, 1, 1),
                end_date=None,
                current=True,
                source='test',
            )
        )
    db.add(FundScaleHistory(fund_code=FUND, report_date=date(2026, 9, 30), net_assets=12.5))
    db.add(FundHolderStructure(fund_code=FUND, report_date=date(2026, 6, 30), institution_ratio=31.5))
    db.add(
        FundPeriodicReportMetrics(
            fund_code=FUND,
            report_date=date(2026, 6, 30),
            manager_holding_range='10~50（万份）',
            profitable_investor_ratio=89.81,
            weighted_avg_nav_profit_rate=84.86,
            nav_growth_rate=102.9,
        )
    )
    db.add(
        FundRiskMetrics(
            fund_code=FUND,
            as_of=date(2026, 9, 30),
            fund_type_id=1,
            basis='acc_nav',
            window_label='近3年',
            annual_return=18.2,
            max_drawdown=-12.3,
        )
    )
    for fee_type, rate in (('management', 0.012), ('custody', 0.002), ('sales_service', 0.004)):
        db.add(FeeRatio(fund_code=FUND, fee_type=fee_type, rate=str(rate)))
    db.add(
        FundHolding(
            fund_code=FUND,
            report_period='2026Q3',
            report_date=date(2026, 9, 30),
            holding_basis='top10',
            stock_code='600519',
            stock_name='有效持仓',
            ratio=6.5,
            rank=1,
            source='eastmoney',
        )
    )
    db.add(
        FundHolding(
            fund_code=FUND,
            report_period='2026Q3',
            report_date=date(2026, 9, 30),
            holding_basis='top10',
            stock_code='000001',
            stock_name='疑似碎股',
            ratio=FRAGMENT_RATIO_THRESHOLD / 2,
            rank=2,
            source='eastmoney',
        )
    )
    db.commit()
    return mgr


class TestProductMatrix:
    def test_ac_not_merged_and_missing_fields_stay_null(self, db):
        mgr = _seed(db)
        block = build_product_matrix(db, mgr.mgr_code, mgr.id)
        assert block['coverage'] == 'available'
        assert block['available'] is True
        assert [r['fund_code'] for r in block['rows']] == [FUND, FUND_C]
        assert 'A/C 份额不合并' in block['basis']
        row_a = block['rows'][0]
        assert row_a['max_drawdown'] == -12.3
        assert row_a['net_assets_yi'] == 12.5
        assert row_a['institution_ratio'] == 31.5
        assert row_a['manager_holding_range'] == '10~50（万份）'
        assert row_a['total_operating_fee_pct'] == pytest.approx(1.8)
        assert row_a['equity_position_ratio'] is None
        assert '股票仓位无源' in row_a['reason']
        row_c = block['rows'][1]
        assert row_c['net_assets_yi'] is None
        assert row_c['manager_holding_range'] is None

    def test_no_manager_returns_unavailable(self, db):
        block = build_product_matrix(db, None, None)
        assert block['coverage'] == 'unavailable'
        assert block['rows'] == []

    def test_tenure_annual_return_converted_to_percent(self, db):
        from app.services.manager.manager_evidence_deep import _matrix_row

        _seed(db)
        row = _matrix_row(
            db,
            {'fund_code': FUND, 'fund_name': '证据混合A', 'annualized_return': 0.108222, 'is_co_managed': False},
        )
        assert row['tenure_annual_return'] == pytest.approx(10.8222)


class TestReturnCaliberCards:
    def test_fund_and_account_cards_are_independent(self, db, monkeypatch):
        _seed(db)
        fact = {
            'holder_structure': {
                'profitable_investor_ratio': 89.81,
                'period': '2026-06-30',
            },
            'profit_fees': {
                'period': '2026-06-30',
                'weighted_avg_nav_profit_rate': 84.86,
                'nav_growth_rate': 102.9,
                'scale_decomposition': {
                    'begin_net_assets_yi': 10.0,
                    'end_net_assets_yi': 12.5,
                    'reason': None,
                },
            },
        }
        fund_card = build_fund_return_caliber(fact)
        assert fund_card['scope'] == 'fund_holders'
        assert fund_card['coverage'] == 'available'
        assert fund_card['weighted_avg_nav_profit_rate'] == 84.86
        assert fund_card['nav_growth_rate'] == 102.9
        assert 'XIRR' in fund_card['basis']

        from app.services.performance import calculators

        monkeypatch.setattr(
            calculators,
            'calculate_symbol_xirr',
            lambda *_a, **_kw: {'xirr': 0.0, 'cashflow_count': 0},
        )
        account_card = build_account_return(db, 1, FUND)
        assert account_card['scope'] == 'user_account'
        assert account_card['coverage'] == 'unavailable'
        assert account_card['xirr'] is None
        assert account_card['cashflow_count'] == 0
        assert '未持有' in account_card['reason']
        assert '基金层面持有人整体' in fund_card['basis']
        assert '用户账户层面资金加权年化' in account_card['basis']

        monkeypatch.setattr(
            calculators,
            'calculate_symbol_xirr',
            lambda *_a, **_kw: {'xirr': 0.1423, 'cashflow_count': 7},
        )
        account_card = build_account_return(db, 1, FUND)
        assert account_card['coverage'] == 'available'
        assert account_card['xirr'] == pytest.approx(0.1423)
        assert account_card['cashflow_count'] == 7

    def test_account_xirr_failure_degrades_without_breaking_report(self, db, monkeypatch):
        from app.services.performance import calculators

        def _boom(*_a, **_kw):
            raise RuntimeError('user db unavailable')

        monkeypatch.setattr(calculators, 'calculate_symbol_xirr', _boom)
        card = build_account_return(db, 1, FUND)
        assert card['coverage'] == 'unavailable'
        assert card['xirr'] is None
        assert '计算不可用' in card['reason']

        monkeypatch.setattr(
            calculators,
            'calculate_symbol_xirr',
            lambda *_a, **_kw: {'xirr': None, 'cashflow_count': 11},
        )
        card = build_account_return(db, 1, FUND)
        assert card['coverage'] == 'unavailable'
        assert card['xirr'] is None
        assert card['cashflow_count'] == 11
        assert '11 笔现金流' in card['reason']

    def test_html_renders_two_independent_cards(self):
        fact = {
            'fund_return_caliber': {
                'coverage': 'available',
                'available': True,
                'scope': 'fund_holders',
                'period': '2026-06-30',
                'weighted_avg_nav_profit_rate': 84.86,
                'nav_growth_rate': 102.9,
                'profitable_investor_ratio': 89.81,
                'scale_decomposition': {'begin_net_assets_yi': 10.0, 'end_net_assets_yi': 12.5, 'reason': None},
                'basis': '基金层面持有人整体口径',
                'reason': None,
            },
            'account_return_caliber': {
                'coverage': 'unavailable',
                'available': False,
                'scope': 'user_account',
                'xirr': None,
                'cashflow_count': 0,
                'basis': '用户账户层面资金加权年化',
                'reason': '当前家庭账户未持有该基金或无对应现金流',
            },
        }
        html_a = render_fund_return_caliber(fact)
        html_b = render_account_return_caliber(fact)
        assert '⑧ 基金层面收益口径' in html_a
        assert '⑨ 用户账户 XIRR' in html_b
        assert '84.86%' in html_a and '102.90%' in html_a
        assert '当前家庭账户未持有该基金或无对应现金流' in html_b
        assert '0.00%' not in html_b
        assert '基金层面持有人整体口径' in html_a
        assert '用户账户层面资金加权年化' in html_b


class TestSayDoVerdicts:
    def _anchors(self):
        return {
            'coverage': 'available',
            'available': True,
            'anchors': [
                {
                    'industry': '半导体',
                    'quote': '看好先进逻辑扩产',
                    'quote_matched': '先进逻辑扩产',
                    'label': '一致',
                },
                {
                    'industry': '消费电子',
                    'quote': '看好端侧智能化',
                    'quote_matched': '消费电子',
                    'label': '有温差',
                },
                {
                    'industry': '通信',
                    'quote': '资本开支增长 25%',
                    'quote_matched': '资本开支',
                    'label': '一致',
                },
                {
                    'industry': '医药',
                    'quote': '未定位的引句',
                    'quote_matched': None,
                    'label': '一致',
                },
            ],
        }

    def test_four_verdicts_and_traceable_quote(self, db):
        mgr = _seed(db)
        payload = {
            'available': True,
            'nodes': [
                {
                    'quote': '看好先进逻辑扩产',
                    'label': '一致',
                    'statement': '看好先进逻辑',
                    'industries': [{'name': '半导体', 'ratio_in_nv': 0.2256}],
                },
                {
                    'quote': '看好端侧智能化',
                    'label': '有温差',
                    'statement': '看好端侧',
                    'industries': [{'name': '消费电子', 'ratio_in_nv': 0.1475}],
                },
                {
                    'quote': '资本开支增长 25%',
                    'label': '一致',
                    'statement': '资本开支',
                    'industries': [],
                },
                {'quote': '未定位的引句', 'label': '一致', 'industries': []},
            ],
        }
        db.add(ManagerSayDoCache(mgr_code=MGR, payload_json=payload, source='seefundgo'))
        db.commit()
        block = build_say_do_verdicts(db, MGR, self._anchors())
        assert block['coverage'] == 'available'
        assert [r['verdict'] for r in block['rows']] == [
            VERDICT_VERIFIED,
            VERDICT_PARTIAL,
            VERDICT_UNEXPLAINED,
            VERDICT_UNVERIFIED,
        ]
        assert block['rows'][0]['industries'][0]['ratio_in_nv'] == 0.2256
        assert block['rows'][2]['quote'] == '资本开支增长 25%'

    def test_no_snapshot_stays_unavailable(self, db):
        block = build_say_do_verdicts(db, MGR, self._anchors())
        assert block['coverage'] == 'unavailable'
        assert block['rows'] == []


class TestHoldingLayersAndFingerprint:
    def test_fragment_detection_and_pb_stay_null_with_reason(self, db):
        mgr = _seed(db)
        profit = {
            'trading_discipline': {
                'weighted_pb': None,
                'sell_realized_pnl_rate': None,
                'annualized_side_turnover_pct': 120.0,
                'unavailable_reason': '需个股级历史估值与买入成本',
            }
        }
        block = build_holding_layers(db, FUND, profit)
        assert block['coverage'] == 'available'
        assert block['period'] == '2026Q3'
        assert block['effective_count'] == 1
        assert block['fragment_count'] == 1
        assert block['fragments'][0]['stock_code'] == '000001'
        assert block['weighted_pb'] is None
        assert block['sell_realized_pnl_rate'] is None
        assert block['annualized_side_turnover_pct'] == 120.0
        assert block['valuation_monotonicity'] is None
        assert '个股级历史估值' in block['unavailable_reason']

    def test_evidence_deep_assembly_fingerprint_and_html(self, db):
        mgr = _seed(db)
        fact = {
            'subject': {'fund_code': FUND},
            'holder_structure': {'profitable_investor_ratio': 89.81},
            'profit_fees': {
                'weighted_avg_nav_profit_rate': 84.86,
                'nav_growth_rate': 102.9,
                'trading_discipline': None,
            },
            'evidence_anchors': {'anchors': []},
        }
        blocks = build_evidence_deep(db, mgr.mgr_code, mgr.id, fact)
        assert set(blocks) == {'product_matrix', 'fund_return_caliber', 'say_do_verdicts', 'holding_layers'}
        assert FACT_CALIBER_VERSION == 'v6'
        for key in blocks:
            assert key in FACT_DIMENSION_KEYS
            assert blocks[key]['coverage'] in ('available', 'partial', 'unavailable')
        marks = collect_fact_marks(db, mgr.mgr_code, FUND)
        assert f'matrix:{mgr.mgr_code}' in marks
        assert marks[f'matrix:{mgr.mgr_code}'] is not None
        html = render_evidence_section({**fact, **blocks})
        for title in (
            '⑦ 在管产品横向矩阵',
            '⑧ 基金层面收益口径',
            '⑨ 用户账户 XIRR',
            '⑪ 持仓分层与交易纪律',
        ):
            assert title in html
        # 言行一致归基金详情页展示，事实层仍保留 say_do_verdicts
        assert '⑩ 言行一致性判定表' not in html
        assert 'A/C 份额不合并' in html
