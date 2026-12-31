# -*- coding: utf-8 -*-
"""导入回放不该被「申报单位」挡住（2026-11-30 真机，D140）。

用户一次导入 9 行全被拒，全是**合法成交**：

- 场内 LOF 申购 79 / 80 / 82 / 83 / 85 份（份额 = 申购金额 ÷ 净值，本就不按手）；
- 科创板 590 股（200 股起、步长 1，不是 100 的整数倍）；
- 转托管转入 1591 股（划转没有申报规则，碎股也正常）。

整手 / 起买是**申报**规则，券商在成交那一刻已经执行过；落库再判一次只会把历史
挡在门外。卖出侧早就这么做（``position_sell_import`` 恒传 ``skip_lot_check=True``），
本组用例把买入侧的同一条口径钉住。
"""

from datetime import date
from decimal import Decimal

from app.domains.ledgers.models import Ledger
from app.domains.positions.models import Position
from app.services.common.import_records import StandardTransactionRecord
from app.services.importer.orchestrator import ImportOrchestrator


def _ledger(db) -> Ledger:
    ledger = Ledger(name='证券账户A', ledger_type='stock', family_id=1)
    db.add(ledger)
    db.commit()
    return ledger


def _record(ledger, **kwargs) -> StandardTransactionRecord:
    base = dict(
        confirm_date=date(2026, 11, 30),
        account_name='证券账户A',
        ledger_id=ledger.id,
        business_type='buy',
    )
    base.update(kwargs)
    return StandardTransactionRecord(**base)


def test_import_accepts_odd_lot_lof_subscription(db):
    """场内 LOF 申购 79 份（79 × 1.26 = 99.54）：份额由金额÷净值决定，不是整手。"""
    ledger = _ledger(db)
    result = ImportOrchestrator(db, family_id=1).commit(
        [
            _record(
                ledger,
                asset_type='etf',
                symbol='SH501018',
                name='南方原油',
                amount=Decimal('99.54'),
                shares=Decimal('79'),
                nav=Decimal('1.26'),
            )
        ]
    )

    assert result['errors'] == []
    assert result['imported'] == 1
    position = db.query(Position).filter_by(symbol='SH501018', family_id=1).one()
    # 份额落库按「万分之一份」存（79 → 790000），与全库口径一致
    assert position.quantity == Decimal('790000')


def test_import_accepts_star_market_quantity_below_100_step(db):
    """科创板 590 股：200 股起、步长 1 股，(590-200) % 100 != 0 但完全合法。"""
    ledger = _ledger(db)
    result = ImportOrchestrator(db, family_id=1).commit(
        [
            _record(
                ledger,
                asset_type='stock',
                symbol='SH688223',
                name='晶科能源',
                amount=Decimal('3422'),
                shares=Decimal('590'),
                nav=Decimal('5.80'),
            )
        ]
    )

    assert result['errors'] == []
    assert result['imported'] == 1


def test_import_accepts_odd_share_transfer_in(db):
    """转托管转入 1591 股（业务类型 deposit）：划转没有申报单位。"""
    ledger = _ledger(db)
    result = ImportOrchestrator(db, family_id=1).commit(
        [
            _record(
                ledger,
                asset_type='stock',
                symbol='SH603327',
                name='福蓉科技',
                business_type='deposit',
                amount=Decimal('0'),
                shares=Decimal('1591'),
                nav=Decimal('8.17'),
            )
        ]
    )

    assert result['errors'] == []
    assert result['imported'] == 1


def test_import_still_rejects_subscription_code(db):
    """申购码不是可上市证券：跳过整手之后这条判断仍要生效，否则会落成 730xxx 持仓。"""
    ledger = _ledger(db)
    result = ImportOrchestrator(db, family_id=1).commit(
        [
            _record(
                ledger,
                asset_type='stock',
                symbol='SZ072998',
                name='转债中签',
                amount=Decimal('1000'),
                shares=Decimal('10'),
                nav=Decimal('100'),
            )
        ]
    )

    assert result['imported'] == 0
    assert len(result['errors']) == 1
    assert '申购码' in result['errors'][0]['error']
