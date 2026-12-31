# -*- coding: utf-8 -*-
"""PR-2 职业生涯服务测试（#4197 T6–T9）：三档窗口 / 按段指标 / 跨公司稳定性 / 身份开关。"""

from datetime import date

import pytest

from app.domains.funds.models import (
    DailyWorth,
    Fund,
    Manager,
    ManagerFundHistory,
    ManagerPerson,
    ManagerStint,
)
from app.domains.indices.models import IndexDaily as IndexDailyModel
from app.services.manager import manager_fact_dimensions
from app.services.manager.manager_career_service import (
    DEFAULT_WINDOW,
    REASON_NO_IDENTITY,
    WINDOW_YEARS,
    build_career_fact_blocks,
    build_manager_career_result,
)
from app.services.product.product_evidence import build_manager_evidence_reuse

TODAY = date(2026, 12, 29)
MGR_A = 'p7a000000001'
MGR_B = 'p7b000000001'
MGR_C = 'p7c000000001'
FUND_A = '710001'
FUND_B = '710002'
FUND_C = '710003'


def _seed(db, *, confirmed: bool = True, private_stint: bool = False):
    person = ManagerPerson(canonical_name='陈 careers')
    db.add(person)
    db.flush()
    person_id = person.id if confirmed else None
    mgr_a = Manager(mgr_code=MGR_A, name='陈 careers', person_id=person_id)
    mgr_b = Manager(mgr_code=MGR_B, name='陈 careers', person_id=person_id)
    db.add_all([mgr_a, mgr_b])
    db.flush()
    for code, name in ((FUND_A, 'P7 混合A'), (FUND_B, 'P7 混合B')):
        db.add(Fund(fund_code=code, name=name, fund_type_id=1, fund_variety_id=1, company_id=1))
    db.flush()
    stints = [
        ManagerStint(
            stint_key='p7a|A公司|2016-01-01',
            person_id=person_id,
            mgr_id=mgr_a.id,
            company_name='A公司',
            org_type='public_fund',
            start_date=date(2016, 1, 1),
            end_date=date(2020, 12, 31),
            is_current=False,
            source='test',
        ),
        ManagerStint(
            stint_key='p7b|B公司|2021-01-01',
            person_id=person_id,
            mgr_id=mgr_b.id,
            company_name='B私募' if private_stint else 'B公司',
            org_type='private_fund' if private_stint else 'public_fund',
            start_date=date(2021, 1, 1),
            end_date=None,
            is_current=True,
            source='test',
        ),
    ]
    db.add_all(stints)
    db.add_all(
        [
            ManagerFundHistory(
                manager_name='陈 careers',
                mgr_id=mgr_a.id,
                source_company_name='',
                fund_code=FUND_A,
                fund_name='P7 混合A',
                fund_type='混合型-偏股',
                start_date=date(2016, 1, 1),
                end_date=date(2020, 12, 31),
            ),
        ]
    )
    if not private_stint:
        db.add(
            ManagerFundHistory(
                manager_name='陈 careers',
                mgr_id=mgr_b.id,
                source_company_name='',
                fund_code=FUND_B,
                fund_name='P7 混合B',
                fund_type='混合型-偏股',
                start_date=date(2021, 1, 1),
                end_date=None,
            )
        )
    nav_targets = [(FUND_A, date(2016, 1, 1), date(2020, 12, 31))]
    if not private_stint:
        nav_targets.append((FUND_B, date(2021, 1, 1), date(2026, 12, 1)))
    for code, start, end in nav_targets:
        day = start
        nav = 1.0
        while day <= end:
            db.add(DailyWorth(fund_code=code, date=day, acc_nav=nav))
            nav *= 1.0005 if day.month <= 6 else 0.9995
            day = date.fromordinal(day.toordinal() + 30)
    db.add(IndexDailyModel(index_code='885001.WI', trade_date=date(2016, 1, 1), close=1000.0, source='jiucaishuo'))
    db.add(IndexDailyModel(index_code='885001.WI', trade_date=date(2026, 12, 1), close=1500.0, source='jiucaishuo'))
    db.flush()
    return person_id


def test_three_window_switch_and_include_history(db):
    _seed(db)
    all_chain = build_manager_career_result(db, MGR_A, window='all', today=TODAY)
    five = build_manager_career_result(db, MGR_A, window=DEFAULT_WINDOW, today=TODAY)
    three = build_manager_career_result(db, MGR_A, window='3y', today=TODAY)
    assert all_chain['identity_status'] == 'confirmed'
    assert len(all_chain['segments']) == 2
    assert all_chain['benchmark_code'] == '885001.WI'
    assert len(all_chain['chain']) >= len(five['chain']) >= len(three['chain'])
    assert five['window'] == '5y' and three['window'] == '3y'
    assert three['chain'][0]['value'] == pytest.approx(1.0)

    single = build_manager_career_result(db, MGR_A, window='all', include_history=False, today=TODAY)
    assert len(single['segments']) == 1
    assert single['segments'][0]['company_name'] == 'A公司'

    with pytest.raises(ValueError):
        build_manager_career_result(db, MGR_A, window='10y', today=TODAY)


