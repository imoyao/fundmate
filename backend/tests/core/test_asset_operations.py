# -*- coding: utf-8 -*-
"""M29 / P1：资产操作注册表与流水操作标注回归网。"""

import json

import pytest

from app.core.asset_operations import (
    ASSET_CLASSES,
    OPERATIONS,
    ORIGINS,
    STATUSES,
    build_payload,
    get_operation,
    list_operations,
    stamp_operation_defaults,
    validate_operation_fields,
)
from app.core.constants import PositionSource
from app.domains.ledgers.models import Ledger
from app.domains.transactions.models import Transaction
from app.services.importer.mappings import BusinessType
from app.services.operations.operation_audit import query_operation_rows
from app.services.transaction.trading import TransactionService


# ───────────────────────── 1. 注册表完整性（单一真相源）─────────────────────────
def test_registry_codes_unique_and_asset_classes_valid():
    codes = [spec.code for spec in list_operations()]
    assert len(codes) == len(set(codes)), '操作码必须唯一'
    for spec in list_operations():
        assert spec.asset_classes, f'{spec.code} 必须声明资产类别'
        assert set(spec.asset_classes) <= set(ASSET_CLASSES), f'{spec.code} 资产类别非法: {spec.asset_classes}'
        assert spec.group in ('primary', 'secondary', 'event'), f'{spec.code} group 非法'


def test_every_business_type_code_is_declared():
    """BusinessType 是导入层的 canonical 码，必须全部在注册表里有声明（防两表再分叉）。"""
    missing = [bt.code for bt in BusinessType if bt.code not in OPERATIONS]
    assert not missing, f'BusinessType 有代码未在注册表登记：{missing}'


def test_aliases_do_not_conflict_across_operations():
    """同一别名可被多个操作共用，但候选资产类别必须互斥（由 asset_type 消歧）。

    例：同花顺「配售缴款」「新股入账」对股票是配股/新股中签（stock_rights /
    stock_ipo_allot）、对可转债是中签入账（bond_allot）——资产类别不重叠，可安全共用。
    """
    seen = {}
    for spec in list_operations():
        for alias in spec.aliases:
            for prev in seen.get(alias, []):
                overlap = set(prev.asset_classes) & set(spec.asset_classes)
                assert not overlap, (
                    f'别名「{alias}」在资产类别 {sorted(overlap)} 上同时映射到 {prev.code} 与 {spec.code}'
                )
            seen.setdefault(alias, []).append(spec)


def test_filter_by_asset_class():
    bond_codes = {spec.code for spec in list_operations(asset_class='bond')}
    assert {'bond_convert', 'bond_redeem', 'bond_interest'} <= bond_codes
    assert 'fund_convert' not in bond_codes


def test_validate_fields_rejects_unknown_values():
    validate_operation_fields('bond_convert', 'auto_detect', 'auto_applied')
    validate_operation_fields(None, None, None)
    with pytest.raises(ValueError, match='operation_code'):
        validate_operation_fields('not_an_op')
    with pytest.raises(ValueError, match='operation_origin'):
        validate_operation_fields('buy', 'robot')
    with pytest.raises(ValueError, match='operation_status'):
        validate_operation_fields('buy', 'manual', 'done')


def test_stamp_defaults_manual_and_import():
    manual = stamp_operation_defaults({'txn_type': 'buy'})
    assert (manual['operation_code'], manual['operation_origin'], manual['operation_status']) == (
        'buy',
        'manual',
        'confirmed',
    )
    imported = stamp_operation_defaults({'txn_type': 'sell', 'source': PositionSource.BROKER_THS.value})
    assert (imported['operation_origin'], imported['operation_status']) == ('import', 'confirmed')
    from_hash = stamp_operation_defaults({'txn_type': 'tax', 'import_hash': 'hash-1'})
    assert from_hash['operation_origin'] == 'import'
    auto = stamp_operation_defaults(
        {'txn_type': 'bond_convert', 'operation_origin': 'auto_detect', 'operation_status': 'auto_applied'}
    )
    assert auto['operation_code'] == 'bond_convert'
    assert auto['operation_origin'] == 'auto_detect'


# ───────────────────────── 2. 落库与模型校验 ─────────────────────────
def test_transaction_service_creates_with_minimal_annotation(db):
    ledger = Ledger(name='标注测试', ledger_type='stock', family_id=1)
    db.add(ledger)
    db.commit()
    txn = TransactionService.create(
        db=db,
        ledger_id=ledger.id,
        family_id=1,
        txn_type='buy',
        symbol='SH600519',
        quantity=100,
        price=1500000,
        amount=150000000,
        source='manual',
    )
    db.commit()
    db.refresh(txn)
    assert txn.operation_code == 'buy'
    assert txn.operation_origin == 'manual'
    assert txn.operation_status == 'confirmed'


def test_model_rejects_illegal_operation_field():
    with pytest.raises(ValueError):
        Transaction(txn_type='buy', operation_status='whatever')
    with pytest.raises(ValueError):
        Transaction(txn_type='buy', operation_code='fake_code')


