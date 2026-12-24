# -*- coding: utf-8 -*-
"""流水同步（#3326）回归网：映射口径 + 幂等 + 落库闭环。

判据分三层，任何一层静默失效都会让用户在账本里看到错的数字：

1. **映射**：六个股票操作名 / 六个基金操作名逐一映射到本地业务类型；金额口径
   （``entryMoney`` 不含费）、价格反算（基金 ``transAmount / transCount``）、
   现金类（派息/缴税）不带数量 —— 这些一旦错了，账本数字会很自然地错。
2. **幂等**：上游没有流水号，重跑同一区间绝不能多记。同指纹行必须折叠成一条
   （加 ``#2`` 后缀放行同一笔两遍是 P0）；本地已有的（含**手工录入、无 hash**
   的那些）要标重复。
3. **落库闭环**：预览行喂给 ``commit_import_rows`` 之后，``transactions`` 与
   ``positions`` 的实际数值必须与上游一致；再跑一次必须一行不增。
"""

import json
from datetime import date, datetime
from types import SimpleNamespace

import pytest
from cryptography.fernet import Fernet

from app.domains.ledgers.models import Ledger
from app.domains.transactions.models import Transaction
from app.services.importer import mcp_flow
from app.services.importer.mcp_flow import (
    MODE_HISTORY,
    MODE_OPENING,
    FlowPreviewError,
    assign_hashes,
    commit_flows,
    flow_policy,
    map_fund_row,
    map_stock_row,
    mark_duplicates,
    opening_rows,
    preview_flows,
)
from app.services.importer.mcp_flow_redeem import fold_bond_redemptions
from app.services.importer.orchestrator_commit import KEEP_HASH_SUFFIX
from app.services.mcp import sync_flow
from app.services.mcp.user_credentials import save_static_token


@pytest.fixture(autouse=True)
def credential_key(monkeypatch):
    monkeypatch.setenv('MCP_CREDENTIAL_KEY', Fernet.generate_key().decode('ascii'))
    monkeypatch.setenv('MCP_CREDENTIAL_KEY_VERSION', '1')


@pytest.fixture(autouse=True)
def ledger(db):
    """落点账本（id=11，family 1）：所有落库断言都在这一个账本里数。"""
    row = Ledger(id=11, name='同花顺同步', ledger_type='stock', family_id=1)
    db.add(row)
    db.commit()
    return 11


@pytest.fixture
def tzzb_key(db):
    save_static_token(1, 'tzzb', 'user-key-1')


@pytest.fixture
def no_backfill(monkeypatch):
    """落库后的名录/行业补录会起后台线程联网，测试里一律掐掉。"""
    monkeypatch.setattr('app.services.importer.import_entry.trigger_catalog_backfill_async', lambda *a, **k: False)
    monkeypatch.setattr('app.services.importer.import_entry.trigger_industry_map_backfill_async', lambda *a, **k: False)


# ── 上游行样本（真机字段形状，数值取自 2026-11-29 采样）──
_STOCK_ROWS = {
    '买入': {
        'accountType': '1',
        'stockCode': '159316',
        'stockName': '创新药E',
        'entryPrice': '0.9600',
        'entryCost': '3360.0000',
        'entryCount': '3500',
        'entryMoney': '3360.0000',
        'entryDate': '2026-11-20',
        'opName': '买入',
        'transferFee': '0.4000',
        'commission': '0.4000',
        'feeTotal': '0.4000',
    },
    '卖出': {
        'stockCode': '123088',
        'stockName': '威唐转债',
        'entryPrice': '114.5500',
        'entryCost': '9164.0000',
        'entryCount': '80',
        'entryMoney': '9164.0000',
        'entryDate': '2026-11-18',
        'opName': '卖出',
        'feeTotal': '0.4600',
    },
    '派息': {
        'stockCode': '002311',
        'stockName': '海大集团',
        'entryPrice': '',
        'entryCost': '30.0000',
        'entryCount': '',
        'entryMoney': '30.0000',
        'entryDate': '2026-09-16',
        'opName': '派息',
        'feeTotal': '0',
    },
    '缴税': {
        'stockCode': '002311',
        'stockName': '海大集团',
        'entryPrice': '0.0000',
        'entryCost': '3.0000',
        'entryCount': '0',
        'entryMoney': '3.0000',
        'entryDate': '2026-10-28',
        'opName': '缴税',
        'feeTotal': '0',
    },
    '转入': {
        'stockCode': '603327',
        'stockName': '福蓉科技',
        'entryPrice': '8.1700',
        'entryCost': '0.0000',
        'entryCount': '1591',
        'entryMoney': '0.0000',
        'entryDate': '2026-01-26',
        'opName': '转入',
        'feeTotal': '0',
    },
    '转出': {
        'stockCode': '113672',
        'stockName': '福蓉转债',
        'entryPrice': '0.0000',
        'entryCost': '0.0000',
        'entryCount': '130',
        'entryMoney': '0.0000',
        'entryDate': '2026-01-26',
        'opName': '转出',
        'feeTotal': '0',
    },
}


