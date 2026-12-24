# -*- coding: utf-8 -*-
"""持仓行 (契约市场, 币种) 推导的回归（`app/core/markets.market_currency`）。

此前导入链路把两值写死 ``CN_A``/``CNY``：真库 ``HK03690``（美团，港股）被记成
A 股人民币口径，市值与收益的汇率换算从此失真（2026-12-15 实测 positions id
1041/1129）。修复后写入即正确，存量行由 ``migrate_positions_market_currency`` 收敛。
"""

from app.core.markets import currency_for_market, market_currency


def test_hk_symbol_resolves_to_cn_hk_hkd():
    assert market_currency('HK03690') == ('CN_HK', 'HKD')


def test_a_share_6_digit_code_stays_cn_a_cny():
    assert market_currency('600519') == ('CN_A', 'CNY')
    assert market_currency('SZ001937') == ('CN_A', 'CNY')


def test_us_symbol_resolves_to_usd():
    assert market_currency('USAAPL') == ('US', 'USD')


def test_explicit_market_is_respected_and_normalized():
    assert market_currency('600519', 'CN_A') == ('CN_A', 'CNY')
    assert market_currency('00700', 'HK') == ('CN_HK', 'HKD')


def test_unknown_market_falls_back_to_cn_a_cny():
    """识别不了回落 CN_A/CNY：与全量存量同口径，不编造市场。"""
    assert market_currency('XYZ999') == ('CN_A', 'CNY')
    assert currency_for_market('WHATEVER') == 'CNY'
    assert currency_for_market('') == 'CNY'


def test_crypto_stays_cny_until_pricing_is_decided():
    """CRYPTO 计价口径未定，保守 CNY（勿扩枚举，汇率债见 #2139 关联记录）。"""
    assert market_currency('CRBTC') == ('CRYPTO', 'CNY')
