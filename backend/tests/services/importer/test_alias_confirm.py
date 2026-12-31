# -*- coding: utf-8 -*-
"""别名「确认即记忆」与品类扩面（#3643 后续）。

背景：补码抽屉匹配的产品里，被标「待补全」的行不参与 confirm（前端只发选中行），
旧的「只在本批 commit 成功后写别名」会让这批匹配下次重新解析仍显示未匹配。
本用例钉住：
- `remember_confirmed_aliases` 清洗入参后复用唯一 upsert；
- 端点 `POST /api/importers/aliases/` 可写入并可读回；
- 记忆品类覆盖 money_fund / bank_wealth（读回时连品类一起回放）。
"""

from datetime import date
from decimal import Decimal

from app.domains.importers.models import ProductNameAlias
from app.services.common.import_records import StandardTransactionRecord
from app.services.importer.alias_confirm import remember_confirmed_aliases
from app.services.importer.name_alias import (
    fill_symbols_from_memory,
    lookup_aliases,
    normalize_product_name,
)


def _rec(name: str, symbol: str, asset_type: str = 'fund') -> StandardTransactionRecord:
    return StandardTransactionRecord(
        confirm_date=date(2026, 5, 11),
        asset_type=asset_type,
        symbol=symbol,
        name=name,
        business_type='buy',
        amount=Decimal('100'),
        account_name='',
    )


def test_remember_confirmed_aliases_writes_and_dedupes(db):
    written = remember_confirmed_aliases(
        db,
        [
            {'name': ' 汇添富科技创新混合C ', 'symbol': '007356', 'asset_type': 'fund'},
            {'name': '汇添富科技创新混合C', 'symbol': '007356', 'asset_type': 'fund'},
            {'name': '', 'symbol': '000001'},
            {'symbol': '000002'},
            {'name': '无代码产品', 'symbol': '  '},
        ],
    )
    assert written == 1
    row = lookup_aliases(db, ['汇添富科技创新混合C'])[normalize_product_name('汇添富科技创新混合C')]
    assert row.symbol == '007356'
    assert row.name == '汇添富科技创新混合C'
    assert row.origin == 'user_confirmed'
    assert row.source_hint == 'import_drawer'
    assert row.prev_symbol is None


def test_remember_confirmed_aliases_skips_unsupported_asset_type(db):
    """股票/债券自带代码，不进别名表（由 record_import_aliases 同一判据过滤）。"""
    written = remember_confirmed_aliases(
        db,
        [
            {'name': '贵州茅台', 'symbol': '600519', 'asset_type': 'stock'},
            {'name': '某转债', 'symbol': '123097', 'asset_type': 'bond'},
        ],
    )
    assert written == 0
    assert db.query(ProductNameAlias).count() == 0


def test_remember_confirmed_aliases_updates_symbol_and_keeps_prev(db):
    remember_confirmed_aliases(db, [{'name': '嘉实超短债C', 'symbol': '070009'}])
    written = remember_confirmed_aliases(db, [{'name': '嘉实超短债C', 'symbol': '070020'}])
    assert written == 1
    row = lookup_aliases(db, ['嘉实超短债C'])[normalize_product_name('嘉实超短债C')]
    assert row.symbol == '070020'
    assert row.prev_symbol == '070009'


def test_remember_confirmed_aliases_caps_batch_size(db):
    items = [{'name': f'测试产品{i}', 'symbol': f'{i:06d}', 'asset_type': 'fund'} for i in range(250)]
    assert remember_confirmed_aliases(db, items) == 200
    assert db.query(ProductNameAlias).count() == 200


def test_memory_roundtrips_money_fund_and_bank_wealth(db):
    """货基 / 银行理财确认后下次解析直接命中：补码 + 回放品类（此前被品类过滤漏掉）。"""
    remember_confirmed_aliases(
        db,
        [
            {'name': '华夏财富宝货币A', 'symbol': '000343', 'asset_type': 'money_fund'},
            {'name': '招银理财日日欣', 'symbol': 'XYZ001', 'asset_type': 'bank_wealth'},
        ],
    )
    recs = [_rec('华夏财富宝货币A', ''), _rec('招银理财日日欣', 'UNKNOWN')]
    filled = fill_symbols_from_memory(db, recs)
    assert filled == 2
    assert recs[0].symbol == '000343'
    assert recs[0].asset_type == 'money_fund'
    assert recs[0].alias_matched is True
    assert recs[1].symbol == 'XYZ001'
    assert recs[1].asset_type == 'bank_wealth'
    assert recs[1].alias_matched is True


def test_memory_fill_leaves_stock_rows_untouched(db):
    remember_confirmed_aliases(db, [{'name': '贵州茅台', 'symbol': '600519', 'asset_type': 'stock'}])
    recs = [_rec('贵州茅台', 'UNKNOWN', asset_type='stock')]
    assert fill_symbols_from_memory(db, recs) == 0
    assert recs[0].symbol == 'UNKNOWN'


def test_alias_endpoint_roundtrip(client, db):
    res = client.post(
        '/api/importers/aliases/',
        json={
            'items': [
                {'name': '中欧医疗健康混合C', 'symbol': '003096', 'asset_type': 'fund', 'source': 'licaitong_fund'}
            ]
        },
    )
    assert res.status_code == 200
    body = res.get_json()
    assert body['data']['written'] == 1
    row = lookup_aliases(db, ['中欧医疗健康混合C'])[normalize_product_name('中欧医疗健康混合C')]
    assert row.symbol == '003096'
    assert row.source_hint == 'licaitong_fund'


def test_alias_endpoint_rejects_empty_payload(client):
    res = client.post('/api/importers/aliases/', json={'items': []})
    assert res.status_code == 400
