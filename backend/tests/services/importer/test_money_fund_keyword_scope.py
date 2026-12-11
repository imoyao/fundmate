# -*- coding: utf-8 -*-
"""基金资产类型判定（名称关键词兜底）的生效范围。

2026-12-11 用户裁定：**已经确定是基金的就不要改**，只有名录认不出的（无代码 /
代码查不到）或名录判定为货基的，才按名字里的「宝 / 货币 / 现金 / 增利 / 天天益」兜底。

背景：本机 `funds` 名录里有 133 只「宝盈」系列基金，名字都含「宝」；此前兜底不看
名录，导入时会被整批判成 `money_fund` → 只记流水、不建持仓，且没有任何报错。
"""

from datetime import date
from decimal import Decimal

from app.services.import_records import StandardTransactionRecord
from app.services.importer.asset_type_scope import resolve_fund_asset_type


def _record(name: str, symbol: str = '') -> StandardTransactionRecord:
    return StandardTransactionRecord(
        confirm_date=date(2026, 6, 11),
        trade_date=date(2026, 6, 10),
        asset_type='fund',
        symbol=symbol,
        name=name,
        business_type='buy',
        amount=Decimal('100'),
        account_name='',
    )


def test_catalog_known_mixed_fund_with_bao_in_name_stays_fund():
    """名录已认出 + 类型是混合型 → 名字含「宝」也不改（宝盈系列现场）。"""
    r = _record('宝盈核心优势混合C', '000241')
    resolve_fund_asset_type(r, '000241', {'000241': '宝盈核心优势混合C'}, {'000241': '混合型'})
    assert r.asset_type == 'fund'
    assert r.display_type == '混合型'


def test_catalog_known_but_type_missing_stays_fund():
    """名录认得出代码、类型没同步到 → 仍算「已确定是基金」（南方宝元债券C 现场）。"""
    r = _record('南方宝元债券C', '006585')
    resolve_fund_asset_type(r, '006585', {'006585': '南方宝元债券C'}, {})
    assert r.asset_type == 'fund'


def test_catalog_known_money_fund_is_money_fund():
    """名录判定「货币型」→ 货基（与名称关键词无关）。"""
    r = _record('华夏财富宝货币A', '000343')
    resolve_fund_asset_type(r, '000343', {'000343': '华夏财富宝货币A'}, {'000343': '货币型'})
    assert r.asset_type == 'money_fund'
    assert r.display_type == '货币型'


def test_catalog_known_money_fund_keeps_subtype():
    """已判货基时兜底不得把细分类型覆盖成笼统的「货币型」。"""
    r = _record('华夏财富宝货币A', '000343')
    resolve_fund_asset_type(
        r, '000343', {'000343': '华夏财富宝货币A'}, {'000343': '货币型-普通货币'}
    )
    assert r.asset_type == 'money_fund'
    assert r.display_type == '货币型-普通货币'


def test_unknown_fund_falls_back_to_keyword():
    """名录认不出（无代码）→ 仍按名称兜底识别宝类货基（理财通/支付宝现场）。"""
    r = _record('汇添富全额宝')
    resolve_fund_asset_type(r, '', {}, {})
    assert r.asset_type == 'money_fund'
    assert r.display_type == '货币型'


def test_unknown_fund_without_keyword_stays_fund():
    """名录认不出、名字也不像货基 → 保持基金，等用户绑定代码。"""
    r = _record('示例消费主题指数A')
    resolve_fund_asset_type(r, '', {}, {})
    assert r.asset_type == 'fund'
    assert r.display_type == ''


def test_non_fund_rows_are_not_touched():
    """非基金记录（股票/现金流水）不做任何类型改写。"""
    r = _record('余额宝')
    r.asset_type = 'stock'
    resolve_fund_asset_type(r, '', {}, {})
    assert r.asset_type == 'stock'
    assert r.display_type == ''
