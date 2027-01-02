# -*- coding: utf-8 -*-
"""资产身份归一：契约市场维度与交易所命名空间必须分开（#3855 / #3854 同源口径）。"""

import pytest

from app.services.asset.asset_identity import canonical_identity, identity_string


@pytest.mark.parametrize(
    ('market', 'expected'),
    [
        ('SH', 'CN_A'),
        ('SZ', 'CN_A'),
        ('BJ', 'CN_A'),
        ('HK', 'CN_HK'),
        ('CR', 'CRYPTO'),
        ('CN_A', 'CN_A'),
        ('CN_HK', 'CN_HK'),
        ('US', 'US'),
        ('', ''),
    ],
)
def test_market_is_contract_market_not_exchange_namespace(market, expected):
    """`market` 身份段归一为契约市场；交易所前缀（SH/SZ/BJ）不留在身份键里。"""
    identity = canonical_identity('SH600519', market, 'EXCHANGE' if market else '', 'stock')
    assert identity[1] == expected


def test_same_symbol_across_watchlist_and_rule_identity_matches():
    """自选行（SZ）与规则行（CN_A）/持仓侧（无 market 由代码推出）必须得到同一个身份键。"""
    item_identity = canonical_identity('SZ159316', 'SZ', 'EXCHANGE', 'etf')
    rule_identity = canonical_identity('SZ159316', 'CN_A', 'EXCHANGE', 'etf')
    holding_identity = canonical_identity('SZ159316', '', 'EXCHANGE', 'etf')
    assert item_identity == rule_identity == holding_identity == ('SZ159316', 'CN_A', 'EXCHANGE', 'etf')
    assert identity_string(item_identity) == 'SZ159316|CN_A|EXCHANGE|etf'


def test_empty_venue_keeps_empty_market():
    """无市场实体（经理/组合/指数空 venue 存量）不按前缀乱补 market。"""
    assert canonical_identity('MGR_0001', '', '', 'manager') == ('MGR_0001', '', '', 'manager')
    assert canonical_identity('SH000300', '', '', 'index') == ('SH000300', '', '', 'index')