def _map_stock(op_name, *, ledger_id=11, account_name='股票账户'):
    return map_stock_row(_STOCK_ROWS[op_name], account_name=account_name, ledger_id=ledger_id, provider='tzzb')


# ───────────────────────── 1. 映射 ─────────────────────────
def test_stock_buy_keeps_amount_net_of_fee():
    """``entryMoney`` 是不含费的成交金额：3500 × 0.96 = 3360，手续费 0.40 另记。

    如果实现把 fee 加进 amount（或从 amount 里扣），持仓成本与现金流会同时偏。
    """
    row = _map_stock('买入')
    assert (row['op_type'], row['type'], row['symbol']) == ('buy', 'etf', 'SZ159316')
    assert row['quantity'] == 3500.0
    assert row['price'] == 0.96
    assert row['amount'] == 3360.0
    assert row['fee'] == 0.4
    assert row['trade_date'] == '2026-11-20'
    assert row['error'] is None


def test_stock_sell_is_converted_bond():
    row = _map_stock('卖出')
    assert (row['op_type'], row['type'], row['symbol']) == ('sell', 'bond', 'SZ123088')


@pytest.mark.parametrize(
    ('op_name', 'op_type'),
    [('派息', 'dividend_cash'), ('缴税', 'tax')],
)
def test_cash_only_ops_have_no_quantity_or_price(op_name, op_type):
    """派息 / 缴税在上游没有数量与价格（空串）；带上 0 以外的数量会让持仓凭空增减。"""
    row = _map_stock(op_name)
    assert row['op_type'] == op_type
    assert row['quantity'] == 0.0
    assert row['price'] == 0.0
    assert row['amount'] == 30.0 or row['amount'] == 3.0


@pytest.mark.parametrize(('op_name', 'op_type'), [('转入', 'deposit'), ('转出', 'withdraw')])
def test_share_moves_have_no_cash_amount(op_name, op_type):
    """股份转入/转出只有份额、没有成交金额（真机 entryMoney = 0）。"""
    row = _map_stock(op_name)
    assert row['op_type'] == op_type
    assert row['quantity'] > 0
    assert row['amount'] == 0.0
    assert row['fee'] == 0.0


def test_buy_with_empty_entry_money_derives_amount_from_quantity_and_price():
    """``entryMoney`` 空串 ⇒ 用 数量×单价 补成交额（2026-11-30 真机：南方原油 79 份 @1.26）。

    当成 0 落库就是「零元买入」：份额进了持仓、现金没出去，资产凭空变多。
    """
    raw = dict(_STOCK_ROWS['买入'], entryPrice='1.2600', entryCount='79', entryMoney='')
    row = map_stock_row(raw, account_name='股票账户', ledger_id=11, provider='tzzb')
    assert row['error'] is None
    assert row['quantity'] == 79.0 and row['price'] == 1.26
    assert row['amount'] == pytest.approx(99.54)


def test_sell_with_empty_price_derives_price_from_amount_and_quantity():
    """单价空、金额在 ⇒ 单价按 金额÷数量 反算（恒等式，不是猜）。"""
    raw = dict(_STOCK_ROWS['卖出'], entryPrice='', entryMoney='9164.0000', entryCount='80')
    row = map_stock_row(raw, account_name='股票账户', ledger_id=11, provider='tzzb')
    assert row['error'] is None
    assert row['price'] == pytest.approx(114.55)
    assert row['amount'] == pytest.approx(9164.0)


def test_sell_with_only_amount_is_flagged_instead_of_zero_share_sell():
    """只有金额、没有数量与单价（真机：龙大转债卖出 ¥12430）⇒ 预览里就标「无法导入」。

    落库侧「数量必须大于 0」只会在提交时拒绝，用户却先看到「新增」并把它勾上。
    """
    raw = dict(_STOCK_ROWS['卖出'], entryPrice='', entryCount='', entryMoney='12430.00')
    row = map_stock_row(raw, account_name='股票账户', ledger_id=11, provider='tzzb')
    assert row['error'] and '零份额成交' in row['error']
    assert row['quantity'] == 0.0


def test_buy_without_price_and_amount_is_flagged():
    """数量在、单价与金额都缺 ⇒ 成本算不出来，同样在预览里标错。"""
    raw = dict(_STOCK_ROWS['买入'], entryPrice='', entryMoney='')
    row = map_stock_row(raw, account_name='股票账户', ledger_id=11, provider='tzzb')
    assert row['error'] and '单价' in row['error']


def test_unknown_op_name_becomes_error_row_not_silent_drop():
    """上游新出现的操作名必须出现在预览里（带原文），否则用户以为那段没有交易。"""
    raw = dict(_STOCK_ROWS['买入'], opName='证券质押')
    row = map_stock_row(raw, account_name='股票账户', ledger_id=11, provider='tzzb')
    assert row['error'] and '证券质押' in row['error']
    assert row['op_type'] == ''


