# -*- coding: utf-8 -*-
# Author : imoyao
# Date : 2026/6/3 23:21
# File : test_orchestrator.py
# tests/services/importer/test_orchestrator.py
import json
from datetime import date, datetime
from decimal import Decimal

import pytest

from app.core.exceptions import SBException
from app.core.money import Money
from app.domains.funds.models import DailyWorth
from app.domains.ledgers.models import Ledger
from app.domains.positions.models import Position
from app.domains.transactions.models import Transaction
from app.services.common.import_records import StandardTransactionRecord, compute_record_hash
from app.services.importer.orchestrator import ImportOrchestrator
from app.services.position.position_service import PositionService


def test_validate_file_type_rejects_fund_in_stock_account():
    orch = ImportOrchestrator.__new__(ImportOrchestrator)  # 不需要 db session
    records = [
        StandardTransactionRecord(
            confirm_date=date.today(),
            asset_type='fund',
            symbol='014330',
            name='国联优势产业混合C',
            business_type='buy',
            amount=Decimal('10.0'),
            account_name='我的基金账户',
            source='standard_fund',
        ),
        StandardTransactionRecord(
            confirm_date=date.today(),
            asset_type='fund',
            symbol='016600',
            name='万家品质生活混合C',
            business_type='buy',
            amount=Decimal('10.89'),
            account_name='我的基金账户',
            source='standard_fund',
        ),
    ]
    with pytest.raises(SBException, match='多数记录为基金代码'):
        orch.validate_file_type(records, expected_source='standard_stock')


def test_validate_file_type_accepts_stock_in_stock_account():
    orch = ImportOrchestrator.__new__(ImportOrchestrator)
    records = [
        StandardTransactionRecord(
            confirm_date=date.today(),
            asset_type='stock',
            symbol='SH600519',
            name='贵州茅台',
            business_type='buy',
            amount=Decimal('165000.0'),
            account_name='我的股票账户',
            source='standard_stock',
        ),
    ]
    orch.validate_file_type(records, expected_source='standard_stock')  # 不应抛出异常


# ── B1–B5 修复回归（2026-08-17） ──


def test_commit_split_records_orphan_when_no_position(db):
    """P2-2：导入送股无关联持仓时记孤儿流水（份额计入、价格/金额为零），不阻断导入。

    #2875：record 必须带 ledger_id——缺账本的行现在会被写入守卫拦截进 commit_errors，
    不再静默落成「不进任何账本」的脏行。写入汇点还会校验引用，故补建真实账本。
    """
    db.add(Ledger(id=1, name='测试账户', ledger_type='fund', family_id=1))
    db.commit()
    orch = ImportOrchestrator(db, family_id=1)
    record = StandardTransactionRecord(
        confirm_date=date(2026, 8, 1),
        asset_type='stock',
        symbol='SH600001',
        name='测试转股',
        business_type='split',
        amount=Decimal('0'),
        account_name='测试账户',
        shares=Decimal('100'),
        nav=Decimal('10.5'),
        ledger_id=1,
    )
    result = orch.commit([record])
    assert result['imported'] == 1
    assert result['orphan_count'] == 1
    txn = db.query(Transaction).filter_by(txn_type='split').first()
    assert txn is not None
    assert txn.entry_status == 'orphan'
    assert txn.ledger_id == 1
    assert txn.price == 0
    assert txn.quantity == Money.shares_to_min_unit(100)


def test_commit_split_associates_existing_position(db):
    """P2-2：导入送股有关联持仓时计入份额、均价被零成本份额稀释。"""
    db.add(Ledger(id=1, name='测试账户', ledger_type='fund', family_id=1))
    db.commit()
    PositionService.process_buy_or_deposit(
        db,
        {
            'symbol': 'SH600001',
            'name': '测试转股',
            'asset_type': 'stock',
            'quantity': 100,
            'avg_price': 10,
            'ledger_id': 1,
            'account_name': '测试账户',
            'family_id': 1,
            'trade_date': datetime(2026, 7, 1),
            'confirm_date': date(2026, 7, 1),
        },
    )
    orch = ImportOrchestrator(db, family_id=1)
    record = StandardTransactionRecord(
        confirm_date=date(2026, 8, 1),
        asset_type='stock',
        symbol='SH600001',
        name='测试转股',
        business_type='split',
        amount=Decimal('0'),
        account_name='测试账户',
        shares=Decimal('100'),
        nav=Decimal('10.5'),
        ledger_id=1,
    )
    result = orch.commit([record])
    assert result['imported'] == 1
    assert result['orphan_count'] == 0
    pos = db.query(Position).filter_by(symbol='SH600001', account_name='测试账户', family_id=1).first()
    assert pos.quantity == Money.shares_to_min_unit(200)
    txn = db.query(Transaction).filter_by(txn_type='split', position_id=pos.id).first()
    assert txn is not None
    assert txn.entry_status == 'success'


def test_commit_from_preview_passes_net_amount(db):
    """B2 修复：commit_from_preview 透传 net_amount（净发生金额），现金类行按净额入账。"""
    ledger = Ledger(name='银行卡', ledger_type='bank', family_id=1)
    db.add(ledger)
    db.commit()

    orch = ImportOrchestrator(db, family_id=1)
    row = {
        'symbol': '000001',
        'name': '货币基金',
        'type': 'money_fund',
        'op_type': 'deposit',
        'amount': 100.0,
        'quantity': None,
        'price': None,
        'fee': 0.0,
        'trade_date': '2026-08-01',
        'account_name': '',
        'ledger_id': ledger.id,
        'contract_id': 'TXN001',
        'net_amount': 88.5,
        'source': 'ths_stock',
        'import_hash': 'h1',
    }
    result = orch.commit_from_preview([row])
    assert result['imported'] == 1
    txn = db.query(Transaction).filter_by(import_hash='h1').first()
    assert txn is not None
    assert txn.amount == Money.yuan_to_cents(88.5)


def test_commit_from_preview_carries_fee_breakdown(db):
    """#2137：预览行回传四类费用 → 落库到 transactions 拆分四列（分）。"""
    ledger = Ledger(name='证券账户', ledger_type='stock', family_id=1)
    db.add(ledger)
    db.commit()

    orch = ImportOrchestrator(db, family_id=1)
    row = {
        'symbol': 'SH600519',
        'name': '贵州茅台',
        'type': 'stock',
        'op_type': 'buy',
        'amount': 165015.0,
        'quantity': 100,
        'price': 1650.0,
        'fee': 15.0,
        # #2137 费用拆分（元）：预览行原样回传的键
        'fee_commission': 5.0,
        'fee_stamp_duty': 8.5,
        'fee_transfer_fee': 1.0,
        'fee_other': 0.5,
        'trade_date': '2026-08-01',
        'account_name': '证券账户',
        'ledger_id': ledger.id,
        'contract_id': 'TXN-FEE-BD',
        'source': 'ths_stock',
        'import_hash': 'h-fee-breakdown',
    }
    result = orch.commit_from_preview([row])
    assert result['imported'] == 1
    txn = db.query(Transaction).filter_by(import_hash='h-fee-breakdown').first()
    assert txn is not None
    assert txn.fee == Money.yuan_to_cents(15.0)
    assert (txn.commission, txn.stamp_duty, txn.transfer_fee, txn.other_fee) == (
        Money.yuan_to_cents(5.0),
        Money.yuan_to_cents(8.5),
        Money.yuan_to_cents(1.0),
        Money.yuan_to_cents(0.5),
    )


def test_commit_from_preview_without_breakdown_stays_unsplit(db):
    """#2137：预览行不带拆分键（存量前端/未拆分来源）→ 四列留 NULL。"""
    ledger = Ledger(name='证券账户', ledger_type='stock', family_id=1)
    db.add(ledger)
    db.commit()

    orch = ImportOrchestrator(db, family_id=1)
    row = {
        'symbol': 'SH600519',
        'name': '贵州茅台',
        'type': 'stock',
        'op_type': 'buy',
        'amount': 165015.0,
        'quantity': 100,
        'price': 1650.0,
        'fee': 15.0,
        'trade_date': '2026-08-01',
        'account_name': '证券账户',
        'ledger_id': ledger.id,
        'contract_id': 'TXN-NO-BD',
        'source': 'ths_stock',
        'import_hash': 'h-no-breakdown',
    }
    result = orch.commit_from_preview([row])
    assert result['imported'] == 1
    txn = db.query(Transaction).filter_by(import_hash='h-no-breakdown').first()
    assert txn is not None
    assert txn.fee == Money.yuan_to_cents(15.0)
    assert txn.commission is None
    assert txn.stamp_duty is None
    assert txn.transfer_fee is None
    assert txn.other_fee is None


