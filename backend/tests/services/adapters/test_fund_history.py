# -*- coding: utf-8 -*-
"""测试基金历史多期持仓 / 行业配置适配器（#4066 后续）。

全部 stub、不联网：持仓打 `fund_history._get_akshare`，行业打 `fund_history.requests.get`。

覆盖点：
- 同一年**多个季度全部返回**（不被 ``max()`` 收敛为最近一期），按报告期升序；
- ``holding_basis``（Q1/Q3 top10、Q2/Q4 full）与 ``report_date``（报告期截止日）；
- 解析不出季度的噪声行跳过；空股票代码行跳过；rank 每期从 1 起、港股 5 位代码原样保留；
- 空 / 异常 / 缺列一律返回 ``[]`` 且不抛；
- 行业 ``QuarterInfos`` 多期全返回；无效条目（非 dict / 季度越界 / 缺 JZRQ / 空条目）跳过；
- 请求参数（``date`` 传年份字符串、HYPZ 的 fundCode/year/callback 与 Referer）。
"""

import json
from datetime import date
from unittest.mock import MagicMock

import pandas as pd
import pytest

from app.services.adapters.akshare_adapter import fund_history


class _FakeAk:
    """假 akshare：只实现 `fund_portfolio_hold_em`，记录调用参数。"""

    def __init__(self, df=None, error=None):
        self._df = df
        self._error = error
        self.calls = []

    def fund_portfolio_hold_em(self, symbol, date):
        self.calls.append((symbol, date))
        if self._error is not None:
            raise self._error
        return self._df


# ── 持仓明细 ────────────────────────────────────────────────────────────────

# 行序故意打乱（4 季 → 1 季 → 2 季），证明排序靠报告期而不是行序
_HOLDINGS_DF = pd.DataFrame(
    [
        {
            '季度': '2025年4季度股票投资明细',
            '股票代码': '300750',
            '股票名称': '宁德时代',
            '占净值比例': '7.10',
            '持股数': '20.5',
            '持仓市值': '8800.00',
        },
        # 季度解析不出：噪声行，必须跳过
        {'季度': '合计', '股票代码': '', '股票名称': '', '占净值比例': '', '持股数': '', '持仓市值': ''},
        {
            '季度': '2025年1季度股票投资明细',
            '股票代码': '600519',
            '股票名称': '贵州茅台',
            '占净值比例': '8.50',
            '持股数': '12.34',
            '持仓市值': '12345.67',
        },
        {
            # 港股代码 5 位，原样保留不补零
            '季度': '2025年1季度股票投资明细',
            '股票代码': '00700',
            '股票名称': '腾讯控股',
            '占净值比例': 5.25,
            '持股数': 30.0,
            '持仓市值': 4567.8,
        },
        {
            '季度': '2025年2季度股票投资明细',
            '股票代码': '000001',
            '股票名称': '平安银行',
            '占净值比例': '3.30',
            '持股数': '100.0',
            '持仓市值': '1500.00',
        },
        {
            '季度': '2025年2季度股票投资明细',
            '股票代码': '000002',
            '股票名称': '万科A',
            '占净值比例': '2.20',
            '持股数': '80.0',
            '持仓市值': '900.00',
        },
        # 空股票代码行：同基金同期的噪声，跳过；同一行里「季度」仍有效，故该期仍存在
        {
            '季度': '2025年2季度股票投资明细',
            '股票代码': '',
            '股票名称': '',
            '占净值比例': '',
            '持股数': '',
            '持仓市值': '',
        },
    ]
)


def _install_fake_ak(monkeypatch, ak):
    monkeypatch.setattr(fund_history, '_get_akshare', lambda: ak)


def test_year_returns_all_quarters_ascending(monkeypatch):
    """2025 年 4 个标签里 Q1/Q2/Q4 有数据 → 返回 3 期（旧实现只会给出 Q4 一期）。"""
    ak = _FakeAk(_HOLDINGS_DF)
    _install_fake_ak(monkeypatch, ak)

    out = fund_history.fetch_fund_top_holdings_history('008261', 2025)

    assert [p['report_period'] for p in out] == ['2025Q1', '2025Q2', '2025Q4']
    assert [p['holding_basis'] for p in out] == ['top10', 'full', 'full']
    assert [p['report_date'] for p in out] == [
        date(2025, 3, 31),
        date(2025, 6, 30),
        date(2025, 12, 31),
    ]
    assert {p['fund_code'] for p in out} == {'008261'}
    # 请求必须显式带年份（上游默认值硬编码旧年份）
    assert ak.calls == [('008261', '2025')]


