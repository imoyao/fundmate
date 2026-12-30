# -*- coding: utf-8 -*-
"""P6-3 深度证据全系统复用（#4196）：单一真相源、缺失显式 null+reason、不打分推荐。"""

from datetime import date

from app.domains.funds.models import (
    Fund,
    FundHolderStructure,
    FundLeaderboardSnapshot,
    FundManager,
    FundPeriodicReportMetrics,
    Manager,
    ManagerTenure,
)
from app.services.fund.fund_leaderboard_service import resolve_fund_pool
from app.services.product.product_evidence import (
    COMPLETENESS_FIELDS,
    build_fund_evidence_summaries,
    build_fund_evidence_summary,
    build_fund_holder_profit,
    build_manager_evidence_reuse,
)
from app.services.watchlist_display.sort import apply_user_sort

FUND_A = '610001'
FUND_B = '610002'
FUND_C = '610003'
MGR = 'mgr419600001'


def _seed(db):
    mgr = Manager(mgr_code=MGR, name='李复用')
    db.add(mgr)
    db.flush()
    for code, name in ((FUND_A, '复用混合A'), (FUND_B, '复用混合B'), (FUND_C, '复用混合C')):
        db.add(Fund(fund_code=code, name=name, fund_type_id=1, fund_variety_id=1, company_id=1))
    db.flush()
    fund_a = db.query(Fund).filter(Fund.fund_code == FUND_A).one()
    fund_b = db.query(Fund).filter(Fund.fund_code == FUND_B).one()
    db.add(FundManager(fund_id=fund_a.id, mgr_id=mgr.id))
    db.add(FundManager(fund_id=fund_b.id, mgr_id=mgr.id))
    for fund_row in (fund_a, fund_b):
        db.add(
            ManagerTenure(
                fund_id=fund_row.id,
                mgr_id=mgr.id,
                start_date=date(2024, 1, 1),
                end_date=None,
                current=True,
                source='test',
            )
        )
    db.add(
        FundPeriodicReportMetrics(
            fund_code=FUND_A,
            report_date=date(2025, 12, 31),
            institution_share_ratio=40.0,
            manager_holding_range='10~50万份',
            manager_holding_lower_wan=10.0,
            profitable_investor_ratio=62.0,
            weighted_avg_nav_profit_rate=12.0,
            nav_growth_rate=10.0,
        )
    )
    db.add(
        FundPeriodicReportMetrics(
            fund_code=FUND_A,
            report_date=date(2026, 6, 30),
            institution_share_ratio=46.5,
            manager_holding_range='50~100万份',
            manager_holding_lower_wan=50.0,
            profitable_investor_ratio=71.5,
            weighted_avg_nav_profit_rate=8.25,
            nav_growth_rate=7.0,
        )
    )
    db.add(
        FundHolderStructure(fund_code=FUND_A, report_date=date(2025, 12, 31), institution_ratio=35.0, retail_ratio=65.0)
    )
    db.add(
        FundPeriodicReportMetrics(
            fund_code=FUND_B,
            report_date=date(2026, 6, 30),
            institution_share_ratio=20.0,
            weighted_avg_nav_profit_rate=5.0,
        )
    )
    db.commit()


def test_summary_batch_and_completeness(db):
    _seed(db)
    summaries = build_fund_evidence_summaries(db, [FUND_A, FUND_B, FUND_C])
    a, b, c = summaries[FUND_A], summaries[FUND_B], summaries[FUND_C]
    assert a['evidence_completeness']['covered'] == len(COMPLETENESS_FIELDS)
    assert a['evidence_completeness']['coverage'] == 'available'
    assert a['institution_ratio'] == 46.5
    assert a['manager_holding_range'] == '50~100万份'
    assert a['weighted_minus_time_pp'] == 1.25
    assert a['alignment_disclosed'] is True
    assert b['evidence_completeness']['missing'] == ['经理自持区间', '盈利投资者占比']
    assert b['weighted_minus_time_pp'] is None
    assert '缺其一' in b['weighted_gap_reason']
    assert c['evidence_completeness']['covered'] == 0
    assert c['available'] is False
    assert '定期报告正文扩展指标' in c['reason']
    assert '不是投资评分' in c['evidence_completeness']['basis']


def test_summary_empty_code(db):
    out = build_fund_evidence_summary(db, None)
    assert out['coverage'] == 'unavailable'
    assert out['alignment_disclosed'] is False
    assert out['weighted_minus_time_pp'] is None
    assert out['reason'] == '无基金代码'


