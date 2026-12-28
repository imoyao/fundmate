# -*- coding: utf-8 -*-
"""事实层 manager_funds 在线核对与代表作 QC 收紧（#4157）。"""

from __future__ import annotations

from datetime import date

from app.domains.funds.models import Fund, FundManager, Manager, ManagerTenure
from app.services.manager import manager_deep_analysis, manager_funds_fact, manager_narrative
from tests.services.test_manager_narrative import FINGERPRINT, _payload


def _seed(db):
    manager = Manager(name='核对经理', mgr_code='checkmgr000001')
    db.add(manager)
    db.flush()
    funds = {}
    for code in ('005827', '008261', '000001'):
        fund = Fund(fund_code=code, name=f'基金{code}')
        db.add(fund)
        db.flush()
        funds[code] = fund
    db.add_all(
        [
            FundManager(fund_id=funds['005827'].id, mgr_id=manager.id, is_classic=True),
            FundManager(fund_id=funds['008261'].id, mgr_id=manager.id, is_classic=False),
            FundManager(fund_id=funds['000001'].id, mgr_id=manager.id, is_classic=False),
        ]
    )
    # 005827 在任（current=True）；008261 在任但已写卸任日（以 current 为准）；
    # 000001 已卸任；任期缺失时不可当在任
    db.add_all(
        [
            ManagerTenure(
                fund_id=funds['005827'].id,
                mgr_id=manager.id,
                start_date=date(2020, 1, 1),
                end_date=None,
                current=True,
                source='test',
            ),
            ManagerTenure(
                fund_id=funds['008261'].id,
                mgr_id=manager.id,
                start_date=date(2021, 1, 1),
                end_date=date(2026, 1, 1),
                current=True,
                source='test',
            ),
            ManagerTenure(
                fund_id=funds['000001'].id,
                mgr_id=manager.id,
                start_date=date(2019, 1, 1),
                end_date=date(2024, 1, 1),
                current=False,
                source='test',
            ),
        ]
    )
    db.commit()
    return manager


def test_build_manager_funds_fact_distinguishes_active_known_classic(db):
    manager = _seed(db)
    fact = manager_funds_fact.build_manager_funds_fact(db, manager)
    assert fact['active_codes'] == ['005827', '008261']
    assert fact['known_codes'] == ['000001', '005827', '008261']
    assert fact['classic_codes'] == ['005827']


def test_fingerprint_includes_manager_funds_and_payload_exposes_it(db):
    manager = _seed(db)
    inputs = manager_deep_analysis._collect_inputs(db, manager)
    assert inputs.manager_funds['active_codes'] == ['005827', '008261']
    fp1 = manager_deep_analysis.build_fingerprint(inputs)
    changed = manager_deep_analysis.AnalysisInputs(
        mgr_code=inputs.mgr_code,
        subject_fund_code=inputs.subject_fund_code,
        window_start=inputs.window_start,
        window_end=inputs.window_end,
        marks=inputs.marks,
        tier_override=inputs.tier_override,
        legs=inputs.legs,
        manager_funds={'active_codes': ['005827'], 'known_codes': ['005827'], 'classic_codes': ['005827']},
    )
    assert manager_deep_analysis.build_fingerprint(changed) != fp1

    payload = manager_deep_analysis._assemble(db, manager, inputs, representative=False)
    assert payload['manager_funds'] == inputs.manager_funds
    # 报告页展示「名称 + 编码」与内链需要代码 → 名称映射
    assert payload['fund_names'] == {
        '000001': '基金000001',
        '005827': '基金005827',
        '008261': '基金008261',
    }


def test_qc_rejects_representative_outside_active_and_excluded_outside_known():
    bundle = {
        **{
            k: v
            for k, v in _payload().items()
            if k not in ('contract_version', 'prompt_version', 'mgr_code', 'legs', 'fact_fingerprint')
        },
        'manager_funds': {
            'active_codes': ['005827'],
            'known_codes': ['005827', '000001'],
            'classic_codes': ['005827'],
        },
    }
    bundle['conclusion'] = {'tier': 'watch'}
    bundle['legs'] = {'key': 'default', 'label': '默认'}
    payload = _payload()

    report = manager_narrative.validate_narrative(payload, bundle, expected_fingerprint=FINGERPRINT)
    assert not report.ok
    assert any('manager_funds.active_codes' in v for v in report.violations)

    payload['representative_products']['by_direction'][0]['backup']['fund_code'] = '005827'
    payload['representative_products']['by_direction'][0]['primary']['fund_code'] = '005827'
    payload['representative_products']['excluded'] = [
        {'fund_code': '999999', 'reason': '排除', 'fact_refs': ['subject.fund_code']}
    ]
    report = manager_narrative.validate_narrative(payload, bundle, expected_fingerprint=FINGERPRINT)
    assert not report.ok
    assert any('manager_funds.known_codes' in v for v in report.violations)

    # 缺 manager_funds 时 fail-closed
    report = manager_narrative.validate_narrative(
        payload,
        {'conclusion': {'tier': 'watch'}, 'legs': {'key': 'default', 'label': '默认'}},
        expected_fingerprint=FINGERPRINT,
    )
    assert not report.ok
    assert any('manager_funds' in v for v in report.violations)
