# -*- coding: utf-8 -*-
"""投顾组合行导入（#3647）：balance 入库 + 卖出扣市值。

## 场景

理财通「一起投」组合（如华夏90后浪养老）在导出流水里就是「买入 / 卖出组合」，
没有份额与净值。本文件钉住三件事：

1. **买入**：qty=0 的组合行不被 `regular_field_error` 拦掉（commit 侧对
   balance-only 品类豁免常规数量/价格校验），落成 `valuation_mode='balance'`
   的持仓，市值 = 累计净投入；
2. **卖出**：balance 持仓没有份额，通用卖出路径按份额扣必撞「持仓数量不足」
   转孤儿 → 市值虚高。改按金额从 `market_value_override` 扣（地板 0）；
3. **没归位**：无持仓的组合卖出走孤儿流水，与通用路径口径一致。

## 反向验证就在文件内

`_legacy_regular_check` 是修复前的行为（commit 侧对所有品类跑数量校验）：
组合行 qty=0 会被拒——先断言旧行为确实拒，再断言新行为放行，豁免被删即转红。
"""

from datetime import date
from decimal import Decimal

from app.core.constants import ValuationMode
from app.domains.ledgers.models import Ledger
from app.domains.positions.models import Position
from app.domains.transactions import ledger_guard
from app.domains.transactions.models import Transaction
from app.services.common.import_records import StandardTransactionRecord
from app.services.importer.orchestrator import ImportOrchestrator
from app.services.position.position_sell_import import process_sell_or_withdraw_import


def _ledger(db) -> Ledger:
    ledger = Ledger(name='理财通', ledger_type='licaitong', family_id=1)
    db.add(ledger)
    db.commit()
    return ledger


def _record(ledger, **kwargs) -> StandardTransactionRecord:
    base = dict(
        confirm_date=date(2026, 12, 14),
        account_name='理财通',
        ledger_id=ledger.id,
        business_type='buy',
    )
    base.update(kwargs)
    return StandardTransactionRecord(**base)


def _legacy_regular_check(data: dict) -> str | None:
    """修复前的行为：commit 侧对所有常规品类跑数量/价格校验（无 balance 豁免）。"""
    return ledger_guard.regular_field_error(data, needs_price=True)


def _balance_position(db, ledger_id, *, override=100000, **overrides) -> Position:
    pos = Position(
        symbol='LCT-90后浪',
        name='华夏90后浪养老',
        market='CN_A',
        asset_type='portfolio',
        ledger_id=ledger_id,
        family_id=1,
        quantity=0,
        avg_price=0,
        valuation_mode=ValuationMode.BALANCE.value,
        market_value_override=override,
        value_override_at=date(2026, 12, 13),
    )
    for key, value in overrides.items():
        setattr(pos, key, value)
    db.add(pos)
    db.commit()
    return pos


# ── 反向锚点：旧行为确实拒组合行 ──────────────────────────────────────


def test_legacy_regular_check_rejects_portfolio_row():
    """反向锚点：豁免删掉后组合行会撞「数量必须大于 0」（这条必须一直为真）。"""
    data = {'type': 'portfolio', 'quantity': Decimal('0'), 'avg_price': Decimal('0')}
    assert _legacy_regular_check(data) is not None


# ── 买入：balance 入库 ────────────────────────────────────────────────


def test_portfolio_buy_without_quantity_commits(db):
    ledger = _ledger(db)
    result = ImportOrchestrator(db, family_id=1).commit(
        [
            _record(
                ledger,
                asset_type='portfolio',
                symbol='LCT-90后浪',
                name='华夏90后浪养老',
                amount=Decimal('1000'),
            )
        ]
    )

    assert result['errors'] == []
    assert result['imported'] == 1
    pos = db.query(Position).filter_by(symbol='LCT-90后浪', family_id=1).one()
    assert pos.asset_type == 'portfolio'
    assert pos.valuation_mode == ValuationMode.BALANCE.value
    # 市值 = 累计净投入（分）：1000 元 → 100000 分
    assert pos.market_value_override == 100000
    assert pos.quantity == 0


# ── 卖出：按金额扣减市值 ─────────────────────────────────────────────


def test_balance_sell_deducts_override(db):
    ledger = _ledger(db)
    _balance_position(db, ledger.id, override=100000)
    outcome = process_sell_or_withdraw_import(
        db,
        {
            'type': 'portfolio',
            'symbol': 'LCT-90后浪',
            'name': '华夏90后浪养老',
            'ledger_id': ledger.id,
            'net_amount': Decimal('400'),
            'op_type': 'sell',
            'trade_date': date(2026, 12, 14),
        },
    )

    assert outcome.is_orphan is False
    assert outcome.position is not None
    assert outcome.position.market_value_override == 60000
    db.flush()  # 测试 session autoflush 关闭：pending 流水先落再查
    txn = db.query(Transaction).filter_by(position_id=outcome.position.id, txn_type='sell').one()
    assert txn.amount == 40000
    assert txn.quantity == 0


def test_balance_sell_floors_at_zero(db):
    """卖超市值：扣到 0 为止，不留负市值（结清语义属二期，这里只管钱出去）。"""
    ledger = _ledger(db)
    pos = _balance_position(db, ledger.id, override=10000)
    outcome = process_sell_or_withdraw_import(
        db,
        {
            'type': 'portfolio',
            'symbol': 'LCT-90后浪',
            'ledger_id': ledger.id,
            'net_amount': Decimal('500'),
            'op_type': 'sell',
        },
    )
    assert outcome.is_orphan is False
    assert outcome.position.market_value_override == 0
    db.flush()  # UPDATE 先落盘，refresh 才能读到新值
    db.refresh(pos)
    assert pos.market_value_override == 0