# ───────────────────────── 3. 排查查询 ─────────────────────────
def test_query_operation_rows_filters_and_parses_evidence(db):
    ledger = Ledger(name='排查测试', ledger_type='stock', family_id=1)
    db.add(ledger)
    db.commit()
    db.add_all(
        [
            Transaction(
                ledger_id=ledger.id,
                family_id=1,
                txn_type='withdraw',
                symbol='SH113672',
                operation_code='bond_convert',
                operation_origin='auto_detect',
                operation_status='auto_applied',
                operation_rule='bond_convert.pair_face_v1',
                operation_evidence=json.dumps({'face_diff_cents': 153}),
            ),
            Transaction(
                ledger_id=ledger.id,
                family_id=1,
                txn_type='buy',
                symbol='SH600519',
                operation_code='buy',
                operation_origin='manual',
                operation_status='confirmed',
            ),
        ]
    )
    db.commit()

    rows = query_operation_rows(db, ledger_id=ledger.id, origin='auto_detect', status='auto_applied')
    assert [r['operation_code'] for r in rows] == ['bond_convert']
    assert rows[0]['operation_evidence'] == {'face_diff_cents': 153}
    assert query_operation_rows(db, ledger_id=ledger.id, code='buy')[0]['symbol'] == 'SH600519'


# ───────────────────────── 4. 下发接口 ─────────────────────────
def test_query_operation_rows_zero_qty_filter(db):
    """M29/P5：--zero-qty 一次列出零张买卖流水（旧种子/可疑遗留）。"""
    ledger = Ledger(name='零张排查', ledger_type='stock', family_id=1)
    db.add(ledger)
    db.commit()
    db.add_all(
        [
            Transaction(
                ledger_id=ledger.id,
                family_id=1,
                txn_type='buy',
                symbol='SH113672',
                quantity=0,
                price=0,
                amount=100,
                operation_code='buy',
                operation_origin='import',
                operation_status='confirmed',
            ),
            Transaction(
                ledger_id=ledger.id,
                family_id=1,
                txn_type='buy',
                symbol='SH600519',
                quantity=100,
                price=100,
                amount=10000,
                operation_code='buy',
                operation_origin='import',
                operation_status='confirmed',
            ),
        ]
    )
    db.commit()
    rows = query_operation_rows(db, ledger_id=ledger.id, zero_qty=True)
    assert [r['symbol'] for r in rows] == ['SH113672']


def test_fund_source_aliases_resolve_to_registry_codes():
    """M29/P4 #4292：天天基金/同花顺 MCP/标准模板的基金别名归口同一注册表。"""
    from app.core.operation_alias import resolve_operation_code

    assert resolve_operation_code('超级转换-转入', 'sell', 'fund') == 'fund_convert'
    assert resolve_operation_code('超级转换份额调增', 'buy', 'fund') == 'fund_convert'
    assert resolve_operation_code('基金转换出', 'sell', 'fund') == 'fund_convert'
    assert resolve_operation_code('赎回', 'sell', 'fund') == 'fund_redeem'
    assert resolve_operation_code('申购', 'buy', 'fund') == 'fund_subscribe'
    assert resolve_operation_code('现价分红', 'dividend_cash', 'fund') == 'dividend_cash'
    assert resolve_operation_code('分红再投', 'dividend_reinvest', 'fund') == 'dividend_reinvest'


def test_asset_operations_endpoint(client):
    resp = client.get('/api/meta/asset-operations/?asset_class=bond')
    assert resp.status_code == 200
    data = resp.get_json()['data']
    assert data['origins'] == list(ORIGINS)
    assert data['statuses'] == list(STATUSES)
    codes = {op['code'] for op in data['operations']}
    assert 'bond_convert' in codes and 'buy' in codes
    assert 'fund_convert' not in codes
    assert get_operation('bond_redeem').label == '债券兑付（到期/强赎/回售）'
    assert build_payload()['asset_classes'] == list(ASSET_CLASSES)


def test_asset_operations_endpoint_by_ledger_type(client):
    """M29/P3：按 ledger_type 下发手动记账页操作集（前端不再硬编码）。"""
    stock = client.get('/api/meta/asset-operations/?ledger_type=stock').get_json()['data']
    stock_codes = {op['code'] for op in stock['operations']}
    assert {'buy', 'sell', 'dividend_cash', 'dividend_tax', 'split', 'transfer'} <= stock_codes
    assert {'bond_redeem', 'bond_convert', 'stock_rights', 'stock_ipo_allot'} <= stock_codes
    assert 'fund_subscribe' not in stock_codes and 'fund_convert' not in stock_codes
    assert all(op['ledger_types'] for op in stock['operations'])

    fund = client.get('/api/meta/asset-operations/?ledger_type=fund').get_json()['data']
    fund_codes = {op['code'] for op in fund['operations']}
    assert {'fund_subscribe', 'fund_redeem', 'fund_drip', 'fund_convert', 'dividend_reinvest'} <= fund_codes
    assert 'buy' not in fund_codes and 'sell' not in fund_codes and 'bond_convert' not in fund_codes


def test_new_category_aliases_resolve():
    from app.core.operation_alias import resolve_operation_code

    assert resolve_operation_code('通用回购逆回', 'buy', 'reverse_repo') == 'reverse_repo'
    assert resolve_operation_code('资管计划实时', 'buy', 'portfolio') == 'portfolio_buy'
    assert resolve_operation_code('资管T0取现拨', 'sell', 'portfolio') == 'portfolio_sell'
    assert resolve_operation_code('活期宝即充即用', 'buy', 'money_fund') == 'money_fund_buy'
    assert resolve_operation_code('收益发放', 'deposit', 'money_fund') == 'money_fund_income'
