# -*- coding: utf-8 -*-
"""新浪基金净值（第二源）：解析口径与「不编数」边界。

2026-12-22 实测响应（GBK）：

```
var hq_str_f_006717="平安惠金定开债C,1.3318,1.3818,1.3364,2026-12-18,1.91664";
var hq_str_f_999999="";
var hq_str_f_000198="天弘余额宝货币,0.2064,0.742,,2026-12-21,6451.36";
```

锁五件事：
1. 一次请求覆盖多码，且按 `hq_str_f_<code>` 回填到对应代码；
2. **货基形状跳过**（前一日字段为空）——它的第二列是每万份收益，不是单位净值；
3. 未知代码（空串）不进结果；
4. 累计净值缺失时留 None，不拿 unit 顶替（同 D185 口径）；
5. 网络异常返回 {}，不冒泡。
"""

from datetime import date
from unittest.mock import MagicMock, patch

from app.services.adapters.sina_fund_nav import fetch_latest_navs

SAMPLE = (
    'var hq_str_f_006717="平安惠金定开债C,1.3318,1.3818,1.3364,2026-12-18,1.91664";\n'
    'var hq_str_f_999999="";\n'
    'var hq_str_f_000198="天弘余额宝货币,0.2064,0.742,,2026-12-21,6451.36";\n'
    'var hq_str_f_110011="易方达优质精选混合(QDII)A,4.0938,,4.1076,2026-12-21,16.6865";\n'
)


def _resp(text=SAMPLE, encoding_ok=True):
    r = MagicMock()
    r.status_code = 200
    r.raise_for_status = MagicMock()
    r.text = text
    r.encoding = 'utf-8' if encoding_ok else 'latin-1'
    return r


@patch('app.services.adapters.sina_fund_nav.requests.get')
def test_parses_batch_and_skips_money_fund_and_unknown(mock_get):
    mock_get.return_value = _resp()

    result = fetch_latest_navs(['006717', '999999', '000198', '110011'])

    assert set(result) == {'006717', '110011'}, '未知代码与货基形状都必须缺席'
    assert result['006717'] == {'nav_date': date(2026, 12, 18), 'unit_nav': 1.3318, 'acc_nav': 1.3818}
    # acc 缺失 ⇒ None（不复制 unit），同 D185
    assert result['110011']['acc_nav'] is None
    assert result['110011']['unit_nav'] == 4.0938

    args, kwargs = mock_get.call_args
    assert 'f_006717' in args[0] and 'f_000198' in args[0]
    assert kwargs['headers']['Referer'].startswith('https://finance.sina.com.cn')


@patch('app.services.adapters.sina_fund_nav.requests.get')
def test_explicit_gbk_decoding(mock_get):
    """中文名不影响解析，但编码必须显式指定（否则替换符会污染行）。"""
    mock_get.return_value = _resp(encoding_ok=False)
    fetch_latest_navs(['006717'])
    assert mock_get.return_value.encoding == 'gbk'


@patch('app.services.adapters.sina_fund_nav.requests.get')
def test_only_requested_codes_returned(mock_get):
    mock_get.return_value = _resp()
    result = fetch_latest_navs(['006717'])
    assert set(result) == {'006717'}, '响应里多出来的代码不得混进结果'


@patch('app.services.adapters.sina_fund_nav.requests.get')
def test_network_error_returns_empty(mock_get):
    mock_get.side_effect = RuntimeError('boom')
    assert fetch_latest_navs(['006717']) == {}


@patch('app.services.adapters.sina_fund_nav.requests.get')
def test_bad_rows_dropped(mock_get):
    mock_get.return_value = _resp(
        'var hq_str_f_006717="名称,abc,1.2,1.3,2026-12-18,1";\n'
        'var hq_str_f_000001="名称,1.2,1.3,1.4,not-a-date,1";\n'
        'var hq_str_f_000002="名称,0,0,0,2026-12-18,1";\n'
    )
    assert fetch_latest_navs(['006717', '000001', '000002']) == {}
