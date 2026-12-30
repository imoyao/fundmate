# -*- coding: utf-8 -*-
"""份额舍入尾差容差判据回归网（源 CNB #1967 A 档）。

判据唯一来源是 `reconciliation_theory.share_rounding_tolerance`：域 B 对账与快照
一致性报告共用它决定「差额是否只是平台舍入可解释的尾差」。本文件锁四件事：

1. 场外 `50 × max(n_flows, 1)`、场内固定 `5000`、venue 判不出返回 None（不猜）；
2. 有锚点只数**快照日之后**的份额级流水（口径同 theoretical_qty；含 trade_date 兜底）；
3. 域 B 与快照一致性两条路径：容差内不建卡 / 不报，超容差照常报，且不改数据不写锚点；
4. 判据边界：容差含端点（`abs(diff) <= tol`）、差值 0 不报。
"""

from datetime import date, datetime
from types import SimpleNamespace

import pytest

from app.core.money import Money
from app.domains.ledgers.models import Ledger
from app.domains.positions.models import Position, PositionImportMeta
from app.domains.reconciliation.models import ReconciliationDiscrepancy
from app.domains.transactions.models import Transaction
from app.services.reconciliation.reconciliation_consistency import get_ledger_snapshot_consistency
from app.services.reconciliation.reconciliation_service import run_reconciliation
from app.services.reconciliation.reconciliation_theory import (
    EXCHANGE_TOL_UNITS,
    OTC_TOL_UNITS_PER_FLOW,
    diff_needs_report,
    diff_within_rounding_tolerance,
    participating_flows,
    share_rounding_tolerance,
)


def _stub_position(*, symbol='020106', asset_type='fund', snapshot_quantity=None, snapshot_date=None):
    return SimpleNamespace(
        symbol=symbol,
        asset_type=asset_type,
        snapshot_quantity=snapshot_quantity,
        snapshot_date=snapshot_date,
    )


def _flow(txn_type, quantity, *, confirm=None, trade=None):
    return {'txn_type': txn_type, 'quantity': quantity, 'confirm_date': confirm, 'trade_date': trade}


# ─────────────── 判据本体（纯函数） ───────────────


def test_otc_tolerance_scales_with_flow_count():
    pos = _stub_position()
    assert OTC_TOL_UNITS_PER_FLOW == 50
    assert share_rounding_tolerance(1, 'OTC', pos) == 50
    assert share_rounding_tolerance(20, 'OTC', pos) == 1000
    assert share_rounding_tolerance(0, 'OTC', pos) == 50  # 0 笔按 1 笔地板


def test_exchange_tolerance_is_flat_half_share():
    pos = _stub_position(symbol='SH600519', asset_type='stock')
    assert EXCHANGE_TOL_UNITS == 5000
    assert share_rounding_tolerance(1, 'EXCHANGE', pos) == 5000
    assert share_rounding_tolerance(20, 'EXCHANGE', pos) == 5000


@pytest.mark.parametrize('venue', ['', None, 'NO_VENUE', 'MGR', 'UNKNOWN'])
def test_unknown_venue_returns_none(venue):
    assert share_rounding_tolerance(10, venue) is None


def test_anchor_counts_only_post_anchor_share_flows():
    pos = _stub_position(snapshot_quantity=Money.shares_to_min_unit(100), snapshot_date=date(2026, 1, 1))
    txns = [_flow('buy', Money.shares_to_min_unit(1), confirm=date(2025, 12, 1)) for _ in range(20)]
    txns += [
        _flow('sell', Money.shares_to_min_unit(1), trade=date(2026, 2, 1)),  # confirm 缺失回退 trade_date
        _flow('dividend', 500, confirm=date(2026, 2, 2)),  # 非份额级
        _flow('buy', 0, confirm=date(2026, 2, 3)),  # 数量 0
    ]
    assert participating_flows(txns, pos) == [txns[20]]
    # 只有 1 笔期后流水 ⇒ 上限 50；若把期前 20 笔算进来（上限 1050）51 会被误放过
    assert diff_within_rounding_tolerance(50, txns, pos) is True
    assert diff_within_rounding_tolerance(51, txns, pos) is False
    # 对照：无锚点同批流水 21 笔 ⇒ 上限 1050 ⇒ 51 在容差内
    assert len(participating_flows(txns, _stub_position())) == 21
    assert diff_needs_report(51, txns, _stub_position()) is False