def test_balance_sell_without_position_is_orphan(db):
    """没归位的组合卖出：孤儿流水（与通用卖出路径口径一致），回执可解释。"""
    ledger = _ledger(db)
    outcome = process_sell_or_withdraw_import(
        db,
        {
            'type': 'portfolio',
            'symbol': 'LCT-不存在',
            'ledger_id': ledger.id,
            'net_amount': Decimal('200'),
            'op_type': 'sell',
        },
    )
    assert outcome.is_orphan is True
    assert outcome.position is None
    txn = db.query(Transaction).filter_by(symbol='LCT-不存在', txn_type='sell').one()
    assert txn.entry_status == 'orphan'
    assert txn.amount == 20000


def test_balance_sell_falls_back_to_name_lookup(db):
    """组合卖出行只带名称不带码：按名称兜底关联（#1920 同款口径）。"""
    ledger = _ledger(db)
    _balance_position(db, ledger.id, override=80000)
    outcome = process_sell_or_withdraw_import(
        db,
        {
            'type': 'portfolio',
            'symbol': '',
            'name': '华夏90后浪养老',
            'ledger_id': ledger.id,
            'net_amount': Decimal('300'),
            'op_type': 'sell',
        },
    )
    assert outcome.is_orphan is False
    assert outcome.position.market_value_override == 50000


# ── 回归（2026-12-31 理财通组合导入 500）───────────────────────────────


def test_portfolio_import_with_stale_otc_venue_merges_without_error(db):
    """理财通组合行带 venue='OTC' 重复导入：合并到既有持仓，不触发 500。

    事故形态：解析器整份声明 venue=OTC，组合行（portfolio 是无场所实体）仍带着它；
    `_find_existing_position` 按 OTC 过滤掉 portfolio 行 ⇒ 查不到既有持仓 ⇒ 新建撞
    `uq_positions_ledger_symbol_norm` ⇒ 旧代码在 begin_nested 里 db.rollback() 把事务
    上下文关掉，下一条查询抛 "Can't operate on closed transaction inside context manager"。
    """
    ledger = _ledger(db)
    orch = ImportOrchestrator(db, family_id=1)
    rows = [
        {
            'symbol': 'LCT-90后浪',
            'name': '华夏90后浪养老',
            'type': 'portfolio',
            'venue': 'OTC',  # 解析器脏值，确认入口必须清掉
            'op_type': 'buy',
            'confirm_date': '2026-12-14',
            'amount': 1000,
            'ledger_id': ledger.id,
            'account_name': '理财通',
            'source': 'licaitong_fund',
        },
        {
            'symbol': 'LCT-90后浪',
            'name': '华夏90后浪养老',
            'type': 'portfolio',
            'venue': 'OTC',
            'op_type': 'buy',
            'confirm_date': '2026-12-15',
            'amount': 500,
            'ledger_id': ledger.id,
            'account_name': '理财通',
            'source': 'licaitong_fund',
        },
    ]
    result = orch.commit_from_preview(rows)

    assert result['errors'] == []
    assert result['imported'] == 2
    pos = db.query(Position).filter_by(symbol='LCT-90后浪', family_id=1).one()
    assert pos.asset_type == 'portfolio'
    assert pos.valuation_mode == ValuationMode.BALANCE.value
    assert pos.market_value_override == 150000


def test_savepoint_conflict_adopts_without_closing_outer_transaction(db):
    """_unique 冲突在 begin_nested 内转 upsert：不再 db.rollback() 关掉外层上下文。"""
    from app.core.venues import NO_VENUE
    from app.services.position.position_buy_command import BuyIntent, _create_position_row

    ledger = _ledger(db)
    existing = _balance_position(db, ledger.id, override=100000)
    existing.symbol = 'LCT-90后浪'
    existing.source = 'licaitong_fund'
    db.commit()

    data = {
        'symbol': 'LCT-90后浪',
        'name': '华夏90后浪养老',
        'market': 'CN_A',
        'type': 'portfolio',
        'venue': NO_VENUE,
        'ledger_id': ledger.id,
        'family_id': 1,
        'amount': Decimal('300'),
        'confirm_date': date(2026, 12, 15),
        'source': 'licaitong_fund',
    }
    intent = BuyIntent(
        symbol='LCT-90后浪',
        asset_type='portfolio',
        venue=NO_VENUE,
        ledger_id=ledger.id,
        family_id=1,
        op_type='buy',
        mode='balance',
        is_balance=True,
        nav_pending=False,
        shares_manual=False,
        nav_date_extra='',
        effective_confirm_date=date(2026, 12, 15),
        qty_units=0,
        price_units=0,
        amount_cents=30000,
        existing=None,  # 强制走新建路径，模拟「查重漏掉」后的唯一约束冲突
    )
    with db.begin_nested():
        pos, _is_new = _create_position_row(db, data, intent)
        # 修复前：上一行内部 db.rollback() 关掉上下文，此处查询直接 InvalidRequestError
        assert db.query(Position).filter_by(id=pos.id).one().id == existing.id
    assert pos.market_value_override == 130000