def test_commit_from_preview_lands_nav_provenance_extra(db):
    """#3565：预览行带 nav_basis/nav_source → 落库 extra JSON 存净值溯源。

    容差提精度落库的是反推修正值（0.9316），extra 里必须保留被覆盖前的
    源列 2 位原值（0.93），用户核对时才看得到「这笔净值原来是多少」。
    """
    ledger = Ledger(name='天天基金', ledger_type='fund', family_id=1)
    db.add(ledger)
    db.commit()

    orch = ImportOrchestrator(db, family_id=1)
    row = {
        'symbol': '014330',
        'name': '国联优势产业混合C',
        'type': 'fund',
        'op_type': 'buy',
        'amount': 40.88,
        'quantity': 43.88,
        'price': 0.9316,
        'fee': 0.0,
        'trade_date': '2026-08-01',
        'account_name': '天天基金',
        'ledger_id': ledger.id,
        'contract_id': 'TXN-NAV-PROV',
        # #3565 净值溯源：parse 阶段容差提精度后随预览行回传的两个键
        'nav_basis': 'implied',
        'nav_source': 0.93,
        'source': 'standard_fund',
        'import_hash': 'h-nav-prov',
    }
    result = orch.commit_from_preview([row])
    assert result['imported'] == 1
    txn = db.query(Transaction).filter_by(import_hash='h-nav-prov').first()
    assert txn is not None
    assert txn.extra is not None
    extra = json.loads(txn.extra)
    assert extra['nav_basis'] == 'implied'
    assert float(Decimal(extra['nav_source'])) == pytest.approx(0.93, abs=1e-6)


def test_commit_from_preview_without_nav_keys_lands_no_extra(db):
    """#3565：预览行不带溯源键（存量前端）→ extra 不落净值溯源字段。"""
    ledger = Ledger(name='天天基金', ledger_type='fund', family_id=1)
    db.add(ledger)
    db.commit()

    orch = ImportOrchestrator(db, family_id=1)
    row = {
        'symbol': '014330',
        'name': '国联优势产业混合C',
        'type': 'fund',
        'op_type': 'buy',
        'amount': 40.88,
        'quantity': 43.88,
        'price': 0.9316,
        'fee': 0.0,
        'trade_date': '2026-08-01',
        'account_name': '天天基金',
        'ledger_id': ledger.id,
        'contract_id': 'TXN-NAV-NO-PROV',
        'source': 'standard_fund',
        'import_hash': 'h-nav-no-prov',
    }
    result = orch.commit_from_preview([row])
    assert result['imported'] == 1
    txn = db.query(Transaction).filter_by(import_hash='h-nav-no-prov').first()
    assert txn is not None
    assert not txn.extra or 'nav_basis' not in json.loads(txn.extra)


def test_commit_cash_missing_ledger_counts_skipped(db):
    """B4 修复：现金管理产品缺 ledger_id 跳过时计入 skipped（原漏计数）。"""
    orch = ImportOrchestrator(db, family_id=1)
    row = {
        'symbol': '000001',
        'name': '货币基金',
        'type': 'money_fund',
        'op_type': 'deposit',
        'amount': 100.0,
        'quantity': None,
        'price': None,
        'fee': 0.0,
        'trade_date': '2026-08-01',
        'account_name': '',
        'ledger_id': None,
        'contract_id': 'TXN002',
        'net_amount': 88.5,
        'source': 'ths_stock',
        'import_hash': 'h2',
    }
    result = orch.commit_from_preview([row])
    assert result['imported'] == 0
    assert result['skipped'] == 1


def test_commit_from_preview_none_amount_safe(db):
    """B5 修复：amount/quantity/price/fee 为 None 时不抛 Decimal 异常，走业务校验。"""
    orch = ImportOrchestrator(db, family_id=1)
    row = {
        'symbol': 'SH600519',
        'name': '贵州茅台',
        'type': 'stock',
        'op_type': 'buy',
        'amount': None,
        'quantity': None,
        'price': None,
        'fee': None,
        'trade_date': '2026-08-01',
        'account_name': '测试账户',
        'ledger_id': None,
        'contract_id': 'TXN003',
        'source': 'ths_stock',
        'import_hash': 'h3',
    }
    result = orch.commit_from_preview([row])
    # 不崩溃；因缺数量被业务校验拦下计入 errors
    assert result['imported'] == 0
    assert result['errors'] != []


# ── B3 修复回归 + 份额精度（2026-08-17） ──


def test_commit_savepoint_rolls_back_partial_write(db, monkeypatch):
    """B3 修复：单条记录中途抛错 → savepoint 回滚部分写入，后续记录正常导入。"""
    ledger = Ledger(name='证券账户A', ledger_type='stock', family_id=1)
    db.add(ledger)
    db.commit()

    orig = PositionService.process_buy_or_deposit

    def boom(db, data):
        if data['symbol'] == 'SH600001':
            # 模拟中途写入后抛错（已 add + flush 的持仓应随 savepoint 回滚）
            pos = Position(
                symbol=data['symbol'],
                name=data.get('name', ''),
                ledger_id=data.get('ledger_id'),
                family_id=data.get('family_id', 1),
                quantity=Money.shares_to_min_unit(100),
                avg_price=Money.yuan_to_price_units(10),
                current_price=Money.yuan_to_price_units(10),
            )
            db.add(pos)
            db.flush()
            raise ValueError('模拟中途异常')
        return orig(db, data)

    monkeypatch.setattr(PositionService, 'process_buy_or_deposit', boom)

    orch = ImportOrchestrator(db, family_id=1)
    bad = StandardTransactionRecord(
        confirm_date=date(2026, 8, 1),
        asset_type='stock',
        symbol='SH600001',
        name='失败标的',
        business_type='buy',
        amount=Decimal('1000'),
        account_name='证券账户A',
        ledger_id=ledger.id,
        shares=Decimal('100'),
        nav=Decimal('10'),
    )
    good = StandardTransactionRecord(
        confirm_date=date(2026, 8, 1),
        asset_type='stock',
        symbol='SH600002',
        name='正常标的',
        business_type='buy',
        amount=Decimal('2000'),
        account_name='证券账户A',
        ledger_id=ledger.id,
        shares=Decimal('200'),
        nav=Decimal('10'),
    )
    result = orch.commit([bad, good])
    assert result['imported'] == 1
    assert len(result['errors']) == 1
    assert result['errors'][0]['symbol'] == 'SH600001'
    # 失败条的部分写入已回滚，不残留
    assert db.query(Position).filter_by(symbol='SH600001', family_id=1).first() is None
    # 后续记录正常导入
    assert db.query(Position).filter_by(symbol='SH600002', family_id=1).first() is not None


def test_commit_failed_record_does_not_break_batch(db):
    """B3 修复：业务校验失败记录计入 errors，同批后续记录正常导入。

    触发条件 2026-11-30 由「碎股买入（一手起买）」换成「申购码」：导入是回放已成交
    的历史，整手不再校验（D140），碎股买入现在是**合法**的；申购码（72xxxx / 73xxxx）
    不是可上市证券，仍是导入必须拒绝的业务错误，意图不变。
    """
    ledger = Ledger(name='证券账户A', ledger_type='stock', family_id=1)
    db.add(ledger)
    db.commit()

    orch = ImportOrchestrator(db, family_id=1)
    bad = StandardTransactionRecord(
        confirm_date=date(2026, 8, 1),
        asset_type='stock',
        symbol='SZ072998',
        name='转债中签',
        business_type='buy',
        amount=Decimal('1000'),
        account_name='证券账户A',
        ledger_id=ledger.id,
        shares=Decimal('10'),  # 申购码，不可上市交易
        nav=Decimal('100'),
    )
    good = StandardTransactionRecord(
        confirm_date=date(2026, 8, 1),
        asset_type='stock',
        symbol='SH600002',
        name='正常买入',
        business_type='buy',
        amount=Decimal('2000'),
        account_name='证券账户A',
        ledger_id=ledger.id,
        shares=Decimal('200'),
        nav=Decimal('10'),
    )
    result = orch.commit([bad, good])
    assert result['imported'] == 1
    assert len(result['errors']) == 1
    assert '申购码' in result['errors'][0]['error']
    assert db.query(Position).filter_by(symbol='SH600002', family_id=1).first() is not None