def test_unparsable_date_becomes_error_row():
    raw = dict(_STOCK_ROWS['买入'], entryDate='2026/11/20')
    row = map_stock_row(raw, account_name='股票账户', ledger_id=11, provider='tzzb')
    assert row['error'] and '2026/11/20' in row['error']


def test_ruzhang_op_maps_to_buy_with_cost_from_face_value():
    """「入账」= 新债中签/配售入账：数量 10、面值 100、金额 0，应记成买入（金额补齐 1000）。"""
    raw = dict(
        _STOCK_ROWS['买入'],
        opName='入账',
        stockCode='113691',
        stockName='和邦转债',
        entryDate='2024-11-18',
        entryPrice='100.0000',
        entryCount='10',
        entryMoney='0.0000',
        entryCost='0.0000',
        feeTotal='0.0000',
    )
    row = map_stock_row(raw, account_name='股票账户', ledger_id=11, provider='tzzb')
    assert row['error'] is None
    assert row['op_type'] == 'buy'
    assert (row['quantity'], row['price'], row['amount']) == (10.0, 100.0, 1000.0)


def _redemption_pair():
    share_leg = dict(
        _STOCK_ROWS['卖出'],
        opName='卖出',
        stockCode='128119',
        stockName='龙大转债',
        entryDate='2026-07-16',
        entryCount='110',
        entryPrice='0.0000',
        entryMoney='0.0000',
        feeTotal='0',
    )
    cash_leg = dict(
        share_leg,
        entryCount='0',
        entryPrice='0.0000',
        entryMoney='12430.0000',
        feeTotal='0.0000',
    )
    return share_leg, cash_leg


def test_bond_redemption_pair_folds_to_one_bond_redeem_row():
    """到期兑付：上游拆成「份额腿(110@0) + 现金腿(12430)」，合并成一条债券兑付。"""
    share_leg, cash_leg = _redemption_pair()
    folded = fold_bond_redemptions([share_leg, cash_leg])
    assert len(folded) == 1
    row = map_stock_row(folded[0], account_name='股票账户', ledger_id=11, provider='tzzb')
    assert row['error'] is None
    assert row['op_type'] == 'bond_redeem'
    assert row['quantity'] == pytest.approx(110.0)
    assert row['price'] == pytest.approx(113.0)
    assert row['amount'] == pytest.approx(12430.0)


def test_bond_share_leg_without_cash_leg_is_kept_as_is():
    """配不上现金腿的零价份额腿（可能是转股）原样保留，不猜成兑付。"""
    share_leg, _cash_leg = _redemption_pair()
    folded = fold_bond_redemptions([share_leg])
    assert len(folded) == 1
    assert folded[0]['opName'] == '卖出'
    row = map_stock_row(folded[0], account_name='股票账户', ledger_id=11, provider='tzzb')
    assert row['op_type'] == 'sell'
    assert row['quantity'] == pytest.approx(110.0)


def test_error_row_carries_raw_upstream_fields():
    """错误行要带出上游原始数据，用户才能查看「这条到底是什么数据」。"""
    raw = dict(_STOCK_ROWS['买入'], opName='证券质押', entryCount='500', entryMoney='123.45')
    row = map_stock_row(raw, account_name='股票账户', ledger_id=11, provider='tzzb')
    assert row['raw']['opName'] == '证券质押'
    assert row['raw']['entryCount'] == '500'
    assert row['raw']['entryMoney'] == '123.45'
    assert row['raw']['stockCode'] == '159316'


def test_zero_quantity_zero_amount_row_explains_no_data_to_import():
    """转入占位行（数量 0、金额 0）不是「零份额成交」，而是没有可导入的数据。"""
    raw = dict(
        _STOCK_ROWS['转入'],
        stockCode='404002',
        stockName='新代码',
        entryDate='2023-10-16',
        entryCount='0',
        entryPrice='0.0000',
        entryMoney='0.0000',
    )
    row = map_stock_row(raw, account_name='股票账户', ledger_id=11, provider='tzzb')
    assert row['error'] and '数量与金额都是 0' in row['error']
    assert row['raw']['stockCode'] == '404002'


def test_fund_price_is_derived_from_amount_over_shares():
    """基金流水没有价格列：3000.00 元 / 3591.52 份 = 0.8353（四位小数）。"""
    raw = {
        'accountName': '稳稳的幸福',
        'fundCode': '018550',
        'fundName': '金鹰研究驱动混合C',
        'transAmount': '3000.00',
        'transCount': '3591.52',
        'confirmDate': '2026-11-23',
        'opName': '申购',
    }
    row = map_fund_row(raw, account_name='手工基金', ledger_id=11, provider='tzzb')
    assert (row['op_type'], row['type'], row['symbol']) == ('buy', 'fund', '018550')
    assert row['price'] == 0.8353
    assert row['quantity'] == 3591.52
    assert row['amount'] == 3000.0