def test_explicit_anchor_date_overrides_position_anchor():
    """快照一致性会用 meta.snapshot_date 兜底，调用方显式传入的基准日必须被采用。"""
    pos = _stub_position(snapshot_quantity=Money.shares_to_min_unit(100))  # snapshot_date=None
    txns = [_flow('buy', Money.shares_to_min_unit(1), confirm=date(2025, 12, 1)) for _ in range(20)]
    txns.append(_flow('buy', Money.shares_to_min_unit(1), confirm=date(2026, 2, 1)))
    assert len(participating_flows(txns, pos)) == 21  # 无日期可过滤时全部计入
    assert len(participating_flows(txns, pos, anchor_date=date(2026, 1, 1))) == 1
    assert diff_within_rounding_tolerance(51, txns, pos, anchor_date=date(2026, 1, 1)) is False


def test_boundary_is_inclusive_and_zero_diff_not_reported():
    pos = _stub_position(symbol='SH600519', asset_type='stock')
    txns = [_flow('buy', Money.shares_to_min_unit(100), confirm=date(2026, 2, 1))]
    assert diff_within_rounding_tolerance(5000, txns, pos) is True
    assert diff_within_rounding_tolerance(5001, txns, pos) is False
    assert diff_needs_report(0, txns, pos) is False
    assert diff_needs_report(5000, txns, pos) is False
    assert diff_needs_report(5001, txns, pos) is True


def test_unknown_venue_keeps_reporting_even_tiny_diff():
    pos = _stub_position(symbol='MGR_0001', asset_type='manager')
    txns = [_flow('buy', Money.shares_to_min_unit(100), confirm=date(2026, 2, 1))]
    assert diff_within_rounding_tolerance(1, txns, pos) is False
    assert diff_needs_report(1, txns, pos) is True


# ─────────────── 域 B 对账 / 快照一致性（DB 路径） ───────────────


def _add_ledger(db, *, name='场外账户'):
    ledger = Ledger(name=name, ledger_type='stock', family_id=1)
    db.add(ledger)
    db.flush()
    return ledger


def _add_txn(db, ledger_id, position_id, symbol, asset_type, txn_type, units, confirm_date):
    txn = Transaction(
        position_id=position_id,
        ledger_id=ledger_id,
        family_id=1,
        symbol=symbol,
        asset_type=asset_type,
        txn_type=txn_type,
        quantity=units,
        price=Money.yuan_to_price_units(1.0),
        amount=Money.yuan_to_cents(1.0),
        confirm_date=confirm_date,
        trade_date=datetime.combine(confirm_date, datetime.min.time()),
        position_name=symbol,
        account_name='测试',
        status='success',
        entry_status='success',
    )
    db.add(txn)
    db.flush()
    return txn