def test_commit_cash_follows_target_ledger_cross_import(db):
    """#1067 修复：跨账本重导含现金/货基交割单时，现金行应跟随目标账本，
    而非被强制塞进全局 bank 账本（否则会在 (bank, import_hash) 上撞车静默失败）。
    同一份货基行用相同 import_hash 导入两个不同账本，应各自成功、互不冲突。"""
    ledger_a = Ledger(name='证券账户A', ledger_type='stock', family_id=1)
    ledger_b = Ledger(name='证券账户B', ledger_type='stock', family_id=1)
    db.add_all([ledger_a, ledger_b])
    db.commit()

    orch = ImportOrchestrator(db, family_id=1)
    # 第一遍导入到 ledger_a（含货基行，import_hash 相同）
    row_a = {
        'symbol': '000001',
        'name': '货币基金',
        'type': 'money_fund',
        'op_type': 'deposit',
        'amount': 100.0,
        'quantity': None,
        'price': None,
        'fee': 0.0,
        'trade_date': '2026-08-01',
        'account_name': '',
        'ledger_id': ledger_a.id,
        'contract_id': 'TXN-X',
        'net_amount': 88.5,
        'source': 'ths_stock',
        'import_hash': 'same-hash',
    }
    res_a = orch.commit_from_preview([row_a])
    assert res_a['imported'] == 1

    # 第二遍跨账本重导到 ledger_b（相同 import_hash 模拟同一份交割单）
    row_b = dict(row_a)
    row_b['ledger_id'] = ledger_b.id
    res_b = orch.commit_from_preview([row_b])
    assert res_b['imported'] == 1

    # 两条货基交易分别归属各自账本，不撞
    txns = db.query(Transaction).filter_by(import_hash='same-hash').all()
    assert len(txns) == 2
    ledger_ids = {t.ledger_id for t in txns}
    assert ledger_ids == {ledger_a.id, ledger_b.id}
    # 没有现金行落到 bank 账本
    assert not any(t.ledger_id is None for t in txns)


def test_commit_cash_stays_in_target_ledger_even_when_bank_linked(db):
    """#1137 修正：目标账本已绑定现金账户（linked_cash_ledger_id 指向 bank）时，
    货基/现金回款仍应「留在投资账本本身」，不再被搬到绑定的 bank 账本——
    银证转账是用户显式操作，系统不代劳（自动搬账等价于凭空生成一笔银证转账）。"""
    bank = Ledger(name='招行卡', ledger_type='bank', family_id=1)
    stock = Ledger(name='证券账户', ledger_type='stock', family_id=1)
    db.add_all([bank, stock])
    db.flush()  # 先落库拿 id：未 flush 时 bank.id 为 None，绑定会被写成 NULL（存量 bug，2026-08-24 修复）
    stock.linked_cash_ledger_id = bank.id  # 绑定现金账户
    db.commit()

    orch = ImportOrchestrator(db, family_id=1)
    row = {
        'symbol': '000001',
        'name': '货币基金',
        'type': 'money_fund',
        'op_type': 'deposit',
        'amount': 100.0,
        'quantity': None,
        'price': None,
        'fee': 0.0,
        'trade_date': '2026-08-01',
        'account_name': '',
        'ledger_id': stock.id,  # 目标账本是证券账户（未直接选 bank）
        'contract_id': 'TXN-Y',
        'net_amount': 88.5,
        'source': 'ths_stock',
        'import_hash': 'h-bound-bank',
    }
    res = orch.commit_from_preview([row])
    assert res['imported'] == 1
    txn = db.query(Transaction).filter_by(import_hash='h-bound-bank').first()
    assert txn is not None
    # 回款留在投资账本，不落绑定的 bank（不再隐式银证转账）
    assert txn.ledger_id == stock.id
    assert txn.ledger_id != bank.id
    assert txn.account_name == '证券账户'


def test_money_fund_row_and_explicit_transfer_are_independent(db):
    """#1137 回归：同批次内货基回款行与显式银证转账行互不干扰——
    货基行留在投资账本，转账行仍按 #1010 在 bank 生成反向流水。"""
    bank, stock = _make_linked_pair(db)

    orch = ImportOrchestrator(db, family_id=1)
    money_fund_row = {
        'symbol': '000001',
        'name': '货币基金',
        'type': 'money_fund',
        'op_type': 'deposit',
        'amount': 100.0,
        'quantity': None,
        'price': None,
        'fee': 0.0,
        'trade_date': '2026-08-01',
        'account_name': '',
        'ledger_id': stock.id,
        'contract_id': 'TXN-MF',
        'net_amount': 88.5,
        'source': 'ths_stock',
        'import_hash': 'mf-hash',
    }
    transfer_row = _make_transfer_row(ledger_id=stock.id, import_hash='transfer-hash-indep')
    res = orch.commit_from_preview([money_fund_row, transfer_row])

    # 货基行走投资分支；转账行走 #1010 闭环
    assert res['imported'] == 1
    assert res['cash_transfers_created'] == 1

    mf_txn = db.query(Transaction).filter_by(import_hash='mf-hash').first()
    assert mf_txn is not None
    assert mf_txn.ledger_id == stock.id  # 不被搬到 bank

    transfer_txn = db.query(Transaction).filter_by(import_hash='transfer-hash-indep').first()
    assert transfer_txn is not None
    assert transfer_txn.ledger_id == bank.id  # #1010 闭环仍然生效
    assert transfer_txn.txn_type == 'withdraw'  # 方向反转


def test_fill_missing_nav_and_shares_4_decimal_precision(db):
    """份额精度修复：预估份额保留 4 位小数（与 min_unit 对齐），不再截断到 2 位。

    净值来源改为 seed 一条 daily_worth（成交净值在确认日之前），不再 mock
    FundService —— 取数口径已收到 importer/nav_fill，mock 具体函数会让用例
    与实现细节耦合（旧 mock 在新口径下静默失效）。
    """
    db.add(DailyWorth(fund_code='014330', date=date(2026, 7, 31), unit_nav=Decimal('1.2345')))
    db.commit()
    orch = ImportOrchestrator(db, family_id=1)
    rec = StandardTransactionRecord(
        confirm_date=date(2026, 8, 1),
        asset_type='fund',
        symbol='014330',
        name='测试基金',
        business_type='buy',
        amount=Decimal('1000.00'),
        account_name='测试账户',
    )
    orch._fill_missing_nav_and_shares([rec])
    assert rec.is_calculated is True
    assert rec.nav == Decimal('1.2345')
    # 1000.00 / 1.2345 = 810.044552... → 4 位小数 810.0446（2 位精度会截成 810.04）
    assert rec.shares == Decimal('810.0446')


# ── #1020 / #1065 去重作用域降级回归（2026-08-23） ──


def test_dedup_scope_downgraded_to_ledger(db):
    """#1065：去重作用域从 family 级降为 ledger 级。
    - 同 ledger 重复导入仍幂等防重（skipped）；
    - 跨 ledger 导入同一 import_hash 不再被误判重复（放行跨账本重导，#1020 修复点）。
    """
    ledger_a = Ledger(name='券商A', ledger_type='stock', family_id=1)
    ledger_b = Ledger(name='券商B', ledger_type='stock', family_id=1)
    db.add_all([ledger_a, ledger_b])
    db.commit()

    orch = ImportOrchestrator(db, family_id=1)
    base_row = {
        'symbol': '000001',
        'name': '货币基金',
        'type': 'money_fund',
        'op_type': 'deposit',
        'amount': 100.0,
        'quantity': None,
        'price': None,
        'fee': 0.0,
        'trade_date': '2026-08-01',
        'account_name': '',
        'contract_id': 'TXN-HX',
        'net_amount': 88.5,
        'source': 'ths_stock',
        'import_hash': 'HX-same-hash',
    }

    # 1) ledger A 首次导入 -> imported
    r1 = orch.commit_from_preview([{**base_row, 'ledger_id': ledger_a.id}])
    assert r1['imported'] == 1

    # 2) ledger A 重复导入同 hash -> 幂等防重，skipped
    r2 = orch.commit_from_preview([{**base_row, 'ledger_id': ledger_a.id}])
    assert r2['skipped'] == 1

    # 3) ledger B 导入同 hash -> 跨账本放行，imported（#1020 修复点）
    r3 = orch.commit_from_preview([{**base_row, 'ledger_id': ledger_b.id}])
    assert r3['imported'] == 1

    # 4) 两条交易分属不同 ledger，均在库
    assert db.query(Transaction).filter_by(import_hash='HX-same-hash').count() == 2


# ── #1010 银证转账闭环（2026-08-24） ──