@pytest.mark.parametrize(
    ('op_name', 'op_type'),
    [('赎回', 'sell'), ('现价分红', 'dividend_cash'), ('分红再投', 'dividend_reinvest'), ('基金转换出', 'sell')],
)
def test_fund_op_names_map_to_local_business_types(op_name, op_type):
    raw = {
        'fundCode': '014847',
        'fundName': '博时恒乐债券C',
        'transAmount': '100',
        'transCount': '10',
        'confirmDate': '2026-11-09',
        'opName': op_name,
    }
    assert map_fund_row(raw, account_name='手工基金', ledger_id=11, provider='tzzb')['op_type'] == op_type


# ───────────────────────── 2. 幂等 ─────────────────────────
def test_same_fingerprint_rows_are_collapsed():
    """P0：上游同形行不能靠 #2 后缀变成两笔，也不能静默删——标注可见（#3448 语义）。

    默认不落库（``is_duplicate``），但预览里能看见「这条被挡了、为什么」；
    用户确认是两笔可勾选保留（``keep_duplicate``），落库走 ``:keep`` 后缀。
    """
    rows = [_map_stock('买入') for _ in range(3)]
    base = rows[0]['import_hash']
    assign_hashes(rows)
    assert [r['import_hash'] for r in rows] == [base, base, base]
    assert rows[0]['is_duplicate'] is False
    assert all(r['is_duplicate'] is True for r in rows[1:])
    assert all(r.get('duplicate_reason') for r in rows[1:])


def test_kept_fingerprint_sibling_commits_with_keep_suffix(db, no_backfill):
    """同形折叠行被用户勾选保留：同批 fp 与 fp:keep 各落一笔，绕开唯一索引。"""
    row = _map_stock('买入')
    assign_hashes([row])
    sibling = dict(row, is_duplicate=True, keep_duplicate=True)
    result = _commit([row, sibling])
    assert result['imported'] == 2, result
    db.expire_all()
    hashes = sorted(h for (h,) in db.query(Transaction.import_hash).filter(Transaction.ledger_id == 11).all())
    assert hashes == [row['import_hash'], row['import_hash'] + KEEP_HASH_SUFFIX]


def test_distinct_fingerprint_rows_are_kept():
    rows = [_map_stock('买入'), _map_stock('卖出')]
    before = [r['import_hash'] for r in rows]
    assign_hashes(rows)
    assert [r['import_hash'] for r in rows] == before


def test_commit_rejects_duplicate_hashes_in_one_batch():
    """即使客户端改回重复 hash，提交入口也要拒绝，不能靠编排层去重兜底。"""
    row = _map_stock('买入')
    with pytest.raises(FlowPreviewError, match='重复指纹'):
        commit_flows([row, dict(row)], 1)


def test_existing_hash_is_marked_duplicate(db):
    rows = [_map_stock('买入')]
    db.add(
        Transaction(
            ledger_id=11,
            family_id=1,
            symbol='SZ159316',
            asset_type='etf',
            txn_type='buy',
            trade_date=datetime(2026, 11, 20),
            quantity=35000000,
            price=9600,
            amount=336000,
            import_hash=rows[0]['import_hash'],
        )
    )
    db.commit()

    mark_duplicates(db, 11, rows)
    assert rows[0]['is_duplicate'] is True


def test_manual_row_without_hash_is_marked_near_duplicate(db):
    """手工录过的同标的同日同方向流水没有 import_hash，指纹看不见它 —— 靠金额近似兜住。"""
    rows = [_map_stock('买入')]
    db.add(
        Transaction(
            ledger_id=11,
            family_id=1,
            symbol='SZ159316',
            asset_type='etf',
            txn_type='buy',
            trade_date=datetime(2026, 11, 20),
            quantity=35000000,
            price=9600,
            amount=336000,  # 3360 元，与上游一致
        )
    )
    db.commit()

    mark_duplicates(db, 11, rows)
    assert rows[0]['is_duplicate'] is True


def test_row_with_only_confirm_date_is_marked_duplicate(db):
    """历史导入只填确认日、``trade_date`` 是 NULL（真实库账本 12 有 1,465 笔）。

    按 ``trade_date`` 建索引时这类行永远对不上，同一笔会被再导一遍——判据必须走
    有效日（COALESCE(trade_date, confirm_date)）。
    """
    rows = [_map_stock('买入')]
    db.add(
        Transaction(
            ledger_id=11,
            family_id=1,
            symbol='SZ159316',
            asset_type='etf',
            txn_type='buy',
            trade_date=None,
            confirm_date=date(2026, 11, 20),
            quantity=35000000,
            price=9600,
            amount=336000,  # 3360 元，与上游一致
        )
    )
    db.commit()

    mark_duplicates(db, 11, rows)
    assert rows[0]['is_duplicate'] is True


def test_same_symbol_other_day_is_not_duplicate(db):
    rows = [_map_stock('买入')]
    db.add(
        Transaction(
            ledger_id=11,
            family_id=1,
            symbol='SZ159316',
            asset_type='etf',
            txn_type='buy',
            trade_date=datetime(2026, 11, 19),  # 前一天
            quantity=35000000,
            price=9600,
            amount=336000,
        )
    )
    db.commit()

    mark_duplicates(db, 11, rows)
    assert rows[0]['is_duplicate'] is False


