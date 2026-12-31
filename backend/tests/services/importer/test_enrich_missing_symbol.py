# -*- coding: utf-8 -*-
"""缺码判据必须同时认字面量 ``UNKNOWN``（2026-12-14，用户实测「每次导入都要从头匹配」）。

## 正向：`UNKNOWN` 行要能走按名称反查

通用 CSV parser 给无代码行的 symbol 就是 `UNKNOWN`（`app/domains/importers/parser.py`
的「无代码但未过滤」分支）。enrich 里的按名称反查若只写 `not r.symbol`，这批行会
**静默跳过**：用户每导入一次同一份文件就得把几十只产品重新匹配一遍。

连带第二个后果：这些行落库时的 symbol 是用户手工匹配的结果，而下次解析又是
`UNKNOWN` ⇒ 精确指纹（含 symbol）与近似判重（键含 symbol）都认不出「这笔已经导过」。
所以这条判据同时是「不重复劳动」和「判重能生效」的前提。

## 反向：已带真码的行不许被名称匹配覆盖

名称相近的 A/C 类会被猜错（`--brand` 那套模糊匹配的最后一级是 ilike 模糊命中）。
已有码 = 解析器或用户已经给过结论，不能被「猜」改掉。
"""

from datetime import date
from decimal import Decimal

import pytest

from app.services.common.import_records import StandardTransactionRecord
from app.services.importer.missing_symbols import is_missing_symbol
from app.services.importer.orchestrator_parse import ParsingMixin


class _Probe(ParsingMixin):
    """只借 ParsingMixin 的 enrich 子步骤，不构造整个编排器（那要 parser registry）。"""

    def __init__(self, db):
        self.db = db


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


@pytest.mark.parametrize('symbol', ['', None, 'UNKNOWN', 'unknown', '  '])
def test_is_missing_symbol_covers_both_shapes(symbol):
    assert is_missing_symbol(symbol) is True


@pytest.mark.parametrize('symbol', ['000356', 'SZ161725', '__CASH__'])
def test_is_missing_symbol_keeps_real_codes(symbol):
    assert is_missing_symbol(symbol) is False


def test_unknown_symbol_rows_get_matched_by_name(db):
    """第一次导入后持仓里已有这只产品 ⇒ 第二次导入同一份文件时自动带上代码。"""
    from app.domains.funds.models import Fund
    from app.domains.positions.models import Position

    db.add(Fund(fund_code='000356', name='南方丰元信用增强债券C'))
    db.add(Position(symbol='000356'))
    db.commit()

    rows = [
        _rec('南方丰元信用增强债券C', 'UNKNOWN'),
        _rec('南方丰元信用增强债券C', 'UNKNOWN'),
    ]
    _Probe(db)._fill_account_and_match_codes(rows, '', 1)

    assert [r.symbol for r in rows] == ['000356', '000356']


def test_unmatched_unknown_symbol_is_kept_as_placeholder(db):
    """匹配不到时保留 `UNKNOWN`，不洗成空串：缺码判据两种形态都认，
    但落库口径与日志要能看出「解析器当时给的是什么」。"""
    rows = [_rec('名录里没有的产品', 'UNKNOWN')]
    _Probe(db)._fill_account_and_match_codes(rows, '', 1)

    assert rows[0].symbol == 'UNKNOWN'


def test_rows_with_real_code_are_not_overwritten(db):
    """已有真码的行不参与反查：A/C 类名称接近，猜错会静默改掉解析器/用户的结论。"""
    from app.domains.funds.models import Fund
    from app.domains.positions.models import Position

    db.add(Fund(fund_code='000356', name='南方丰元信用增强债券C'))
    db.add(Position(symbol='000356'))
    db.commit()

    rows = [_rec('南方丰元信用增强债券C', '000357')]
    _Probe(db)._fill_account_and_match_codes(rows, '', 1)

    assert rows[0].symbol == '000357'