def _make_transfer_row(**overrides):
    """构造同花顺解析器形态的银证转账预览行（证券侧视角）。"""
    row = {
        'symbol': '__CASH__',
        'name': '银行转证券',
        'type': 'cash',
        'op_type': 'deposit',
        'amount': 10000.0,
        'quantity': 0,
        'price': 0,
        'fee': 0.0,
        'trade_date': '2026-08-20',
        'account_name': '',
        'net_amount': 10000.0,
        'source': 'ths_stock',
        'import_hash': 'transfer-hash-1',
        'is_cash_transfer': True,
    }
    row.update(overrides)
    return row


def _make_linked_pair(db, stock_name='华泰证券', bank_name='招行卡'):
    """创建「证券账本 + 绑定现金账本」对。

    注意：必须先 flush 拿到 bank.id 再绑定——未落库前 bank.id 为 None，
    直接赋值会把 linked_cash_ledger_id 写成 NULL（B6 测曾因此静默失效）。
    """
    bank = Ledger(name=bank_name, ledger_type='bank', family_id=1)
    stock = Ledger(name=stock_name, ledger_type='stock', family_id=1)
    db.add_all([bank, stock])
    db.flush()
    stock.linked_cash_ledger_id = bank.id
    db.commit()
    return bank, stock


def test_cash_transfer_deposit_generates_inverted_bank_withdraw(db):
    """#1010：已关联现金账户时，证券侧「银行转证券」(deposit) 应在 bank 生成反向 withdraw。"""
    bank, stock = _make_linked_pair(db)

    orch = ImportOrchestrator(db, family_id=1)
    res = orch.commit_from_preview([_make_transfer_row(ledger_id=stock.id)])

    assert res['imported'] == 0  # 转账不计入投资 imported 口径
    assert res['skipped'] == 0
    assert res['cash_transfers_created'] == 1
    txn = db.query(Transaction).filter_by(import_hash='transfer-hash-1').first()
    assert txn is not None
    assert txn.txn_type == 'withdraw'  # 方向反转：银行侧取出
    assert txn.ledger_id == bank.id
    assert txn.asset_type == 'cash'
    assert txn.amount == Money.yuan_to_cents(10000.0)  # 整数分
    assert txn.account_name == '招行卡'


def test_cash_transfer_withdraw_generates_bank_deposit(db):
    """#1010：证券侧「证券转银行」(withdraw) 应在 bank 生成反向 deposit。"""
    bank, stock = _make_linked_pair(db)

    orch = ImportOrchestrator(db, family_id=1)
    res = orch.commit_from_preview(
        [
            _make_transfer_row(
                ledger_id=stock.id,
                op_type='withdraw',
                name='证券转银行',
                net_amount=-5000.5,
                amount=5000.5,
                import_hash='transfer-hash-2',
            )
        ]
    )

    assert res['cash_transfers_created'] == 1
    txn = db.query(Transaction).filter_by(import_hash='transfer-hash-2').first()
    assert txn is not None
    assert txn.txn_type == 'deposit'
    assert txn.amount == Money.yuan_to_cents(5000.5)  # 净额绝对值，负号只表达方向


def test_cash_transfer_without_linked_ledger_keeps_skipped(db):
    """#1010：未关联现金账户时维持旧行为——转账行计入 skipped，不产生任何流水。"""
    stock = Ledger(name='华泰证券', ledger_type='stock', family_id=1)
    db.add(stock)
    db.commit()

    orch = ImportOrchestrator(db, family_id=1)
    res = orch.commit_from_preview([_make_transfer_row(ledger_id=stock.id)])

    assert res['imported'] == 0
    assert res['skipped'] == 1
    assert res['cash_transfers_created'] == 0
    assert db.query(Transaction).filter_by(import_hash='transfer-hash-1').count() == 0


def test_cash_transfer_non_bank_link_treated_as_unlinked(db):
    """#1010：绑定目标非 bank 类型视为未有效绑定，转账行跳过（与 #1067 口径一致）。"""
    fund_ledger = Ledger(name='蚂蚁基金', ledger_type='fund', family_id=1)
    stock = Ledger(name='华泰证券', ledger_type='stock', family_id=1)
    stock.linked_cash_ledger_id = fund_ledger.id  # 非法绑定：指向非 bank
    db.add_all([fund_ledger, stock])
    db.commit()

    orch = ImportOrchestrator(db, family_id=1)
    res = orch.commit_from_preview([_make_transfer_row(ledger_id=stock.id)])

    assert res['skipped'] == 1
    assert res['cash_transfers_created'] == 0
    assert db.query(Transaction).filter_by(import_hash='transfer-hash-1').count() == 0


def test_cash_transfer_reimport_deduped_by_ledger_and_hash(db):
    """#1010：同一份交割单重导，现金侧记录按 (现金账本, import_hash) 幂等防重。"""
    bank, stock = _make_linked_pair(db)

    orch = ImportOrchestrator(db, family_id=1)
    r1 = orch.commit_from_preview([_make_transfer_row(ledger_id=stock.id)])
    r2 = orch.commit_from_preview([_make_transfer_row(ledger_id=stock.id)])

    assert r1['cash_transfers_created'] == 1
    assert r2['cash_transfers_created'] == 0
    assert r2['skipped'] == 1  # 重导计入 skipped，不翻倍
    assert db.query(Transaction).filter_by(import_hash='transfer-hash-1').count() == 1


def test_mixed_rows_transfer_and_invest_counted_separately(db):
    """#1010：转账与投资交易混排时各自独立计数，互不污染对方口径。"""
    bank, stock = _make_linked_pair(db)

    orch = ImportOrchestrator(db, family_id=1)
    invest_row = {
        'symbol': '000001',
        'name': '货币基金',
        'type': 'money_fund',
        'op_type': 'deposit',
        'amount': 100.0,
        'quantity': None,
        'price': None,
        'fee': 0.0,
        'trade_date': '2026-08-01',
        'account_name': '',
        'ledger_id': stock.id,
        'contract_id': 'TXN-MIX',
        'net_amount': 88.5,
        'source': 'ths_stock',
        'import_hash': 'mix-hash',
    }
    res = orch.commit_from_preview([invest_row, _make_transfer_row(ledger_id=stock.id)])

    assert res['imported'] == 1  # 仅投资交易
    assert res['cash_transfers_created'] == 1  # 仅转账
    assert res['skipped'] == 0


# ── #1882 疑似重复·勾选保留（决策 (a) 真插入，2026-10-06） ──


def _make_keep_row(**overrides):
    """构造 #1882 保留用例的投资交易预览行（货基行形态，与 #1065 去重用例同构）。"""
    row = {
        'symbol': '000001',
        'name': '货币基金',
        'type': 'money_fund',
        'op_type': 'deposit',
        'amount': 100.0,
        'quantity': None,
        'price': None,
        'fee': 0.0,
        'trade_date': '2026-08-01',
        'account_name': '',
        'contract_id': 'TXN-KEEP',
        'net_amount': 88.5,
        'source': 'ths_stock',
        'import_hash': 'keep-hash-1',
    }
    row.update(overrides)
    return row


def _make_ledger(db):
    ledger = Ledger(name='证券账户', ledger_type='stock', family_id=1)
    db.add(ledger)
    db.commit()
    return ledger


def test_keep_duplicate_row_imported_with_hash_suffix(db):
    """#1882 决策 (a)：勾选保留的疑似重复行真插入——原件保留、保留行以 :keep 后缀入库。"""
    ledger = _make_ledger(db)
    orch = ImportOrchestrator(db, family_id=1)

    # 首次导入：正常入库，回执两个保留计数键恒为 0（契约恒定，含无投资行批次）
    row = _make_keep_row(ledger_id=ledger.id)
    r1 = orch.commit_from_preview([row])
    assert r1['imported'] == 1
    assert r1['kept_duplicates'] == 0
    assert r1['kept_duplicates_blocked'] == 0

    # 同一行再提交：预览口径标 is_duplicate，用户勾选保留（keep_duplicate）
    dup = {**row, 'is_duplicate': True, 'keep_duplicate': True}
    r2 = orch.commit_from_preview([dup])
    assert r2['imported'] == 1
    assert r2['kept_duplicates'] == 1
    assert r2['kept_duplicates_blocked'] == 0
    assert r2['skipped'] == 0  # 不存在「前端放、后端拦」的静默丢弃

    # 库内两份：原件原 hash + 保留行 :keep 后缀（绕开复合唯一约束）
    assert db.query(Transaction).filter_by(import_hash='keep-hash-1', ledger_id=ledger.id).count() == 1
    assert db.query(Transaction).filter_by(import_hash='keep-hash-1:keep', ledger_id=ledger.id).count() == 1