def test_rows_in_other_ledger_do_not_count_as_duplicate(db):
    """别的账本有同一笔不算重复：流水按账本隔离，跨账本比对会把新账本的第一笔吞掉。"""
    other = Ledger(id=12, name='另一个账本', ledger_type='stock', family_id=1)
    db.add(other)
    db.add(
        Transaction(
            ledger_id=12,
            family_id=1,
            symbol='SZ159316',
            asset_type='etf',
            txn_type='buy',
            trade_date=datetime(2026, 11, 20),
            quantity=35000000,
            price=9600,
            amount=336000,
            import_hash=_map_stock('买入')['import_hash'],
        )
    )
    db.commit()

    rows = [_map_stock('买入')]
    mark_duplicates(db, 11, rows)
    assert rows[0]['is_duplicate'] is False


# ───────────────────────── 3. 落库闭环 ─────────────────────────
def _commit(rows):
    """走生产入口 ``commit_flows``（含账本归属校验 + 落库后打来源标记）。"""
    from app.services.importer.mcp_flow import commit_flows

    return commit_flows(rows, 1)


def test_preview_rows_commit_and_rerun_is_idempotent(db, no_backfill):
    """预览行 → 落库 → 再落一次：第二次必须全 skip，账本数字不动。"""
    rows = [_map_stock('买入'), _map_stock('卖出')]
    assign_hashes(rows)

    first = _commit(rows)
    assert first['imported'] == 2, first

    db.expire_all()
    buy = db.query(Transaction).filter(Transaction.ledger_id == 11, Transaction.txn_type == 'buy').one()
    # 单位：数量万分之、价格万分之、金额与费用「分」
    assert (buy.quantity, buy.price, buy.amount, buy.fee) == (35000000, 9600, 336000, 40)
    assert buy.import_hash and buy.source == 'ths_stock'
    assert buy.symbol_norm.startswith('EXCHANGE:')

    second = _commit(rows)
    assert second['imported'] == 0, second
    assert second['skipped'] == 2, second
    assert db.query(Transaction).filter(Transaction.ledger_id == 11).count() == 2


def test_committed_buy_creates_position_with_upstream_cost(db, no_backfill):
    from app.domains.positions.models import Position

    rows = [_map_stock('买入')]
    assign_hashes(rows)
    _commit(rows)

    db.expire_all()
    position = db.query(Position).filter(Position.ledger_id == 11).one()
    assert position.symbol == 'SZ159316'
    assert position.quantity == 35000000
    assert position.avg_price == 9600


def test_identical_rows_land_once(db, no_backfill):
    """P0：同指纹三行只落一笔；重跑同一批仍然一笔不增。"""
    rows = [_map_stock('买入') for _ in range(3)]
    assign_hashes(rows)
    first = _commit(rows)
    assert first['imported'] == 1, first

    db.expire_all()
    assert db.query(Transaction).filter(Transaction.ledger_id == 11).count() == 1
    second = _commit(rows)
    assert second['imported'] == 0


def test_commit_skips_trade_already_recorded_with_only_confirm_date(db, no_backfill):
    """提交前的最后一道闸：库里已有同一笔（哪怕只有确认日、没有指纹）就不再写。

    真机事故：账本 12 的 411 笔交易在 2026-08-29/11-02 已录入（trade_date 为 NULL），
    11-30 的流水同步按 trade_date 比对不到，全部又写了一遍，持仓成倍虚高。
    """
    db.add(
        Transaction(
            ledger_id=11,
            family_id=1,
            symbol='SZ159316',
            asset_type='etf',
            txn_type='buy',
            trade_date=None,
            confirm_date=date(2026, 11, 20),
            quantity=35000000,
            price=9600,
            amount=336000,
        )
    )
    db.commit()

    rows = [_map_stock('买入')]
    assign_hashes(rows)
    result = _commit(rows)

    assert result['imported'] == 0, result
    db.expire_all()
    assert db.query(Transaction).filter(Transaction.ledger_id == 11).count() == 1


# ───────────────────────── 4. 期初建仓 ─────────────────────────
_HOLDINGS = [
    {
        'code': '159316',
        'name': '创新药E',
        'quantity': 13500.0,
        'costPrice': 1.01,
        'currentPrice': 1.02,
        'marketValue': 13770.0,
    },
    {
        'code': '600745',
        'name': '*ST闻泰',
        'quantity': 500.0,
        'costPrice': 9.8,
        'currentPrice': 9.5,
        'marketValue': 4750.0,
    },
]


def test_opening_rows_are_deposits_at_upstream_cost():
    rows = opening_rows(_HOLDINGS, account_name='股票账户', ledger_id=11, as_of='2026-11-29', provider='tzzb')
    assert [r['op_type'] for r in rows] == ['deposit', 'deposit']
    assert [r['quantity'] for r in rows] == [13500.0, 500.0]
    assert [r['price'] for r in rows] == [1.01, 9.8]
    # 金额 = 份额 × 成本（元，两位小数）
    assert rows[0]['amount'] == 13635.0
    assert all(r['error'] is None for r in rows)
    assert all(r['flow_mode'] == MODE_OPENING for r in rows)


