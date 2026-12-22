# -*- coding: utf-8 -*-
"""东财费率页解析：运作费用（管理/托管/销售服务）+ 赎回阶梯 + 适配器组装。"""

from unittest.mock import MagicMock, patch

import pytest

from app.services.adapters.fund_fee_parser import (
    parse_fee_page_html,
    parse_operating_fees,
    parse_percent,
)
from app.services.adapters.xalpha_adapter import XalphaAdapter

_FEE_HTML = """
<div class="boxitem w790">
  <h4 class="t"><label class="left">运作费用</label></h4>
  <div class="space0"></div>
  <table class="w770 comm jjfl">
    <tr>
      <td>管理费率</td><td>0.50%（每年）</td>
      <td>托管费率</td><td>0.10%（每年）</td>
      <td>销售服务费率</td><td>0.00%（每年）</td>
    </tr>
  </table>
</div>
<div class="boxitem w790">
  <h4 class="t"><label class="left">赎回费率<a name="shfl"></a></label><label class="right"></label></h4>
  <div class="space0"></div>
  <table class="w650 comm jjfl">
    <tr><td>小于等于6天</td><td>1.50%</td></tr>
    <tr><td>大于等于7天，小于等于364天</td><td>0.50%</td></tr>
    <tr><td>大于等于365天</td><td>0.00%</td></tr>
  </table>
</div>
"""


def test_parse_percent_variants():
    assert parse_percent('0.50%（每年）') == 0.5
    assert parse_percent('0.00%（每年）') == 0.0
    assert parse_percent('1.20%') == 1.2
    assert parse_percent(0.5) == 0.5
    assert parse_percent('0.5') == 0.5
    assert parse_percent('') is None
    assert parse_percent('--') is None
    assert parse_percent('---') is None
    assert parse_percent(None) is None
    assert parse_percent('不适用') is None


def test_parse_operating_fees_from_table():
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(_FEE_HTML, 'lxml')
    rates = parse_operating_fees(soup)
    assert rates == {'management_fee': 0.5, 'custody_fee': 0.1, 'sales_service_fee': 0.0}
    assert parse_operating_fees(BeautifulSoup('<html><body>无表格</body></html>', 'lxml')) == {}


def test_parse_fee_page_html_extracts_both_sections():
    parsed = parse_fee_page_html(_FEE_HTML)
    assert parsed['operating_fees'] == {
        'management_fee': 0.5,
        'custody_fee': 0.1,
        'sales_service_fee': 0.0,
    }
    assert parsed['redemption_schedule'] == [
        {'start_day': 0, 'end_day': 7, 'rate': 1.5},
        {'start_day': 7, 'end_day': 365, 'rate': 0.5},
        {'start_day': 365, 'end_day': None, 'rate': 0.0},
    ]


def test_parse_fee_page_html_redemption_garbage_keeps_operating_fees():
    html = _FEE_HTML.replace('<a name="shfl"></a>', '')
    parsed = parse_fee_page_html(html)
    assert parsed['operating_fees']['management_fee'] == 0.5
    assert parsed['redemption_schedule'] == []


@pytest.fixture
def adapter():
    return XalphaAdapter()


def test_fetch_fund_fee_returns_operating_fees_and_schedule(adapter):
    pingzhong = 'var fund_Rate = "1.50"; var Data_netWorthTrend = [];'
    with patch('app.services.adapters.xalpha_adapter.requests.get') as mock_get:
        mock_get.side_effect = [
            MagicMock(status_code=200, text=pingzhong),
            MagicMock(status_code=200, text=_FEE_HTML),
        ]
        result = adapter.fetch_fund_fee('161130')
    assert result['purchase_rate'] == 1.5
    assert result['management_fee'] == 0.5
    assert result['custody_fee'] == 0.1
    assert result['sales_service_fee'] == 0.0
    assert result['redemption_schedule'][0] == {'start_day': 0, 'end_day': 7, 'rate': 1.5}


def test_fetch_fund_fee_money_fund_still_returns_operating_fees(adapter):
    pingzhong = 'var Data_millionCopiesIncome = [[1735689600000, 0.5]];'
    with patch('app.services.adapters.xalpha_adapter.requests.get') as mock_get:
        mock_get.side_effect = [
            MagicMock(status_code=200, text=pingzhong),
            MagicMock(status_code=200, text=_FEE_HTML),
        ]
        result = adapter.fetch_fund_fee('000198')
    assert 'purchase_rate' not in result
    assert 'redemption_schedule' not in result
    assert result['management_fee'] == 0.5
    assert result['custody_fee'] == 0.1