def test_keep_duplicate_rerun_is_idempotent(db):
    """#1882：同一保留行再次导入 → 命中已存在的 suffixed hash，规则拦截计数、不叠第三份。"""
    ledger = _make_ledger(db)
    orch = ImportOrchestrator(db, family_id=1)

    row = _make_keep_row(ledger_id=ledger.id)
    orch.commit_from_preview([row])  # 原件入库
    dup = {**row, 'is_duplicate': True, 'keep_duplicate': True}
    r2 = orch.commit_from_preview([dup])  # 首次保留
    assert r2['kept_duplicates'] == 1

    r3 = orch.commit_from_preview([dict(dup)])  # 再次保留 → 幂等拦截
    assert r3['imported'] == 0
    assert r3['kept_duplicates'] == 0
    assert r3['kept_duplicates_blocked'] == 1
    assert r3['skipped'] == 0
    assert db.query(Transaction).filter_by(ledger_id=ledger.id).count() == 2


def test_duplicate_without_keep_still_filtered(db):
    """#1882 回归：未勾选保留（无 keep_duplicate）的疑似重复行维持过滤语义，不入库。"""
    ledger = _make_ledger(db)
    orch = ImportOrchestrator(db, family_id=1)

    row = _make_keep_row(ledger_id=ledger.id)
    orch.commit_from_preview([row])

    dup = {**row, 'is_duplicate': True}  # 仅标重复、未勾选保留
    r2 = orch.commit_from_preview([dup])
    assert r2['imported'] == 0
    assert r2['skipped'] == 1  # 过滤行计入 skipped，非静默
    assert r2['kept_duplicates'] == 0
    assert r2['kept_duplicates_blocked'] == 0
    assert db.query(Transaction).filter_by(ledger_id=ledger.id).count() == 1


def test_keep_duplicate_after_original_deleted_inserts_plain_hash(db):
    """#1882：原件已被删（已非重复）→ 保留行保持原 hash 正常入库，不带后缀。"""
    ledger = _make_ledger(db)
    orch = ImportOrchestrator(db, family_id=1)

    row = _make_keep_row(ledger_id=ledger.id, import_hash='keep-hash-gone')
    orch.commit_from_preview([row])

    # 原件删除后再以「勾选保留」提交：它已非重复，按原 hash 正常插回
    db.query(Transaction).filter_by(import_hash='keep-hash-gone', ledger_id=ledger.id).delete()
    db.commit()

    dup = {**row, 'is_duplicate': True, 'keep_duplicate': True}
    r2 = orch.commit_from_preview([dup])
    assert r2['imported'] == 1
    assert r2['kept_duplicates'] == 1
    assert db.query(Transaction).filter_by(import_hash='keep-hash-gone', ledger_id=ledger.id).count() == 1
    assert db.query(Transaction).filter_by(import_hash='keep-hash-gone:keep', ledger_id=ledger.id).count() == 0


# ── #2840 「现金资产」≠「资金划转」──


def test_cash_income_is_not_marked_as_cash_transfer(db):
    """利息归本是投资收益，不是银行↔证券搬钱。

    判据曾写成 `asset_type == 'cash'`，于是「利息归本」（asset_type=cash、
    business_type=dividend_cash）也被打成银证转账：前端要求先关联现金账户才可
    勾选（否则勾不上），勾上后 `_commit_cash_transfer_row` 还会在银行侧生成一笔
    反向流水——账上凭空多出一笔资金流入。
    """
    orch = ImportOrchestrator(db, family_id=1)

    interest = StandardTransactionRecord(
        confirm_date=date(2026, 11, 1),
        trade_date=date(2026, 11, 1),
        asset_type='cash',
        symbol='',
        name='利息归本',
        business_type='dividend_cash',
        amount=Decimal('0.9'),
        net_amount=Decimal('0.9'),
        account_name='',
        source='ths_stock',
        raw_op_type='利息归本',
    )
    deposit = StandardTransactionRecord(
        confirm_date=date(2026, 11, 1),
        trade_date=date(2026, 11, 1),
        asset_type='cash',
        symbol='__CASH__',
        name='银行转证券',
        business_type='deposit',
        amount=Decimal('10000'),
        net_amount=Decimal('10000'),
        account_name='',
        source='ths_stock',
        raw_op_type='银行转证券',
    )

    preview = orch._rows_from_records([interest, deposit], None, '', None, source='ths_stock')
    by_name = {r['name']: r for r in preview['rows']}

    # 同样 asset_type='cash'，一个不是划转、一个是划转——判据落在动作上
    assert by_name['利息归本']['is_cash_transfer'] is False
    assert by_name['银行转证券']['is_cash_transfer'] is True


# ── 落库顺序：按有效交易日升序重放（2026-11-08） ──
#
# 券商/基金平台导出的交割单是**时间倒序**（最新在首行）。旧实现照文件顺序逐条落库，
# 卖出先于它的买入入库 ⇒ 持仓还不存在 ⇒ 卖出降级成孤儿流水（position_id=NULL），
# 份额一点都不扣；随后买入照常累加，持仓永远停在「只买不卖」的累加值。
# 实测账户 26：75 笔卖出全是孤儿，46 条持仓虚挂 20.9 万。


def _trade(side, day, *, ledger_id, symbol='SH113053', name='隆22转债', shares='100', nav='100', source='cms_stock'):
    """构造一条买卖记录（默认可转债 100 张 / 100 元）。"""
    return StandardTransactionRecord(
        confirm_date=day,
        asset_type='bond',
        symbol=symbol,
        name=name,
        business_type=side,
        amount=Decimal(shares) * Decimal(nav),
        account_name='顺序测试账户',
        ledger_id=ledger_id,
        shares=Decimal(shares),
        nav=Decimal(nav),
        source=source,
    )


def test_commit_replays_newest_first_export_in_chronological_order(db):
    """倒序导出（卖出行在前）→ 仍须先建仓、再扣份额，卖出不得退化为孤儿。"""
    ledger = _make_ledger(db)
    orch = ImportOrchestrator(db, family_id=1)

    sell = _trade('sell', date(2024, 1, 20), ledger_id=ledger.id)
    buy = _trade('buy', date(2024, 1, 10), ledger_id=ledger.id)

    result = orch.commit([sell, buy])  # 交割单行序：卖出在前

    assert result['imported'] == 2
    assert result['orphan_count'] == 0
    pos = db.query(Position).filter_by(ledger_id=ledger.id, symbol='SH113053').one()
    assert pos.quantity == 0  # 买 100 卖 100 → 归零，不再是「只买不卖」的 100
    sell_txn = db.query(Transaction).filter_by(ledger_id=ledger.id, txn_type='sell').one()
    assert sell_txn.position_id == pos.id  # 挂上持仓，抽屉里看得见
    assert sell_txn.entry_status is None


def test_commit_same_day_buy_precedes_sell(db):
    """同日并列：买入排前（可转债/ETF 支持 T+0，当天买当天卖是常态）。"""
    ledger = _make_ledger(db)
    orch = ImportOrchestrator(db, family_id=1)

    sell = _trade('sell', date(2024, 1, 10), ledger_id=ledger.id, symbol='SZ123088', name='威唐转债')
    buy = _trade('buy', date(2024, 1, 10), ledger_id=ledger.id, symbol='SZ123088', name='威唐转债')

    result = orch.commit([sell, buy])

    assert result['orphan_count'] == 0
    pos = db.query(Position).filter_by(ledger_id=ledger.id, symbol='SZ123088').one()
    assert pos.quantity == 0


def test_commit_sell_dated_before_any_buy_still_orphan(db):
    """反证：排序只修正「顺序」，不掩盖真实的「无建仓卖出」。

    卖出确实早于任何买入（期初持仓不在本批，例如更早的对账单没导）时，仍应落孤儿、
    持仓不变——否则等于把缺口从「看得见的孤儿」藏成「看不见的少卖」。
    """
    ledger = _make_ledger(db)
    orch = ImportOrchestrator(db, family_id=1)

    sell = _trade('sell', date(2024, 1, 5), ledger_id=ledger.id)
    buy = _trade('buy', date(2024, 1, 10), ledger_id=ledger.id)

    result = orch.commit([sell, buy])

    assert result['orphan_count'] == 1
    pos = db.query(Position).filter_by(ledger_id=ledger.id, symbol='SH113053').one()
    assert pos.quantity == Money.shares_to_min_unit(100)  # 只有那笔买入的 100 张
    sell_txn = db.query(Transaction).filter_by(ledger_id=ledger.id, txn_type='sell').one()
    assert sell_txn.position_id is None
    assert sell_txn.entry_status == 'orphan'