def test_holdings_fields_rank_and_stock_codes(monkeypatch):
    _install_fake_ak(monkeypatch, _FakeAk(_HOLDINGS_DF))

    out = fund_history.fetch_fund_top_holdings_history('008261', 2025)
    by_period = {p['report_period']: p for p in out}

    q1 = by_period['2025Q1']
    assert [h['rank'] for h in q1['holdings']] == [1, 2]
    assert [h['stock_code'] for h in q1['holdings']] == ['600519', '00700']
    assert q1['holdings'][0] == {
        'stock_code': '600519',
        'stock_name': '贵州茅台',
        'ratio': 8.5,
        'shares': 12.34,
        'market_value': 12345.67,
        'rank': 1,
    }
    assert q1['holdings'][1]['stock_code'] == '00700'  # 港股 5 位不补零
    assert q1['holdings'][1]['ratio'] == 5.25

    # Q2 的空代码行被跳过（不产出 stock_code 为空的行），有效行 rank 仍从 1 起
    q2 = by_period['2025Q2']
    assert [h['stock_code'] for h in q2['holdings']] == ['000001', '000002']
    assert [h['rank'] for h in q2['holdings']] == [1, 2]
    assert q2['holdings'][0]['ratio'] == 3.3

    q4 = by_period['2025Q4']
    assert [h['stock_code'] for h in q4['holdings']] == ['300750']
    assert q4['holdings'][0]['rank'] == 1


def test_noise_quarter_label_does_not_create_period(monkeypatch):
    _install_fake_ak(monkeypatch, _FakeAk(_HOLDINGS_DF))

    out = fund_history.fetch_fund_top_holdings_history('008261', 2025)

    assert '合计' not in [p['report_period'] for p in out]
    assert len(out) == 3


@pytest.mark.parametrize(
    'df',
    [
        None,
        pd.DataFrame(),
        pd.DataFrame([{'别的列': 1}]),  # 缺 `季度` 列
    ],
    ids=['none', 'empty', 'no-quarter-column'],
)
def test_empty_or_unusable_df_returns_empty_list(monkeypatch, df):
    _install_fake_ak(monkeypatch, _FakeAk(df))

    assert fund_history.fetch_fund_top_holdings_history('008261', 2025) == []


def test_holdings_df_with_only_unparseable_labels_returns_empty_list(monkeypatch):
    df = pd.DataFrame([{'季度': '合计', '股票代码': '600519', '股票名称': '贵州茅台'}])
    _install_fake_ak(monkeypatch, _FakeAk(df))

    assert fund_history.fetch_fund_top_holdings_history('008261', 2025) == []


def test_akshare_error_returns_empty_list_without_raising(monkeypatch):
    _install_fake_ak(monkeypatch, _FakeAk(error=RuntimeError('upstream down')))

    assert fund_history.fetch_fund_top_holdings_history('008261', 2025) == []


# ── 行业配置 ────────────────────────────────────────────────────────────────

_HYPZ_Q1 = {
    'Quarter': '1',
    'JZRQ': '2025-03-31',
    'HYPZInfo': [
        {'HYDM': 'C', 'HYMC': '制造业', 'ZJZBL': '40.12'},
        {'HYDM': '25', 'HYMC': '非必需消费品', 'ZJZBL': 5.5},
    ],
}
_HYPZ_Q2 = {
    'Quarter': 2,
    'JZRQ': '2025-06-30',
    'HYPZInfo': [{'HYDM': 'C', 'HYMC': '制造业', 'ZJZBL': '42.00'}],
}
_HYPZ_Q4 = {
    'Quarter': '4',
    'JZRQ': '2025-12-31',
    'HYPZInfo': [{'HYDM': 'J', 'HYMC': '金融业', 'ZJZBL': '11.10'}],
}


def _hypz_body(quarters) -> str:
    payload = {'Data': {'QuarterInfos': quarters}, 'ErrCode': 0}
    return f'callback({json.dumps(payload, ensure_ascii=False)})'


def _stub_hypz(monkeypatch, body, *, raise_for_status=None, calls=None):
    resp = MagicMock()
    resp.text = body
    if raise_for_status is not None:
        resp.raise_for_status.side_effect = raise_for_status

    def fake_get(url, params=None, headers=None, timeout=None):
        if calls is not None:
            calls.append({'url': url, 'params': params, 'headers': headers, 'timeout': timeout})
        return resp

    monkeypatch.setattr(fund_history.requests, 'get', fake_get)
    return resp