def test_flow_policy_offers_opening_only_for_empty_ledger(db):
    """空账本默认期初建仓（历史流水可备选）；有流水或持仓的账本只剩历史流水。"""
    empty = flow_policy(1, 11)
    assert empty == {
        'ledger': {'id': 11, 'name': '同花顺同步'},
        'ledger_empty': True,
        'opening_date': None,
        'default_mode': MODE_OPENING,
        'modes': [MODE_OPENING, MODE_HISTORY],
    }

    db.add(
        Transaction(
            ledger_id=11,
            family_id=1,
            symbol='SZ159316',
            asset_type='etf',
            txn_type='buy',
            trade_date=datetime(2026, 11, 20),
            quantity=35000000,
            price=9600,
            amount=336000,
        )
    )
    db.commit()

    non_empty = flow_policy(1, 11)
    assert non_empty['ledger_empty'] is False
    assert non_empty['default_mode'] == MODE_HISTORY
    assert non_empty['modes'] == [MODE_HISTORY]


def test_flow_policy_returns_none_for_foreign_or_missing_ledger(db):
    from app.domains.families.models import Family

    db.add(Family(id=99, name='别家'))
    db.commit()
    assert flow_policy(1, 9999) is None


def test_preview_opening_rejected_on_non_empty_ledger(fake_upstream, tzzb_key, db):
    """非空账本不能期初建仓：deposit 会叠加到现有持仓，份额与成本被再记一遍。"""
    db.add(
        Transaction(
            ledger_id=11,
            family_id=1,
            symbol='SZ159316',
            asset_type='etf',
            txn_type='buy',
            trade_date=datetime(2026, 11, 20),
            quantity=35000000,
            price=9600,
            amount=336000,
        )
    )
    db.commit()
    with pytest.raises(FlowPreviewError, match='已有流水或持仓'):
        preview_flows('tzzb', 1, account=_STOCK_ACCOUNT, ledger_id=11, mode=MODE_OPENING, as_of='2026-11-29')
    assert fake_upstream['calls'] == []


def test_commit_rejects_opening_rows_on_non_empty_ledger(db, no_backfill):
    """即使预览行被直接回传，非空账本上的期初建仓行也不得落库。"""
    rows = opening_rows(_HOLDINGS, account_name='股票账户', ledger_id=11, as_of='2026-11-29', provider='tzzb')
    assign_hashes(rows)
    db.add(
        Transaction(
            ledger_id=11,
            family_id=1,
            symbol='SZ159316',
            asset_type='etf',
            txn_type='buy',
            trade_date=datetime(2026, 11, 20),
            quantity=35000000,
            price=9600,
            amount=336000,
        )
    )
    db.commit()

    with pytest.raises(FlowPreviewError, match='已有流水或持仓'):
        _commit(rows)
    db.expire_all()
    assert db.query(Transaction).filter(Transaction.ledger_id == 11).count() == 1


def test_opening_fingerprint_does_not_depend_on_as_of():
    """换一天再点一次期初建仓不能多出一笔 —— 指纹里带日期就等于每天新建仓。"""
    a = opening_rows(_HOLDINGS, account_name='股票账户', ledger_id=11, as_of='2026-11-29', provider='tzzb')
    b = opening_rows(_HOLDINGS, account_name='股票账户', ledger_id=11, as_of='2026-12-05', provider='tzzb')
    assert [r['import_hash'] for r in a] == [r['import_hash'] for r in b]


def test_opening_row_with_zero_cost_is_flagged():
    rows = opening_rows(
        [{'code': '603327', 'name': '福蓉科技', 'quantity': 1591.0, 'costPrice': 0.0}],
        account_name='股票账户',
        ledger_id=11,
        as_of='2026-11-29',
        provider='tzzb',
    )
    assert rows[0]['error'] and '成本价为 0' in rows[0]['error']