def test_sort_records_for_replay_is_parser_agnostic():
    """排序在 commit 入口：任何 source（招商/同花顺/标准模板/AI 识别）都按日期重排。

    顺带钉住 ``datetime`` 混入时的健壮性：``datetime`` 是 ``date`` 的子类，
    直接比较会在混排时抛 TypeError，整批导入失败。
    """
    from app.services.importer.orchestrator_commit import sort_records_for_replay

    records = [
        _trade('sell', date(2024, 3, 1), ledger_id=1, symbol='C', source='ths_stock'),
        _trade('buy', date(2024, 1, 1), ledger_id=1, symbol='A', source='cms_stock'),
        _trade('buy', datetime(2024, 2, 1, 15, 0), ledger_id=1, symbol='B', source='standard_stock'),
    ]
    assert [r.symbol for r in sort_records_for_replay(records)] == ['A', 'B', 'C']


def test_cash_income_reaches_cash_branch_without_symbol(db):
    """利息归本没有代码也能入库：它走的是现金分支，本来就不写 symbol。"""
    ledger = _make_ledger(db)
    orch = ImportOrchestrator(db, family_id=1)

    interest = StandardTransactionRecord(
        confirm_date=date(2026, 11, 1),
        trade_date=date(2026, 11, 1),
        asset_type='cash',
        symbol='',
        name='利息归本',
        business_type='dividend_cash',
        amount=Decimal('0.9'),
        net_amount=Decimal('0.9'),
        account_name='',
        ledger_id=ledger.id,
        source='ths_stock',
        raw_op_type='利息归本',
        import_hash='interest-no-symbol-hash',
    )

    preview = orch._rows_from_records([interest], None, '', ledger.id, source='ths_stock')
    rows = preview['rows']
    assert len(rows) == 1

    res = orch.commit_from_preview(rows)
    assert res['imported'] == 1
    txn = db.query(Transaction).filter_by(import_hash='interest-no-symbol-hash').first()
    assert txn is not None
    assert txn.amount == Money.yuan_to_cents(0.9)
    assert txn.ledger_id == ledger.id


# ── 补选代码（hash_stale）：识别不确定时用户可修正 ──
# 背景：AI 截图只给名称、不给代码时，预览行的 import_hash 是按 symbol='' 算的。
# 用户在预览表补选代码后前端置 hash_stale=True，后端必须按**新** symbol 重算指纹，
# 否则：a) 库里的指纹与实际标的无关；b) 两张不同基金的截图会撞同一个空 symbol 指纹。


def _fee_row(symbol: str, import_hash: str, ledger_id: int, **extra) -> dict:
    """一张「识别时没有代码」的预览行（货基分支：不依赖 funds 表与行情）。"""
    return {
        'symbol': symbol,
        'name': '兴全多维价值混合C',
        'type': 'money_fund',
        'op_type': 'deposit',
        'amount': 100.0,
        'quantity': None,
        'price': None,
        'fee': 0.0,
        'trade_date': '2026-08-01',
        'account_name': '',
        'ledger_id': ledger_id,
        'contract_id': '',
        'source': 'ai_txn',
        'import_hash': import_hash,
        **extra,
    }


def test_hash_stale_recomputes_hash_from_corrected_symbol(db):
    """补选代码后指纹按新 symbol 重算，不再沿用空代码时算出的旧 hash。"""
    ledger = _make_ledger(db)
    orch = ImportOrchestrator(db, family_id=1)

    row = _fee_row('007450', 'hash-computed-on-empty-symbol', ledger.id, hash_stale=True)
    res = orch.commit_from_preview([row])
    assert res['imported'] == 1

    txn = db.query(Transaction).one()
    assert txn.import_hash != 'hash-computed-on-empty-symbol'
    assert txn.import_hash == compute_record_hash(
        'ai_txn',
        StandardTransactionRecord(
            confirm_date=date(2026, 8, 1),
            asset_type='money_fund',
            symbol='007450',
            name='兴全多维价值混合C',
            business_type='deposit',
            amount=Decimal('100.0'),
            account_name='',
        ),
    )


def test_hash_stale_keeps_two_funds_with_same_shape_apart(db):
    """同一批次两张「无代码」截图行：补选不同代码后指纹必须不同，都入库。

    不重算时两行都停在「空 symbol 指纹」上，第二行会被判成重复静默丢弃。
    """
    ledger = _make_ledger(db)
    orch = ImportOrchestrator(db, family_id=1)

    rows = [
        _fee_row('007450', 'same-empty-symbol-hash', ledger.id, hash_stale=True),
        _fee_row('000001', 'same-empty-symbol-hash', ledger.id, hash_stale=True),
    ]
    res = orch.commit_from_preview(rows)

    assert res['imported'] == 2
    assert res['skipped'] == 0
    assert {t.import_hash for t in db.query(Transaction).all()} == {
        compute_record_hash(
            'ai_txn',
            StandardTransactionRecord(
                confirm_date=date(2026, 8, 1),
                asset_type='money_fund',
                symbol=sym,
                name='兴全多维价值混合C',
                business_type='deposit',
                amount=Decimal('100.0'),
                account_name='',
            ),
        )
        for sym in ('007450', '000001')
    }


def test_hash_stale_row_not_dropped_by_stale_duplicate_flag(db):
    """旧「疑似重复」标记是按空代码算的，补选代码后不得据此丢行（去重交给新指纹）。"""
    ledger = _make_ledger(db)
    orch = ImportOrchestrator(db, family_id=1)

    row = _fee_row(
        '007450',
        'hash-computed-on-empty-symbol',
        ledger.id,
        hash_stale=True,
        is_duplicate=True,  # 补选前被判成重复；库里其实没有这条（旧指纹撞的是别的行）
    )
    res = orch.commit_from_preview([row])

    assert res['imported'] == 1
    assert db.query(Transaction).count() == 1


def test_hash_stale_keeps_parser_source_prefix(db):
    """向导补码的行不是 AI 识别来的（如券商 CSV），重算必须沿用该行的 source 前缀。

    指纹含 source（`f'{source}|...'`）：若重算时一律套 `ai_txn`，同一份对账单用
    CSV 与 AI 两条路进来会落到两个不同键，去重从「一个口径」裂成两套。
    预览行本来就把 `source` 回传（`orchestrator_parse` 注明「前端回传用」），
    这条断言钉的就是「回传的 source 真被用上了」。
    """
    ledger = _make_ledger(db)
    orch = ImportOrchestrator(db, family_id=1)

    row = _fee_row(
        '007450',
        'hash-computed-on-empty-symbol',
        ledger.id,
        source='ths',
        hash_stale=True,
    )
    res = orch.commit_from_preview([row])

    assert res['imported'] == 1
    txn = db.query(Transaction).one()
    assert txn.import_hash == compute_record_hash(
        'ths',
        StandardTransactionRecord(
            confirm_date=date(2026, 8, 1),
            asset_type='money_fund',
            symbol='007450',
            name='兴全多维价值混合C',
            business_type='deposit',
            amount=Decimal('100.0'),
            account_name='',
        ),
    )
    # 反面：若重算退回 ai_txn 前缀，就会等于这个值
    assert txn.import_hash != compute_record_hash(
        'ai_txn',
        StandardTransactionRecord(
            confirm_date=date(2026, 8, 1),
            asset_type='money_fund',
            symbol='007450',
            name='兴全多维价值混合C',
            business_type='deposit',
            amount=Decimal('100.0'),
            account_name='',
        ),
    )


def test_commit_row_without_direction_is_skipped_not_buy(db):
    """缺 op_type 的预览行不得默认成买入（022365 事故：转换转出被记成加仓）。

    旧实现 ``row.get('op_type', 'buy')`` 会把「方向没识别出来」静默当成买入，
    份额与成本双双污染且不报错。现在留空 → dispatch 判 UNSUPPORTED → 计入 skipped。
    """
    orch = ImportOrchestrator(db, family_id=1)
    ledger = Ledger(name='支付宝', ledger_type='fund', family_id=1)
    db.add(ledger)
    db.commit()
    row = {
        'symbol': '022365',
        'name': '永赢科技智选混合C',
        'type': 'fund',
        # 刻意不给 op_type：模拟方向识别失败的行
        'amount': 1083.71,
        'quantity': 295,
        'price': 3.6736,
        'fee': 0.0,
        'trade_date': '2025-12-10',
        'account_name': '支付宝',
        'ledger_id': ledger.id,
        'contract_id': 'TXN-NO-DIRECTION',
        'source': 'broker_alipay_pdf',
        'import_hash': 'h-no-direction',
    }

    result = orch.commit_from_preview([row])

    assert result['imported'] == 0
    assert db.query(Transaction).filter_by(import_hash='h-no-direction').first() is None


