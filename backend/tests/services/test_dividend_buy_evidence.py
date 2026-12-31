# backend/tests/services/test_dividend_buy_evidence.py
"""分红买入证据闸门 + 对账中心证据缺口巡检回归（2026-12-18，021180 真库事故）。

021180：三笔分红（2025-11-28 / 2026-06-12 / 2026-09-22）记在唯一买入（2026-10-13）
之前，金额还按当前份额 3421.9622 份算——「什么时候买的 / 按多少份额算」两头都错。
用户口径：
- 没有买入流水（只记了持仓）→ 不记分红；
- 只有卖出、没有买入 → 一样不记（推不出建仓日）；
- 有带份额买入 → 才按除息日真实份额记；
- 品种无关：基金 / 股票 / ETF 同判据。

回退探针：把 ``dividend_shares_on`` 改回「无证据回退 position.quantity」⇒
``test_job_no_buy_funds_stocks_etf_all_skip`` 与 ``test_job_sell_only_still_skips`` 转红。
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.core.money import Money
from app.domains.transactions.models import Transaction
from app.services.dividend.dividend_buy_evidence import (
    BUY_EVIDENCE_TYPES,
    dividend_shares_on,
    has_buy_flow,
)
from app.services.dividend.dividend_evidence_audit import (
    BUY_FLOW_MISSING_SHARES,
    DIVIDEND_BEFORE_BUY,
    DIVIDEND_BEFORE_BUY_MANUAL,
    NO_BUY_FLOW,
    preview_recompute,
    recompute_dividends,
    scan_dividend_evidence_gaps,
    undo_recompute,
)
from app.services.sync.jobs.dividend_split_job import DividendSplitSyncJob

EX = date.today() - timedelta(days=60)
BUY_BEFORE = date.today() - timedelta(days=90)
BUY_AFTER = date.today() - timedelta(days=30)


def _position(make_position, *, asset_type='fund', symbol='021180', quantity=3421.9622, account_name='券商A'):
    return make_position(
        symbol=symbol,
        name='测试标的',
        asset_type=asset_type,
        account_name=account_name,
        quantity=quantity,
    )


def _job(db, rows):
    class _NoAdapter:
        def fetch_stock_dividend(self, symbol):  # pragma: no cover
            return []

    job = DividendSplitSyncJob(_NoAdapter(), db)
    job.stats = {'total': 0, 'success': 0, 'skipped': 0, 'failed': 0, 'errors': []}
    job._position_rows = lambda s: rows
    job._is_reinvest = lambda s: False
    return job


def _dividend(make_transaction, p, when, notes='基金分红 每份 0.005 元 × 3421.9622 份'):
    return make_transaction(
        p.id,
        p.ledger_id,
        txn_type='dividend',
        quantity=0,
        amount=17.11,
        confirm_date=when,
        symbol=p.symbol,
        notes=notes,
    )


# ── has_buy_flow：只认带份额的买入 / 转入 ────────────────────────────────────


def test_has_buy_flow_false_for_pure_snapshot(db, make_position):
    p = _position(make_position)
    assert has_buy_flow(db, p) is False


def test_has_buy_flow_false_for_sell_only(db, make_position, make_transaction):
    """只有卖出流水不算买入证据（用户明确口径：推不出建仓日）。"""
    p = _position(make_position)
    make_transaction(
        p.id, p.ledger_id, txn_type='sell', quantity=100, price=1, confirm_date=BUY_BEFORE, symbol=p.symbol
    )
    assert has_buy_flow(db, p) is False


def test_has_buy_flow_false_for_amount_only_buy(db, make_position, make_transaction):
    """买入只有金额、quantity=0 ⇒ 无份额证据，不算。"""
    p = _position(make_position)
    make_transaction(
        p.id, p.ledger_id, txn_type='buy', quantity=0, amount=1000, confirm_date=BUY_BEFORE, symbol=p.symbol
    )
    assert has_buy_flow(db, p) is False


@pytest.mark.parametrize('txn_type', BUY_EVIDENCE_TYPES)
def test_has_buy_flow_true_for_buy_types(db, make_position, make_transaction, txn_type):
    p = _position(make_position)
    make_transaction(
        p.id, p.ledger_id, txn_type=txn_type, quantity=100, price=1, confirm_date=BUY_BEFORE, symbol=p.symbol
    )
    assert has_buy_flow(db, p) is True


def test_has_buy_flow_is_per_position(db, make_position, make_transaction):
    """买入证据必须同一持仓行：跨行按 symbol 凑数会把 A 账户建仓日安到 B 账户。"""
    p1 = _position(make_position, account_name='券商A')
    p2 = _position(make_position, account_name='券商B')
    make_transaction(
        p1.id, p1.ledger_id, txn_type='buy', quantity=100, price=1, confirm_date=BUY_BEFORE, symbol=p1.symbol
    )
    assert has_buy_flow(db, p1) is True
    assert has_buy_flow(db, p2) is False


# ── dividend_shares_on：三态（None 不记 / 0 不记 / >0 据以算金额）─────────────


def test_dividend_shares_none_without_buy(db, make_position, make_transaction):
    """无买入证据：即便有快照份额，也不给份额（不回退 position.quantity）。"""
    p = _position(make_position, quantity=3421.9622)
    assert dividend_shares_on(db, p, EX) is None


def test_dividend_shares_exdate_net_with_buy(db, make_position, make_transaction):
    """买入在除息日前 ⇒ 返回除息日净份额，不是今天的份额。"""
    p = _position(make_position, quantity=200)
    make_transaction(p.id, p.ledger_id, txn_type='buy', quantity=100, price=1, confirm_date=BUY_BEFORE, symbol=p.symbol)
    make_transaction(p.id, p.ledger_id, txn_type='buy', quantity=100, price=1, confirm_date=BUY_AFTER, symbol=p.symbol)
    assert dividend_shares_on(db, p, EX) == Money.shares_to_min_unit(Decimal('100'))


def test_dividend_shares_zero_before_first_buy(db, make_position, make_transaction):
    """买入晚于除息日 ⇒ 0（当时还没建仓）。"""
    p = _position(make_position)
    make_transaction(p.id, p.ledger_id, txn_type='buy', quantity=100, price=1, confirm_date=BUY_AFTER, symbol=p.symbol)
    assert dividend_shares_on(db, p, EX) == 0


# ── 端到端：基金 / 股票 / ETF 品种无关 ───────────────────────────────────────


@pytest.mark.parametrize(
    'asset_type,symbol',
    [
        ('fund', '021180'),
        ('stock', '600519'),
        ('etf', '510300'),
    ],
)
def test_job_no_buy_funds_stocks_etf_all_skip(db, make_position, asset_type, symbol):
    """纯快照（无买入流水）⇒ 一律不记分红，基金 / 股票 / ETF 同判据。"""
    p = _position(make_position, asset_type=asset_type, symbol=symbol)
    job = _job(db, [p])
    recs = job._events_to_records(
        {
            'symbol': symbol,
            'source': 'akshare_fund_fh',
            'ex_date': EX,
            'per_share': 0.005,
            'desc': '每份派 0.005 元',
        }
    )
    assert recs == []


def test_job_sell_only_still_skips(db, make_position, make_transaction):
    """只有卖出、没有买入 ⇒ 不记分红（建仓日未知）。"""
    p = _position(make_position)
    make_transaction(
        p.id, p.ledger_id, txn_type='sell', quantity=100, price=1, confirm_date=BUY_BEFORE, symbol=p.symbol
    )
    job = _job(db, [p])
    recs = job._events_to_records(
        {
            'symbol': p.symbol,
            'source': 'akshare_fund_fh',
            'ex_date': EX,
            'per_share': 0.005,
            'desc': '每份派 0.005 元',
        }
    )
    assert recs == []


def test_job_with_buy_records_amount_at_ex_date(db, make_position, make_transaction):
    """补上买入后 ⇒ 分红按除息日份额算，不再用今天的份额。"""
    p = _position(make_position, quantity=200)
    make_transaction(p.id, p.ledger_id, txn_type='buy', quantity=100, price=1, confirm_date=BUY_BEFORE, symbol=p.symbol)
    make_transaction(p.id, p.ledger_id, txn_type='buy', quantity=100, price=1, confirm_date=BUY_AFTER, symbol=p.symbol)
    job = _job(db, [p])
    recs = job._events_to_records(
        {
            'symbol': p.symbol,
            'source': 'akshare_fund_fh',
            'ex_date': EX,
            'per_share': 0.005,
            'desc': '每份派 0.005 元',
        }
    )
    assert len(recs) == 1
    assert recs[0].shares == Decimal('100') or recs[0].amount == Decimal('0.50')


# ── 对账中心证据缺口扫描 ─────────────────────────────────────────────────────


def test_scan_no_buy_flow(db, make_position, make_transaction):
    """有分红、无任何买入 ⇒ no_buy_flow、不可重算。"""
    p = _position(make_position)
    _dividend(make_transaction, p, EX)
    items = scan_dividend_evidence_gaps(db, p.family_id)
    assert len(items) == 1
    assert items[0]['reason'] == NO_BUY_FLOW
    assert items[0]['recomputable'] is False
    assert items[0]['remedy']['action'] == 'add_buy_flow'


def test_scan_sell_only_is_no_buy_flow(db, make_position, make_transaction):
    """只有卖出不算买入 ⇒ 仍 no_buy_flow。"""
    p = _position(make_position)
    make_transaction(
        p.id, p.ledger_id, txn_type='sell', quantity=100, price=1, confirm_date=BUY_BEFORE, symbol=p.symbol
    )
    _dividend(make_transaction, p, EX)
    items = scan_dividend_evidence_gaps(db, p.family_id)
    assert items[0]['reason'] == NO_BUY_FLOW


def test_scan_dividend_before_buy_is_recomputable(db, make_position, make_transaction):
    """有买入、分红早于买入且存在自动现金分红 ⇒ dividend_before_buy、可重算。"""
    p = _position(make_position)
    make_transaction(p.id, p.ledger_id, txn_type='buy', quantity=100, price=1, confirm_date=BUY_AFTER, symbol=p.symbol)
    _dividend(make_transaction, p, EX)
    items = scan_dividend_evidence_gaps(db, p.family_id)
    assert len(items) == 1
    assert items[0]['reason'] == DIVIDEND_BEFORE_BUY
    assert items[0]['recomputable'] is True
    assert items[0]['remedy']['action'] == 'recompute'
    assert items[0]['first_buy_date'] == BUY_AFTER.isoformat()
    assert preview_recompute(db, p.family_id, p.id)['total'] == 1


def test_scan_dividend_before_buy_without_auto_cash_is_manual(db, make_position, make_transaction):
    """可转债分红税早于买入但没有自动现金分红 ⇒ 不可重算、给人工核对原因。"""
    p = _position(make_position, asset_type='bond', symbol='113624')
    make_transaction(p.id, p.ledger_id, txn_type='buy', quantity=10, price=100, confirm_date=BUY_AFTER, symbol=p.symbol)
    make_transaction(
        p.id,
        p.ledger_id,
        txn_type='dividend_tax',
        quantity=0,
        amount=-2.5,
        confirm_date=EX,
        symbol=p.symbol,
        notes='可转债兑息红利税',
    )
    items = scan_dividend_evidence_gaps(db, p.family_id)
    assert len(items) == 1
    assert items[0]['reason'] == DIVIDEND_BEFORE_BUY_MANUAL
    assert items[0]['recomputable'] is False
    assert items[0]['remedy']['action'] == 'manual_review'
    assert '手工修正' in items[0]['remedy']['hint']
    assert preview_recompute(db, p.family_id, p.id)['total'] == 0


def test_scan_clean_position_not_listed(db, make_position, make_transaction):
    """买入在前、分红在后 ⇒ 正常，不进提示清单。"""
    p = _position(make_position)
    make_transaction(p.id, p.ledger_id, txn_type='buy', quantity=100, price=1, confirm_date=BUY_BEFORE, symbol=p.symbol)
    _dividend(make_transaction, p, EX)
    assert scan_dividend_evidence_gaps(db, p.family_id) == []


# ── 2026-12-31：金额型历史买入 ≠ 没买入（丰山转债 SH113649 真库形态）────────────


def test_scan_amount_only_buy_before_dividend_is_missing_shares(db, make_position, make_transaction):
    """历史买入只记金额（quantity=0）、带份额买入晚于分红 ⇒ 不得判成「分红在买入之前」。

    丰山转债形态：2023-02-17 起旧导入只落金额，2026-03-17 的 ths_stock 才带份额。
    首笔买入（金额型）早于首笔分红 ⇒ 只能归 ``buy_flow_missing_shares``，并给出真实首笔买入日。
    """
    p = _position(make_position, asset_type='bond', symbol='SH113649', quantity=0)
    make_transaction(
        p.id, p.ledger_id, txn_type='buy', quantity=0, amount=4110.21, confirm_date=BUY_BEFORE, symbol=p.symbol
    )
    make_transaction(p.id, p.ledger_id, txn_type='buy', quantity=100, price=1, confirm_date=BUY_AFTER, symbol=p.symbol)
    _dividend(make_transaction, p, EX)
    items = scan_dividend_evidence_gaps(db, p.family_id)
    assert len(items) == 1
    item = items[0]
    assert item['reason'] == BUY_FLOW_MISSING_SHARES
    assert item['reason'] != DIVIDEND_BEFORE_BUY
    assert item['first_buy_date'] == BUY_BEFORE.isoformat()
    assert item['recomputable'] is False
    assert item['remedy']['action'] == 'fill_buy_shares'
    assert '没记数量/份额' in item['remedy']['hint']


def test_scan_amount_only_buy_only_is_missing_shares_not_no_buy(db, make_position, make_transaction):
    """只有金额型买入（没有任何带份额买入）⇒ 是缺份额，不是「没有买入流水」。"""
    p = _position(make_position, asset_type='bond', symbol='SH118000', quantity=0)
    make_transaction(
        p.id, p.ledger_id, txn_type='buy', quantity=0, amount=3432.17, confirm_date=BUY_BEFORE, symbol=p.symbol
    )
    _dividend(make_transaction, p, EX)
    items = scan_dividend_evidence_gaps(db, p.family_id)
    assert len(items) == 1
    assert items[0]['reason'] == BUY_FLOW_MISSING_SHARES
    assert items[0]['first_buy_date'] == BUY_BEFORE.isoformat()
    assert items[0]['remedy']['action'] == 'fill_buy_shares'


# ── 受控重算 + 撤销 ──────────────────────────────────────────────────────────


def test_recompute_requires_confirm_and_buy(db, make_position, make_transaction):
    """未确认 / 无买入 ⇒ 拒绝。"""
    p = _position(make_position)
    _dividend(make_transaction, p, EX)
    with pytest.raises(ValueError, match='确认'):
        recompute_dividends(db, p.family_id, p.id, confirm=False)
    with pytest.raises(ValueError, match='买入流水'):
        recompute_dividends(db, p.family_id, p.id, confirm=True)


def test_recompute_clears_auto_cash_dividends_and_undo(db, make_position, make_transaction):
    """补买后重算：只清自动现金分红，写审计日志，可撤销（买入晚于分红时）。"""
    p = _position(make_position)
    make_transaction(p.id, p.ledger_id, txn_type='buy', quantity=100, price=1, confirm_date=BUY_AFTER, symbol=p.symbol)
    bad = _dividend(make_transaction, p, EX)
    # 手工记的分红不该被清
    manual = _dividend(make_transaction, p, BUY_AFTER, notes='我手工记的红利')

    result = recompute_dividends(db, p.family_id, p.id, confirm=True, operator=7)
    assert result['deleted'] == 1
    assert result['log_id'] is not None
    assert db.query(Transaction).filter(Transaction.id == bad.id).first() is None
    # 手工分红仍在
    assert db.query(Transaction).filter(Transaction.id == manual.id).first() is not None

    undo = undo_recompute(db, p.family_id, result['log_id'])
    assert undo['restored'] == 1
    assert db.query(Transaction).filter(Transaction.id == bad.id).first() is not None


def test_recompute_refuses_buy_not_after_dividend(db, make_position, make_transaction):
    """首笔买入不晚于首笔分红（含金额型历史买入 / 正常持仓）⇒ 不是错账，拒绝清除。"""
    p = _position(make_position, asset_type='bond', symbol='SH113649', quantity=0)
    make_transaction(
        p.id, p.ledger_id, txn_type='buy', quantity=0, amount=4110.21, confirm_date=BUY_BEFORE, symbol=p.symbol
    )
    make_transaction(p.id, p.ledger_id, txn_type='buy', quantity=100, price=1, confirm_date=BUY_AFTER, symbol=p.symbol)
    div = _dividend(make_transaction, p, EX)
    with pytest.raises(ValueError, match='不晚于首笔分红'):
        recompute_dividends(db, p.family_id, p.id, confirm=True)
    assert db.query(Transaction).filter(Transaction.id == div.id).first() is not None


# ── #3960：快照来源的持仓不判「缺买入流水」──────────────────────────────────


def test_scan_skips_snapshot_source_positions(db, make_position, make_transaction):
    """``e_account_holding`` 是持仓快照导入：本就没有买入流水，不该进补流水队列。

    这类持仓按 ``no_buy_flow`` 要求补流水，等于让用户伪造流水去喂成本法（#3960）。
    """
    p = _position(make_position)
    p.source = 'e_account_holding'
    db.commit()
    _dividend(make_transaction, p, BUY_BEFORE)

    assert scan_dividend_evidence_gaps(db, p.family_id) == []


def test_scan_still_flags_non_snapshot_position(db, make_position, make_transaction):
    """豁免只认登记过的快照来源；普通持仓缺买入证据仍要报（不能一刀切放过）。"""
    p = _position(make_position)
    p.source = 'manual'
    db.commit()
    _dividend(make_transaction, p, BUY_BEFORE)

    items = scan_dividend_evidence_gaps(db, p.family_id)
    assert len(items) == 1
    assert items[0]['reason'] == 'no_buy_flow'