def test_opening_commit_marks_ledger_and_blocks_overlapping_history(fake_upstream, tzzb_key, db, no_backfill):
    """期初建仓后不能回放建仓日及以前的历史流水（否则份额/成本再叠一倍）。

    真库账本 34 实测：先导期初建仓（30 只持仓）再导 2023~2026 历史流水，持仓
    数量翻倍。建仓日及以前的成交已经体现在期初持仓里，服务端必须按标记拦截；
    建仓日之后的增量成交仍允许导入。
    """
    rows = opening_rows(_HOLDINGS, account_name='股票账户', ledger_id=11, as_of='2026-11-29', provider='tzzb')
    assign_hashes(rows)
    result = _commit(rows)
    assert result['imported'] == 2, result

    db.expire_all()
    txns = db.query(Transaction).filter(Transaction.ledger_id == 11).all()
    assert len(txns) == 2
    assert all('"flow_mode": "opening"' in (t.extra or '') for t in txns)

    policy = flow_policy(1, 11)
    assert policy['ledger_empty'] is False
    assert policy['opening_date'] == '2026-11-29'
    assert policy['modes'] == [MODE_HISTORY]

    # 预览：区间覆盖建仓日 → 直接拒绝，且不触上游
    with pytest.raises(FlowPreviewError, match='期初建仓'):
        preview_flows(
            'tzzb', 1, account=_STOCK_ACCOUNT, ledger_id=11, start='2026-11-01', end='2026-11-29', as_of='2026-12-05'
        )
    assert fake_upstream['calls'] == []

    # 落库：即使客户端绕过预览直接回传旧行，建仓日及以前的成交也拒绝
    old_row = map_stock_row(
        {**_STOCK_ROWS['买入'], 'entryDate': '2026-11-20'},
        account_name='股票账户',
        ledger_id=11,
        provider='tzzb',
    )
    assign_hashes([old_row])
    with pytest.raises(FlowPreviewError, match='期初建仓'):
        _commit([old_row])

    # 建仓日之后的增量成交允许导入
    new_row = map_stock_row(
        {**_STOCK_ROWS['买入'], 'entryDate': '2026-11-30'},
        account_name='股票账户',
        ledger_id=11,
        provider='tzzb',
    )
    assign_hashes([new_row])
    assert _commit([new_row])['imported'] == 1


# ───────────────────────── 5. 预览入口（协议桩）─────────────────────────
def _fake_response(payload, status=200):
    return SimpleNamespace(
        status_code=status,
        headers={'content-type': 'application/json'},
        text=json.dumps(payload),
        json=lambda: payload,
    )


def _call_result(obj) -> dict:
    return {'result': {'isError': False, 'content': [{'type': 'text', 'text': json.dumps(obj)}]}}


@pytest.fixture
def fake_upstream(monkeypatch):
    """只桩 ``tools/call``：按工具名返回配置的载荷，并记下每次请求的参数。"""
    calls: list = []
    box: dict = {'responses': {}, 'pages': None}

    def factory(provider, token, route=None):
        def post(payload, sid):
            method = payload.get('method')
            if method == 'initialize':
                return SimpleNamespace(status_code=200, headers={}, text='{}', json=lambda: {'result': {}})
            if method == 'notifications/initialized':
                return SimpleNamespace(status_code=200, headers={}, text='', json=lambda: {})
            name = payload['params']['name']
            args = payload['params']['arguments']
            calls.append({'tool': name, 'args': args})
            if name == mcp_flow.MONEY_TOOL and box['pages']:
                return _fake_response(_call_result(box['pages'][int(args['page']) - 1]))
            resp = box['responses'].get(name)
            if resp is None:
                raise AssertionError(f'桩未配置工具 {name}')
            return _fake_response(_call_result(resp))

        return post

    monkeypatch.setattr(sync_flow, '_post_factory', factory)
    return {'calls': calls, 'box': box}


_STOCK_ACCOUNT = {'group': 'fund_key', 'id': '80381665', 'name': '股票账户', 'param': 'fundKey'}


def test_preview_follows_max_page_and_sends_blank_unused_keys(fake_upstream, tzzb_key):
    """翻页以 ``maxPage`` 为准；未用的账户键必须**传空串**（上游 schema required）。"""
    fake_upstream['box']['pages'] = [
        {'page': 1, 'count': 200, 'maxPage': 2, 'list': [_STOCK_ROWS['买入']]},
        {'page': 2, 'count': 200, 'maxPage': 2, 'list': [_STOCK_ROWS['卖出']]},
    ]
    preview_flows('tzzb', 1, account=_STOCK_ACCOUNT, ledger_id=11, start='2026-01-01', end='2026-11-29')

    pages = [c['args']['page'] for c in fake_upstream['calls'] if c['tool'] == mcp_flow.MONEY_TOOL]
    assert pages == ['1', '2']
    first = fake_upstream['calls'][0]['args']
    assert first['fundKey'] == '80381665'
    assert first['rzrqFundKey'] == '' and first['manualId'] == ''
    assert first['startDate'] == '20260101' and first['endDate'] == '20261129'


def test_preview_rejects_unknown_mode(fake_upstream, tzzb_key):
    with pytest.raises(FlowPreviewError):
        preview_flows('tzzb', 1, account=_STOCK_ACCOUNT, ledger_id=11, mode='whatever')


def test_preview_rejects_missing_account(fake_upstream, tzzb_key):
    with pytest.raises(FlowPreviewError):
        preview_flows('tzzb', 1, account={'group': 'fund_key'}, ledger_id=11)


def test_preview_rejects_unknown_ledger(fake_upstream, tzzb_key):
    with pytest.raises(FlowPreviewError):
        preview_flows('tzzb', 1, account=_STOCK_ACCOUNT, ledger_id=9999)