def test_fill_nav_uses_trade_day_nav_not_confirm_day(db):
    """净值补齐取的是**成交日（T 日）**净值，不是确认日当天的 T+1 净值。

    真实数据（014330）：确认日 2023-03-13 的买入份额 43.88，反推成交净值 0.9316
    属于 03-10（周五）；确认日当天的官方净值是 0.9345。旧实现按 confirm_date
    精确查净值，10.00 元会被算成 10.7009 份，实际应为 10.7342 份。
    """
    db.add(DailyWorth(fund_code='014330', date=date(2023, 3, 10), unit_nav=Decimal('0.9316')))
    db.add(DailyWorth(fund_code='014330', date=date(2023, 3, 13), unit_nav=Decimal('0.9345')))
    db.commit()

    orch = ImportOrchestrator.__new__(ImportOrchestrator)
    orch.db = db
    records = [
        StandardTransactionRecord(
            confirm_date=date(2023, 3, 13),
            asset_type='fund',
            symbol='014330',
            name='国联优势产业混合C',
            business_type='buy',
            amount=Decimal('10.00'),
            account_name='天天基金',
            source='standard_fund',
        )
    ]

    orch._fill_missing_nav_and_shares(records)

    assert records[0].nav == Decimal('0.9316')
    assert records[0].shares == Decimal('10.7342')
    assert records[0].is_calculated is True


def test_preview_refines_nav_to_4dp_but_hash_keeps_source_nav(db):
    """预览行的 price 用反推的 4 位净值，import_hash 仍按源列 2 位净值算。

    为什么顺序不能反：hash 指纹含 nav（f'{float(nav):.4f}'）。若先改 nav 再算 hash，
    同一份 CSV 重导会算出新指纹、被当成新行重复入库；而库里历史指纹都是按源列
    2 位算的，一旦漂移就再也对不上（去重彻底失效）。
    """
    rec = StandardTransactionRecord(
        confirm_date=date(2023, 3, 13),
        asset_type='fund',
        symbol='014330',
        name='国联优势产业混合C',
        business_type='buy',
        amount=Decimal('40.88'),
        account_name='天天基金',
        shares=Decimal('43.8800'),
        nav=Decimal('0.9300'),  # 源列只有 2 位
        source='standard_fund',
    )
    # rec 会被就地改精度，指纹要先按源值算下来
    source_hash = compute_record_hash('standard_fund', rec)

    orch = ImportOrchestrator(db, family_id=1)
    row = orch._rows_from_records([rec], None, '', None, source='standard_fund')['rows'][0]

    # 真实成交净值 0.9316（金额 40.88 ÷ 份额 43.88），官方 4 位净值同值
    assert row['price'] == pytest.approx(0.9316)
    assert row['nav_basis'] == 'implied'
    # 指纹必须还是「源列 2 位净值」那一版，否则重导会重复入库
    assert row['import_hash'] == source_hash


def test_preview_flags_contradictory_amount_and_shares(db):
    """三值真矛盾时预览行带 nav_warning、price 保持源值，不静默改数。"""
    rec = StandardTransactionRecord(
        confirm_date=date(2023, 3, 13),
        asset_type='fund',
        symbol='014330',
        name='国联优势产业混合C',
        business_type='buy',
        amount=Decimal('100.00'),
        account_name='天天基金',
        shares=Decimal('10.0000'),
        nav=Decimal('1.0000'),
        source='standard_fund',
    )

    orch = ImportOrchestrator(db, family_id=1)
    row = orch._rows_from_records([rec], None, '', None, source='standard_fund')['rows'][0]

    assert row['price'] == pytest.approx(1.0)
    assert row['nav_warning']
    assert '请核对' in row['nav_warning']


def _seed_position(db, *, symbol, symbol_norm, asset_type, ledger_id, quantity=1_000_000):
    """建一条既有持仓（够断言身份键即可，金额口径不是本组用例的被测对象）。"""
    pos = Position(
        symbol=symbol,
        symbol_norm=symbol_norm,
        name='测试持仓',
        market='CN_A',
        asset_type=asset_type,
        ledger_id=ledger_id,
        family_id=1,
        quantity=quantity,
        avg_price=10000,
        ownership_status='active',
        source='manual',
    )
    db.add(pos)
    db.commit()
    return pos


def _seed_fund_position(db, *, symbol, ledger_id, quantity=3_213_765):
    """既有场外持仓（160222 国泰食品饮料 LOF，走腾讯理财通场外申购）。

    `symbol_norm` 不手填：由 `Position` 的 mapper 事件按 `symbol_identity` 算，
    正是本组用例要验证的那条链路。
    """
    pos = Position(
        symbol=symbol,
        name='国泰国证食品饮料行业(LOF)A',
        market='CN_A',
        asset_type='fund',
        ledger_id=ledger_id,
        family_id=1,
        quantity=quantity,
        avg_price=6416,
        ownership_status='active',
        source='manual',
    )
    db.add(pos)
    db.commit()
    return pos


def _capture_records(monkeypatch, orch):
    """拦在 `commit` 前抓 StandardTransactionRecord，只验「预览行 → 记录」这段口径。"""
    captured = []

    def _fake_commit(records):
        captured.extend(records)
        return {'imported': 0, 'skipped': 0, 'orphan_count': 0, 'errors': []}

    monkeypatch.setattr(orch, 'commit', _fake_commit)
    return captured


def test_commit_from_preview_passes_venue_to_record(db, monkeypatch):
    """#1662：预览行自带的 venue 必须透传到记录（此前被整段丢弃、只按 type 推断）。

    丢了这一步，落库阶段就只剩 `venue_of_asset_type(type)` 这一个信号，凡是「品种推不出
    场所」的标的（场内货基 / 场内 LOF）都会被推成缺省值，于是预览与落库各说一套形态。
    这条用例钉住的是**连线本身**：记录里必须带着来源声明的场所。

    变异探针：把 `venue=` 改成 `None`，本用例转红。
    """
    orch = ImportOrchestrator(db, family_id=1)
    captured = _capture_records(monkeypatch, orch)
    orch.commit_from_preview(
        [
            {
                'symbol': 'SH970164',
                'name': '银河水星现金添利',
                'type': 'money_fund',
                'venue': 'EXCHANGE',
                'op_type': 'buy',
                'amount': 100.0,
                'trade_date': '2026-12-08',
                'ledger_id': 1,
                'source': 'ths_stock',
                'import_hash': 'h-venue-pass-1',
            }
        ]
    )
    assert [r.venue for r in captured] == ['EXCHANGE']


def test_commit_from_preview_honours_user_chosen_exchange_venue(db):
    """用户在预览页把 160222 改成「场内」→ 落 `EXCHANGE:SZ160222`，与场外行**并存**。

    为什么这必须成立：LOF 场外可申赎、场内可买卖、还能转托管，同一个 160222 在
    同一账户下**本来就可能同时有场外份额与场内份额**。身份键带 venue 正是为了让
    这两条持仓各算各的份额；把场内买入错记到场外行上，等于把两种可交易性不同的
    份额混成一个数。

    ## 为什么「`fund` + `EXCHANGE`」不再被判为矛盾（撤销 #3504 的 `compatible_venue`）

    #3504 把这对组合当自相矛盾拒绝采信，前提是「这条 venue 是 `catalog_enrich` 猜的」
    —— 当时它对 16x 一律给 EXCHANGE，确实是猜。但 LOF 的本质就是同一只 `fund` 可以在
    场内交易，那道闸门把**用户显式确认的场内买入**一并挡掉了（D165）。本 PR 改的是
    猜测的源头（16x 不再判场所），采信规则回到唯一一条：**显式 venue 优先**。

    变异探针：删掉 `orchestrator_commit` 里的 `venue=row.get('venue')`，本用例转红
    （positions 只剩 1 条：场内买入被并进场外行）。
    """
    ledger = Ledger(name='腾讯理财通', ledger_type='fund', family_id=1)
    db.add(ledger)
    db.commit()
    _seed_fund_position(db, symbol='160222', ledger_id=ledger.id)

    orch = ImportOrchestrator(db, family_id=1)
    orch.commit_from_preview(
        [
            {
                'symbol': '160222',
                'name': '国泰国证食品饮料行业(LOF)A',
                'type': 'fund',
                'venue': 'EXCHANGE',  # 用户在预览页选「场内」
                'op_type': 'buy',
                'amount': 10000.0,
                'quantity': 1558712,
                'price': 0.6416,
                'fee': 0.0,
                'trade_date': '2026-06-10',
                'confirm_date': '2026-06-11',
                'account_name': '腾讯理财通',
                'ledger_id': ledger.id,
                'source': 'ai_txn',
                'import_hash': 'h-venue-exchange-lof',
            }
        ]
    )

    rows = sorted((p.symbol, p.symbol_norm) for p in db.query(Position).all())
    assert rows == [('160222', 'OTC:160222'), ('SZ160222', 'EXCHANGE:SZ160222')], (
        '场内买入的 LOF 必须落成 EXCHANGE:SZ160222，且不得与场外裸码行合并'
    )


