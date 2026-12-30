# -*- coding: utf-8 -*-
"""#1942 费率字段补齐：运作费用写入 / upsert / 缺项不补 0 / 单一写入口。"""

from unittest.mock import MagicMock, patch

from app.domains.funds.models import FeeRatio, Fund
from app.services.fund import fund_fee_sync
from app.services.fund.fund_service import FundService


def _seed_fund(db):
    db.add(Fund(fund_code='000001', name='测试基金'))
    db.commit()


def test_apply_operating_fees_writes_decimals(db):
    _seed_fund(db)
    outcomes = fund_fee_sync.apply_operating_fees(
        db,
        '000001',
        {'management_fee': 0.5, 'custody_fee': 0.1, 'sales_service_fee': 0.0},
    )
    db.commit()
    assert outcomes == {'management': 'inserted', 'custody': 'inserted', 'sales_service': 'inserted'}
    rows = {row.fee_type: row for row in db.query(FeeRatio).filter(FeeRatio.fund_code == '000001').all()}
    assert float(rows['management'].rate) == 0.005
    assert float(rows['custody'].rate) == 0.001
    assert float(rows['sales_service'].rate) == 0.0
    assert rows['management'].purchase_rule_id is None
    assert rows['management'].redeem_rule_id is None


def test_apply_operating_fees_missing_or_invalid_does_not_write_zero(db):
    _seed_fund(db)
    outcomes = fund_fee_sync.apply_operating_fees(
        db,
        '000001',
        {'management_fee': '0.50%（每年）', 'custody_fee': '', 'sales_service_fee': None},
    )
    db.commit()
    assert outcomes == {'management': 'inserted'}
    rows = db.query(FeeRatio).filter(FeeRatio.fund_code == '000001').all()
    assert [row.fee_type for row in rows] == ['management']
    assert float(rows[0].rate) == 0.005


def test_apply_operating_fees_is_upsert(db):
    _seed_fund(db)
    fund_fee_sync.apply_operating_fees(db, '000001', {'management_fee': 0.5})
    outcome = fund_fee_sync.apply_operating_fees(db, '000001', {'management_fee': 0.3})
    db.commit()
    assert outcome == {'management': 'updated'}
    rows = db.query(FeeRatio).filter(FeeRatio.fund_code == '000001', FeeRatio.fee_type == 'management').all()
    assert len(rows) == 1
    assert float(rows[0].rate) == 0.003


def test_update_fund_fees_writes_purchase_redeem_and_operating(db):
    _seed_fund(db)
    outcome = fund_fee_sync.update_fund_fees(
        db,
        '000001',
        {
            'purchase_rate': 1.5,
            'redemption_schedule': [
                {'start_day': 0, 'end_day': 7, 'rate': 1.5},
                {'start_day': 7, 'end_day': None, 'rate': 0.0},
            ],
            'management_fee': 0.5,
            'custody_fee': 0.1,
            'sales_service_fee': 0.4,
        },
    )
    db.commit()
    assert outcome == 'ok'
    by_type = {}
    for row in db.query(FeeRatio).filter(FeeRatio.fund_code == '000001').all():
        by_type.setdefault(row.fee_type, []).append(float(row.rate))
    assert by_type['purchase'] == [0.015]
    assert sorted(by_type['redeem']) == [0.0, 0.015]
    assert by_type['management'] == [0.005]
    assert by_type['custody'] == [0.001]
    assert by_type['sales_service'] == [0.004]


def test_sync_fund_fees_includes_operating_fees(db):
    _seed_fund(db)
    adapter = MagicMock()
    adapter.fetch_fund_fee.return_value = {
        'purchase_rate': 1.5,
        'redemption_schedule': [{'start_day': 0, 'end_day': 7, 'rate': 1.5}],
        'management_fee': 0.5,
        'custody_fee': 0.1,
        'sales_service_fee': 0.0,
    }
    with patch('app.services.fund.fund_service.XalphaAdapter', return_value=adapter):
        assert FundService.sync_fund_fees(db, '000001') is True
    rows = db.query(FeeRatio).filter(FeeRatio.fund_code == '000001').all()
    types = {row.fee_type for row in rows}
    assert {'purchase', 'redeem', 'management', 'custody', 'sales_service'} <= types