def test_preview_writes_nothing(fake_upstream, tzzb_key, db):
    """预览是只读的：接口跑完 transactions / positions 一行不增。"""
    fake_upstream['box']['pages'] = [
        {'page': 1, 'count': 200, 'maxPage': 1, 'list': [_STOCK_ROWS['买入'], _STOCK_ROWS['派息']]},
    ]
    result = preview_flows('tzzb', 1, account=_STOCK_ACCOUNT, ledger_id=11, start='2026-01-01', end='2026-11-29')

    assert result['mode'] == MODE_HISTORY
    assert result['counts'] == {'total': 2, 'new': 2, 'duplicate': 0, 'error': 0}
    assert db.query(Transaction).count() == 0


def test_preview_opening_mode_uses_holdings_tool(fake_upstream, tzzb_key):
    fake_upstream['box']['responses']['queryStockPosition'] = {
        'totalAsset': '18520.00',
        'totalMarketValue': '18520.00',
        'holdings': [
            {
                'stockCode': '159316',
                'stockName': '创新药E',
                'holdQuantity': '13500',
                'costPrice': '1.01',
                'currentPrice': '1.02',
                'marketValue': '13770',
            }
        ],
    }
    result = preview_flows('tzzb', 1, account=_STOCK_ACCOUNT, ledger_id=11, mode=MODE_OPENING, as_of='2026-11-29')
    assert result['mode'] == MODE_OPENING
    assert result['rows'][0]['op_type'] == 'deposit'
    assert result['rows'][0]['trade_date'] == '2026-11-29'
    assert result['rows'][0]['quantity'] == 13500.0


# ───────────────── 4. 基金流水的日期归属（确认日 ≠ 交易日）─────────────────
# 上游 `queryFundSummaryHistory` 的七个列里**没有交易日**，只有 `confirmDate`。
# 旧实现把它直接赋给预览行的 `trade_date`：交易日期列显示的是 T+1，用户拿确认单
# 逐笔核对时永远差一天（与天天基金 CSV 同族）。而判重键是按行日期建的，日期换了
# 归属就必须同步改键，否则键里留空串 —— #3326 那批重复入库会悄悄复发。


def _raw_fund(**overrides):
    base = {
        'accountName': '稳稳的幸福',
        'fundCode': '018550',
        'fundName': '金鹰研究驱动混合C',
        'transAmount': '3000.00',
        'transCount': '3591.52',
        'confirmDate': '2026-11-23',
        'opName': '申购',
    }
    base.update(overrides)
    return base


def _map_fund(**overrides):
    return map_fund_row(_raw_fund(**overrides), account_name='手工基金', ledger_id=11, provider='tzzb')


def test_fund_row_puts_upstream_date_in_confirm_date_only():
    """上游只有确认日 ⇒ 归 confirm_date，trade_date 留空（未知不伪造）。"""
    row = _map_fund()
    assert row['confirm_date'] == '2026-11-23'
    assert row['trade_date'] == ''


def test_fund_row_without_trade_date_is_still_near_duplicate(db):
    """预览行只有确认日时，判重键必须回落到确认日。

    库里这笔试算是手工录的（无 import_hash），指纹看不见它，只能靠「同日同额」认。
    若键里用空的 trade_date，这笔会被判成新行而重复入库。
    """
    rows = [_map_fund()]
    db.add(
        Transaction(
            ledger_id=11,
            family_id=1,
            symbol='018550',
            asset_type='fund',
            txn_type='buy',
            trade_date=None,
            confirm_date=date(2026, 11, 23),
            quantity=35915200,
            price=8353,
            amount=300000,
        )
    )
    db.commit()

    mark_duplicates(db, 11, rows)
    assert rows[0]['is_duplicate'] is True


def test_commit_skips_fund_flow_already_recorded_by_confirm_date(db, no_backfill):
    """提交前最后一道闸：库内已有同确认日的同一笔，不再写第二条。"""
    db.add(
        Transaction(
            ledger_id=11,
            family_id=1,
            symbol='018550',
            asset_type='fund',
            txn_type='buy',
            trade_date=None,
            confirm_date=date(2026, 11, 23),
            quantity=35915200,
            price=8353,
            amount=300000,
        )
    )
    db.commit()

    rows = [_map_fund()]
    assign_hashes(rows)
    result = _commit(rows)

    assert result['imported'] == 0, result
    db.expire_all()
    assert db.query(Transaction).filter(Transaction.ledger_id == 11).count() == 1


def test_fund_flow_commits_with_null_trade_date(db, no_backfill):
    """落库结果：确认日进 ``confirm_date``、``trade_date`` 留 NULL。

    这是本组用例的终点断言——前面钉的是映射与判重，这里钉「库里到底存了什么」。
    旧实现库里那一列会是 2026-11-23（T+1 的确认日被当成成交日），用户拿确认单
    逐笔核对时日期永远对不上，且从此分不出「同一天成交」与「T+1 确认」。
    """
    rows = [_map_fund()]
    assign_hashes(rows)
    result = _commit(rows)
    assert result['imported'] == 1, result

    db.expire_all()
    txn = db.query(Transaction).filter(Transaction.ledger_id == 11).one()
    assert txn.confirm_date == date(2026, 11, 23)
    assert txn.trade_date is None