def test_commit_from_preview_defaults_lof_to_otc_when_venue_absent(db):
    """预览行没有 venue（AI 识别无来源）→ 按 type 缺省**场外**：加仓既有 OTC 行、不新建。

    这是默认口径：LOF 场内外都能买，代码段判不出这一笔在哪买，缺省取场外——
    与基金直销/代销是主流来源的现实一致，也让场内货基之外的历史路径行为不变。

    变异探针：把 `resolve_venue` 换成「按代码段判场内」（旧 `is_listed_fund_code`），
    本用例转红（16x 被当 ETF 判 EXCHANGE，新建出第二条持仓）。
    """
    ledger = Ledger(name='腾讯理财通', ledger_type='fund', family_id=1)
    db.add(ledger)
    db.commit()
    _seed_fund_position(db, symbol='160222', ledger_id=ledger.id)

    orch = ImportOrchestrator(db, family_id=1)
    orch.commit_from_preview(
        [
            {
                'symbol': '160222',
                'name': '国泰国证食品饮料行业(LOF)A',
                'type': 'fund',
                # venue 缺省：真实 AI 路径没有来源信号
                'op_type': 'buy',
                'amount': 10000.0,
                'quantity': 1558712,
                'price': 0.6416,
                'fee': 0.0,
                'trade_date': '2026-06-10',
                'confirm_date': '2026-06-11',
                'account_name': '腾讯理财通',
                'ledger_id': ledger.id,
                'source': 'ai_txn',
                'import_hash': 'h-venue-default-otc',
            }
        ]
    )

    rows = [(p.symbol, p.symbol_norm) for p in db.query(Position).all()]
    assert rows == [('160222', 'OTC:160222')], '无来源时必须加仓既有场外行，不得新建场内仓'


def test_commit_from_preview_keeps_parser_source(db):
    """批量导入的来源必须落到流水与新建持仓上（2026-12-14 ledger 15 事故）。

    事故：303 笔理财通批量导入全落成 ``source='manual'``——``_build_import_data``
    没把 ``record.source`` 放进数据字典，``position_buy_command`` 的
    ``data.get('source') or MANUAL`` 就恒取 manual。后果不只是账面看不出数据从哪来：
    ``compute_record_hash`` 的 source 维度也随之漂移，跨来源判重少一个锚点。

    变异探针：删掉 ``_build_import_data`` 返回字典里的 ``'source'`` 键 ⇒ 本用例转红
    （流水与持仓都会退回 manual）。
    """
    ledger = Ledger(name='腾讯理财通', ledger_type='fund', family_id=1)
    db.add(ledger)
    db.commit()

    orch = ImportOrchestrator(db, family_id=1)
    orch.commit_from_preview(
        [
            {
                'symbol': '160222',
                'name': '国泰国证食品饮料行业指数证券投资基金A类',
                'type': 'fund',
                'op_type': 'buy',
                'amount': 1000.0,
                'quantity': 869.0362,
                'price': 1.1507,
                'fee': 0.0,
                'trade_date': '2026-12-11',
                'confirm_date': '2026-12-12',
                'account_name': '腾讯理财通',
                'ledger_id': ledger.id,
                'source': 'licaitong_fund',
                'import_hash': 'h-licaitong-source',
            }
        ]
    )

    txn = db.query(Transaction).filter(Transaction.import_hash == 'h-licaitong-source').one()
    assert txn.source == 'licaitong_fund', '流水来源必须保留解析器来源，不得退回 manual'
    position = db.query(Position).filter(Position.ledger_id == ledger.id, Position.symbol == '160222').one()
    assert position.source == 'licaitong_fund', '新建持仓与流水同源（#1232 决策 11）'


def test_commit_hk_stock_position_lands_cn_hk_hkd(db):
    """港股流水建仓 → 持仓 (CN_HK, HKD)：此前写死 CN_A/CNY，市值汇率恒 1:1 失真。

    真库实证 positions 1041/1129（HK03690 美团）；推导唯一真相源 `core.markets.market_currency`。
    """
    ledger = Ledger(name='港股', ledger_type='stock', family_id=1)
    db.add(ledger)
    db.commit()

    orch = ImportOrchestrator(db, family_id=1)
    row = {
        'symbol': 'HK03690',
        'name': '美团-W',
        'type': 'stock',
        'op_type': 'buy',
        'amount': 14800.0,
        'quantity': 200.0,
        'price': 74.0,
        'fee': 0.0,
        'trade_date': '2026-09-14',
        'account_name': '',
        'ledger_id': ledger.id,
        'source': 'ths_stock',
        'import_hash': 'hk-h1',
    }
    result = orch.commit_from_preview([row])
    assert result['imported'] == 1, result

    position = db.query(Position).filter_by(symbol='HK03690').one()
    assert position.market == 'CN_HK'
    assert position.currency == 'HKD'


def test_build_import_data_a_share_keeps_cn_a_cny(db):
    """A 股默认口径不回归：CN_A/CNY（全量存量同口径）。"""
    orch = ImportOrchestrator(db, family_id=1)
    record = StandardTransactionRecord(
        symbol='600519',
        name='贵州茅台',
        asset_type='stock',
        business_type='buy',
        account_name='测试账户',
        trade_date=date(2026, 9, 14),
        confirm_date=date(2026, 9, 14),
        shares=Decimal('100'),
        nav=Decimal('1500'),
        amount=Decimal('150000'),
    )
    data = orch._build_import_data(record)
    assert data['market'] == 'CN_A'
    assert data['currency'] == 'CNY'


def test_build_import_data_hk_symbol_derives_cn_hk_hkd(db):
    """解析层（AI/文件导入的 data 构造点）同样按 symbol 推导。"""
    orch = ImportOrchestrator(db, family_id=1)
    record = StandardTransactionRecord(
        symbol='HK03690',
        name='美团-W',
        asset_type='stock',
        business_type='buy',
        account_name='测试账户',
        trade_date=date(2026, 9, 14),
        confirm_date=date(2026, 9, 14),
        shares=Decimal('200'),
        nav=Decimal('74'),
        amount=Decimal('14800'),
    )
    data = orch._build_import_data(record)
    assert data['market'] == 'CN_HK'
    assert data['currency'] == 'HKD'


def test_preview_type_correction_519732_normalizes_to_otc_bare_code(db):
    """用户在预览页把误判的 ETF 519732 纠成 fund + OTC，commit 链路落成裸码。

    前端 OpTypeCell 改 type=etf→fund、venue=EXCHANGE→OTC 并置 hash_stale，后端
    `_preview_row_to_record` 透传后由 `_build_import_data` 按 venue 归一：
    SH519732 → 519732（裸码），type=fund、venue=OTC。这钉住「纠正入口端到端有效」。
    """
    orch = ImportOrchestrator(db, family_id=1)
    row = {
        'code': '519732',
        'symbol': 'SH519732',
        'name': '交银定期支付双息平衡混合',
        'type': 'fund',  # 用户从误判的 etf 纠正而来
        'venue': 'OTC',  # 前端 correctedVenueOfType('fund')
        'op_type': 'buy',
        'trade_date': '2026-12-24',
        'confirm_date': '2026-12-24',
        'quantity': 100,
        'price': 2.5,
        'amount': 250,
        'fee': 0,
        'account_name': '测试账户',
        'source': 'ai_txn',
        'hash_stale': True,
    }
    record = orch._preview_row_to_record(row)
    assert record.asset_type == 'fund'
    assert record.venue == 'OTC'
    data = orch._build_import_data(record)
    assert data['symbol'] == '519732'
    assert data['type'] == 'fund'
    assert data['venue'] == 'OTC'