def _anchored_position(
    db,
    ledger_id,
    *,
    symbol='020106',
    asset_type='fund',
    extra_units=0,
    pos_snapshot_date=date(2026, 1, 1),
):
    """有锚点持仓：快照 100 份 + 期后买入 10 份 = 理论 110 份；账上多出 `extra_units` 最小单位。

    期前 20 笔流水用于反证「只数快照日之后」——若误把期前流水计入，场外上限会从
    50 放大到 1050，51 最小单位的真差异就会被静默放过。
    """
    pos = Position(
        symbol=symbol,
        name='测试持仓',
        asset_type=asset_type,
        market='CN_A',
        ledger_id=ledger_id,
        family_id=1,
        quantity=Money.shares_to_min_unit(110) + extra_units,
        avg_price=Money.yuan_to_price_units(1.0),
        current_price=Money.yuan_to_price_units(1.0),
        source='manual',
        ownership_status='active',
        snapshot_quantity=Money.shares_to_min_unit(100),
        snapshot_date=pos_snapshot_date,
        snapshot_avg_price=Money.yuan_to_price_units(1.0),
        anchor_kind='external',
    )
    db.add(pos)
    db.flush()
    for day in range(1, 21):
        _add_txn(db, ledger_id, pos.id, symbol, asset_type, 'buy', Money.shares_to_min_unit(1), date(2025, 12, day))
    _add_txn(db, ledger_id, pos.id, symbol, asset_type, 'buy', Money.shares_to_min_unit(10), date(2026, 2, 1))
    return pos


def _add_meta(db, pos, snapshot_date):
    meta = PositionImportMeta(
        position_id=pos.id,
        symbol=pos.symbol,
        ledger_id=pos.ledger_id,
        family_id=1,
        snapshot_date=snapshot_date,
    )
    db.add(meta)
    db.flush()
    return meta


def test_domain_b_skips_otc_tail_diff_within_tolerance(db):
    ledger = _add_ledger(db)
    pos = _anchored_position(db, ledger.id, extra_units=50)  # 0.005 份 = 1 笔上限，含端点
    db.commit()

    run_reconciliation(db, 1, 'B')

    assert db.query(ReconciliationDiscrepancy).filter_by(discrepancy_type='quantity').count() == 0
    # 容差内只是不建卡：不改持仓、不写锚点
    db.refresh(pos)
    assert pos.quantity == Money.shares_to_min_unit(110) + 50
    assert pos.snapshot_quantity == Money.shares_to_min_unit(100)


def test_domain_b_reports_otc_diff_beyond_tolerance(db):
    ledger = _add_ledger(db)
    _anchored_position(db, ledger.id, extra_units=51)
    db.commit()

    run_reconciliation(db, 1, 'B')

    disc = db.query(ReconciliationDiscrepancy).filter_by(discrepancy_type='quantity').one()
    assert disc.diff == 51


def test_domain_b_exchange_tolerance_is_flat_5000(db):
    ledger = _add_ledger(db, name='场内账户')
    _anchored_position(db, ledger.id, symbol='SH600519', asset_type='stock', extra_units=5000)
    db.commit()
    run_reconciliation(db, 1, 'B')
    assert db.query(ReconciliationDiscrepancy).filter_by(discrepancy_type='quantity').count() == 0

    # 同一持仓多 1 个最小单位即超出 0.5 份上限，必须照常建卡
    disc_ledger = _add_ledger(db, name='场内账户2')
    _anchored_position(db, disc_ledger.id, symbol='SH600520', asset_type='stock', extra_units=5001)
    db.commit()
    run_reconciliation(db, 1, 'B')
    disc = db.query(ReconciliationDiscrepancy).filter_by(symbol='SH600520').one()
    assert disc.discrepancy_type == 'quantity' and disc.diff == 5001


def test_consistency_skips_otc_tail_diff_within_tolerance(db):
    ledger = _add_ledger(db)
    pos = _anchored_position(db, ledger.id, extra_units=4)
    _add_meta(db, pos, date(2026, 1, 1))
    db.commit()

    assert get_ledger_snapshot_consistency(db, 1) == []


def test_consistency_reports_otc_tail_diff_beyond_tolerance(db):
    ledger = _add_ledger(db)
    pos = _anchored_position(db, ledger.id, extra_units=51)
    _add_meta(db, pos, date(2026, 1, 1))
    db.commit()

    items = get_ledger_snapshot_consistency(db, 1)
    assert len(items) == 1
    assert items[0]['symbol'] == '020106'
    assert items[0]['diff_qty'] == pytest.approx(0.0051)
