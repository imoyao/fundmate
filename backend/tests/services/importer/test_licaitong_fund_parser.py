# -*- coding: utf-8 -*-
"""腾讯理财通交易明细解析器测试。

样本为**构造数据**（产品名/金额/日期均为示例，非用户真实账单），只保留导出格式：
6 列、UTF-8 BOM、金额带千分位与正负号、单位有「元」也有「份」。
"""

from datetime import date
from decimal import Decimal

import pytest

from app.services.importer.parsers.licaitong_fund import LicaitongFundParser

HEADER = '时间,交易方式,来源/去处,产品,金额(元),当前状态\n'

SAMPLE = HEADER + (
    '2026-06-10 11:28:29,买入,银行卡买入,示例消费主题指数A,"+3,000.00元",买入成功\n'
    '2026-06-10 11:27:05,定投,银行卡买入(定投),示例红利指数A,"+1,000.00元",定投成功\n'
    '2026-06-11 09:00:00,取出,取出到活期+,示例消费主题指数A,-1800.00元,取出成功\n'
    '2026-06-12 09:00:00,买入,其他产品买入,活期+,"+1,800.00元",买入成功\n'
    '2026-06-13 09:00:00,分红,现金分红,示例债券C,-17.72元,分红到账\n'
    '2026-06-14 09:00:00,分红,红利再投,示例债券C,+22.65份,分红到账\n'
    '2026-06-15 09:00:00,定投,银行卡买入(定投),示例红利指数A,+150.00元,已撤单\n'
    '2026-06-16 15:34:33,买入,银行卡买入,示例消费主题指数A,+100.00元,买入成功\n'
)


@pytest.fixture
def parser():
    return LicaitongFundParser()


def test_parse_full_sample(parser):
    records, errors = parser.parse(SAMPLE.encode('utf-8'))

    assert errors == []
    assert len(records) == 6
    # 行数对账（#2854）：8 行 = 6 可导入 + 0 失败 + 2 有意跳过（活期+、已撤单）
    assert parser.source_row_count == 8
    assert parser.ignored_row_count == 2

    buy = records[0]
    assert buy.business_type == 'buy'
    assert buy.asset_type == 'fund'
    assert buy.symbol == ''
    assert buy.name == '示例消费主题指数A'
    assert buy.amount == Decimal('3000.00')  # 千分位与正号剥掉
    assert buy.shares == Decimal('0')
    assert buy.trade_date == date(2026, 6, 10)
    assert buy.confirm_date == date(2026, 6, 11)  # 场外 T+1
    assert buy.source == 'licaitong_fund'
    assert buy.venue == 'OTC'
    assert buy.raw_op_type == '银行卡买入'
    assert buy.transaction_id is None


def test_withdraw_maps_to_sell_with_positive_amount(parser):
    records, _ = parser.parse(SAMPLE.encode('utf-8'))
    sell = records[2]
    assert sell.business_type == 'sell'
    assert sell.amount == Decimal('1800.00')  # 文件里是 -1800.00


def test_dividends_split_into_cash_and_reinvest(parser):
    records, _ = parser.parse(SAMPLE.encode('utf-8'))
    cash, reinvest = records[3], records[4]

    assert cash.business_type == 'dividend_cash'
    assert cash.amount == Decimal('17.72')

    assert reinvest.business_type == 'dividend_reinvest'
    assert reinvest.shares == Decimal('22.65')  # 单位是「份」→ 份额
    assert reinvest.amount == Decimal('0')


def test_after_close_order_rolls_confirm_date(parser):
    records, _ = parser.parse(SAMPLE.encode('utf-8'))
    late = records[-1]
    # 15:34 下单 → T 顺延一个交易日（6/17），再 +1 确认 → 6/18
    assert late.trade_date == date(2026, 6, 16)
    assert late.confirm_date == date(2026, 6, 18)


def test_same_day_different_products_do_not_share_hash(parser):
    """无订单号 + 未绑定代码时，标准键会退化成同日同类型全撞；本解析器按整行算。"""
    records, _ = parser.parse(SAMPLE.encode('utf-8'))
    assert len({r.import_hash for r in records[:2]}) == 2

    again, _ = LicaitongFundParser().parse(SAMPLE.encode('utf-8'))
    # 同一份文件重导：指纹逐行相同（幂等去重的前提）
    assert [r.import_hash for r in again] == [r.import_hash for r in records]
    assert all(len(r.import_hash) == 32 for r in records)


def test_cash_wallets_and_cancelled_rows_are_ignored(parser):
    records, _ = parser.parse(SAMPLE.encode('utf-8'))
    names = {r.name for r in records}
    assert '活期+' not in names
    # 已撤单的定投不进记录，但仍计入跳过
    assert sum(1 for r in records if r.name == '示例红利指数A') == 1


def test_amount_unit_mismatch_is_a_parse_error(parser):
    content = HEADER + '2026-06-10 11:00:00,买入,银行卡买入,示例A,-1800.00份,买入成功\n'
    records, errors = parser.parse(content.encode('utf-8'))

    assert records == []
    assert len(errors) == 1
    assert '金额' in errors[0].message
    assert parser.source_row_count == 1
    assert parser.ignored_row_count == 0


def test_gbk_encoded_file_is_decoded(parser):
    records, errors = parser.parse(SAMPLE.encode('gbk'))
    assert errors == []
    assert len(records) == 6


def test_validate_skips_symbol_requirement_but_checks_amount(parser):
    records, _ = parser.parse(SAMPLE.encode('utf-8'))
    valid, errors = parser.validate(records)

    # 代码为空是正常状态（等用户在预览页绑定），不是校验错误
    assert errors == []
    assert len(valid) == len(records)


def test_validate_rejects_reinvest_without_shares(parser):
    records, _ = parser.parse(SAMPLE.encode('utf-8'))
    records[4].shares = Decimal('0')

    valid, errors = parser.validate(records)

    assert '红利再投必须提供份额' == errors[0].message
    assert records[4] not in valid


def test_missing_header_is_reported(parser):
    records, errors = parser.parse('时间,产品\n2026-06-10 11:00:00,示例A\n'.encode('utf-8'))
    assert records == []
    assert '缺少必填列' in errors[0].message