def test_industry_returns_all_quarters_ascending(monkeypatch):
    calls = []
    # 行序故意打乱（4 → 2 → 1），并混入无效条目
    body = _hypz_body(
        [
            _HYPZ_Q4,
            'not-a-dict',
            {'Quarter': '9', 'JZRQ': '2025-09-30', 'HYPZInfo': [{'HYDM': 'C', 'HYMC': '制造业', 'ZJZBL': '1'}]},
            _HYPZ_Q2,
            {'Quarter': 'x', 'JZRQ': '2025-03-31', 'HYPZInfo': [{'HYDM': 'C', 'HYMC': '制造业', 'ZJZBL': '1'}]},
            {'Quarter': '3', 'JZRQ': '', 'HYPZInfo': [{'HYDM': 'C', 'HYMC': '制造业', 'ZJZBL': '1'}]},
            # 有效期次但无行业行（空 HYPZInfo）→ 该期不出
            {'Quarter': '3', 'JZRQ': '2025-09-30', 'HYPZInfo': []},
            _HYPZ_Q1,
        ]
    )
    _stub_hypz(monkeypatch, body, calls=calls)

    out = fund_history.fetch_fund_industry_allocation_history('008261', 2025)

    assert [p['report_period'] for p in out] == ['2025Q1', '2025Q2', '2025Q4']
    assert [p['report_date'] for p in out] == [
        date(2025, 3, 31),
        date(2025, 6, 30),
        date(2025, 12, 31),
    ]
    assert {p['fund_code'] for p in out} == {'008261'}

    q1 = out[0]
    assert q1['items'] == [
        {'industry_code': 'C', 'industry_name': '制造业', 'scheme': 'csrc', 'ratio': 40.12},
        {'industry_code': '25', 'industry_name': '非必需消费品', 'scheme': 'gics', 'ratio': 5.5},
    ]
    assert out[1]['items'] == [{'industry_code': 'C', 'industry_name': '制造业', 'scheme': 'csrc', 'ratio': 42.0}]
    assert out[2]['items'] == [{'industry_code': 'J', 'industry_name': '金融业', 'scheme': 'csrc', 'ratio': 11.1}]

    # 请求参数：year 必须是报告年份字符串，带 callback 与 Referer（东财反爬）
    assert calls[0]['params'] == {'fundCode': '008261', 'year': '2025', 'callback': 'callback'}
    assert calls[0]['headers'] == {'Referer': 'https://fundf10.eastmoney.com/'}
    assert calls[0]['url'] == fund_history._EM_HYPZ_URL


def test_industry_only_invalid_entries_returns_empty_list(monkeypatch):
    body = _hypz_body(
        [
            'not-a-dict',
            {'Quarter': '0', 'JZRQ': '2025-03-31', 'HYPZInfo': [{'HYDM': 'C', 'HYMC': '制造业', 'ZJZBL': '1'}]},
            {'Quarter': '5', 'JZRQ': '2025-12-31', 'HYPZInfo': [{'HYDM': 'C', 'HYMC': '制造业', 'ZJZBL': '1'}]},
            {'Quarter': '2', 'JZRQ': '', 'HYPZInfo': [{'HYDM': 'C', 'HYMC': '制造业', 'ZJZBL': '1'}]},
            {'Quarter': '2', 'JZRQ': '2025-06-30', 'HYPZInfo': [{'HYDM': '', 'HYMC': '', 'ZJZBL': '0'}]},
        ]
    )
    _stub_hypz(monkeypatch, body)

    assert fund_history.fetch_fund_industry_allocation_history('008261', 2025) == []


def test_industry_report_date_falls_back_to_period_end_when_jzrq_not_iso(monkeypatch):
    # JZRQ 前 4 位是年份数字（通过有效性校验）但不是完整 ISO 日期 → 回退报告期截止日
    body = _hypz_body([{'Quarter': '3', 'JZRQ': '2025', 'HYPZInfo': [{'HYDM': 'C', 'HYMC': '制造业', 'ZJZBL': '2'}]}])
    _stub_hypz(monkeypatch, body)

    out = fund_history.fetch_fund_industry_allocation_history('008261', 2025)

    assert [p['report_period'] for p in out] == ['2025Q3']
    assert out[0]['report_date'] == date(2025, 9, 30)


@pytest.mark.parametrize(
    'body',
    ['', 'callback()', 'callback(null)', 'callback(not-json)', 'not a json body'],
    ids=['empty', 'empty-callback', 'null', 'bad-json', 'plain-text'],
)
def test_industry_bad_payload_returns_empty_list(monkeypatch, body):
    _stub_hypz(monkeypatch, body)

    assert fund_history.fetch_fund_industry_allocation_history('008261', 2025) == []


def test_industry_http_error_returns_empty_list_without_raising(monkeypatch):
    _stub_hypz(monkeypatch, '', raise_for_status=RuntimeError('http 500'))

    assert fund_history.fetch_fund_industry_allocation_history('008261', 2025) == []