def test_segment_metrics_and_cross_company_stability(db):
    _seed(db)
    out = build_manager_career_result(db, MGR_A, window='all', today=TODAY)
    assert len(out['segments']) == 2
    first = out['segments'][0]
    assert first['metrics']['annualized_return_pct'] is not None
    assert first['metrics']['max_drawdown_pct'] is not None
    assert first['metrics']['style_exposure'] is None
    assert first['metrics']['style_reason'] is not None
    stability = out['stability']
    assert stability['company_count'] == 2
    assert stability['stint_count'] == 2
    assert stability['gap_count'] == 1
    assert '1 处日期空档' in stability['narrative']
    assert '无公开净值' not in stability['narrative']
    assert stability['annualized_dispersion_pp'] is not None
    assert '不是投资评分或建议' in stability['disclaimer']


def test_private_no_nav_segment_stays_explicitly_unavailable(db):
    _seed(db, private_stint=True)
    out = build_manager_career_result(db, MGR_A, window='all', today=TODAY)
    private = out['segments'][1]
    assert private['available'] is False
    assert private['reason'] == 'no_fund_history'
    assert private['metrics']['annualized_return_pct'] is None
    assert private['metrics']['max_drawdown_pct'] is None
    assert any(g['kind'] == 'unavailable' for g in out['gaps'])
    # unavailable 条目与任职段同区间，表达的是「这段无净值」，不是日期空档
    assert out['stability']['gap_count'] == 0
    assert '1 段无公开净值' in out['stability']['narrative']
    assert '日期空档' not in out['stability']['narrative']


def test_unavailable_segment_is_not_counted_as_date_gap(db):
    """中间夹一段无净值任职：gap_count 只数两侧可用段之间的日期空档。"""
    person_id = _seed(db, private_stint=True)
    mgr_c = Manager(mgr_code=MGR_C, name='陈 careers', person_id=person_id)
    db.add(mgr_c)
    db.flush()
    private = db.query(ManagerStint).filter(ManagerStint.stint_key == 'p7b|B公司|2021-01-01').one()
    private.end_date = date(2022, 12, 31)
    private.is_current = False
    db.add(Fund(fund_code=FUND_C, name='P7 混合C', fund_type_id=1, fund_variety_id=1, company_id=1))
    db.add_all(
        [
            ManagerStint(
                stint_key='p7c|C公司|2023-01-01',
                person_id=person_id,
                mgr_id=mgr_c.id,
                company_name='C公司',
                org_type='public_fund',
                start_date=date(2023, 1, 1),
                end_date=None,
                is_current=True,
                source='test',
            ),
            ManagerFundHistory(
                manager_name='陈 careers',
                mgr_id=mgr_c.id,
                source_company_name='',
                fund_code=FUND_C,
                fund_name='P7 混合C',
                fund_type='混合型-偏股',
                start_date=date(2023, 1, 1),
                end_date=None,
            ),
        ]
    )
    day, nav = date(2023, 1, 1), 1.0
    while day <= date(2026, 12, 1):
        db.add(DailyWorth(fund_code=FUND_C, date=day, acc_nav=nav))
        nav *= 1.0005
        day = date.fromordinal(day.toordinal() + 30)
    db.flush()
    out = build_manager_career_result(db, MGR_A, window='all', today=TODAY)
    kinds = [g['kind'] for g in out['gaps']]
    assert kinds.count('unavailable') == 1
    assert kinds.count('gap') == 1
    stability = out['stability']
    assert stability['gap_count'] == 1
    assert stability['stint_count'] == 3
    assert stability['company_count'] == 3
    assert '1 处日期空档，1 段无公开净值' in stability['narrative']


def test_unconfirmed_namesake_never_crosses_mgr_code(db):
    _seed(db, confirmed=False)
    out = build_manager_career_result(db, MGR_A, window='all', today=TODAY)
    assert out['identity_status'] == 'unconfirmed'
    assert out['identity_reason'] == REASON_NO_IDENTITY
    assert len(out['segments']) == 1
    assert out['stability']['company_count'] == 1


def test_fact_layer_v5_and_manager_evidence_reuse(db):
    _seed(db)
    assert manager_fact_dimensions.FACT_CALIBER_VERSION == 'v6'
    assert 'career_timeline' in manager_fact_dimensions.FACT_DIMENSION_KEYS
    assert 'cross_company' in manager_fact_dimensions.FACT_DIMENSION_KEYS
    marks = manager_fact_dimensions.collect_fact_marks(db, MGR_A, None)
    assert f'career:{MGR_A}' in marks
    blocks = build_career_fact_blocks(db, MGR_A)
    assert blocks['career_timeline']['window'] == DEFAULT_WINDOW
    assert blocks['career_window']['default'] == DEFAULT_WINDOW
    assert blocks['career_window']['options'] == list(WINDOW_YEARS)
    reuse = build_manager_evidence_reuse(db, MGR_A)
    assert 'pending' not in reuse['career_timeline']
    assert reuse['career_timeline']['benchmark_code'] == '885001.WI'
    assert reuse['career_timeline']['window'] == DEFAULT_WINDOW
    assert reuse['cross_company']['company_count'] == 1