def test_fund_holder_profit_reuses_source_and_separates_caliber(db):
    _seed(db)
    data = build_fund_holder_profit(db, FUND_A)
    assert data['period'] == '2026-06-30'
    assert data['holder_structure']['manager_holding']['range_text'] == '50~100万份'
    assert data['fund_return_caliber']['weighted_avg_nav_profit_rate'] == 8.25
    assert data['fund_return_caliber']['nav_growth_rate'] == 7.0
    assert data['institution_trend'][0]['institution_ratio'] == 46.5
    assert data['institution_trend'][1]['institution_ratio'] == 40.0
    assert '分母不同' in data['account_caliber_note']
    assert '不混用' in data['account_caliber_note']


def test_manager_evidence_reuse_matrix_and_p7_career(db):
    _seed(db)
    data = build_manager_evidence_reuse(db, MGR)
    assert data['available'] is True
    assert {r['fund_code'] for r in data['product_matrix']['rows']} == {FUND_A, FUND_B}
    assert data['representative_fund_code'] == FUND_A
    assert data['representative_holding']['range_text'] == '50~100万份'
    assert 'pending' not in data['career_timeline']
    assert data['career_timeline']['window'] == '5y'
    assert data['career_timeline']['benchmark_code'] == '885001.WI'
    assert data['career_timeline']['segments'] == []
    assert data['career_timeline']['reason'] is not None
    assert 'pending' not in data['cross_company']
    assert data['cross_company']['company_count'] == 0
    assert '不是投资评分或建议' in data['cross_company']['disclaimer']


def test_alignment_sort_known_first_unknown_last(db):
    _seed(db)
    summaries = build_fund_evidence_summaries(db, [FUND_A, FUND_B, FUND_C])
    rows = [
        {'symbol': FUND_C, 'is_pinned': False, 'evidence': summaries[FUND_C]},
        {'symbol': FUND_B, 'is_pinned': False, 'evidence': summaries[FUND_B]},
        {'symbol': FUND_A, 'is_pinned': False, 'evidence': summaries[FUND_A]},
    ]
    ordered = apply_user_sort(rows, 'evidence_alignment', 'desc')
    assert [r['symbol'] for r in ordered] == [FUND_A, FUND_C, FUND_B]
    # 两条均未披露自持区间时保持原序，绝不把「未披露」当 0 排在已披露之前
    assert ordered[-1]['evidence']['alignment_disclosed'] is False


def test_alignment_only_filter_and_page_evidence(db):
    from app.services.watchlist_display.rows import list_items_paginated

    _seed(db)
    from app.domains.watchlist.models import WatchlistItem

    for code, name in ((FUND_A, '复用混合A'), (FUND_B, '复用混合B'), (FUND_C, '复用混合C')):
        db.add(WatchlistItem(symbol=code, name=name, asset_type='FUND'))
    db.commit()
    params = {
        'status': None,
        'venue': None,
        'market': None,
        'group_id': None,
        'search': None,
        'favorite': False,
        'symbol': None,
        'tag_ids_str': None,
        'tag_id': None,
        'asset_types': None,
        'page': 1,
        'per_page': 20,
        'sort_by': 'evidence_alignment',
        'sort_order': 'desc',
        'fields': 'full',
        'alignment_only': True,
        'family_id': 1,
    }
    rows, total = list_items_paginated(db, 1, params)
    assert total == 1
    assert rows[0]['symbol'] == FUND_A
    assert rows[0]['evidence']['evidence_completeness']['covered'] == 4


def test_fund_pool_attaches_evidence_completeness(db):
    _seed(db)
    db.add(
        FundLeaderboardSnapshot(
            board_key='recovery',
            fund_code=f'{FUND_A}.OF',
            fund_name='复用混合A',
            rank=1,
            as_of=date(2026, 6, 30),
            payload={'fund_code': f'{FUND_A}.OF', 'yield_value': 8.25},
        )
    )
    db.commit()
    data = resolve_fund_pool(db)
    assert data['as_of'] == '2026-06-30'
    fund = data['boards'][0]['funds'][0]
    assert fund['yield_value'] == 8.25
    assert fund['evidence_completeness']['covered'] == 4
    assert '不是投资评分' in fund['evidence_completeness']['basis']
