# -*- coding: utf-8 -*-
"""港股 K 线链路（新浪 ``stock_hk_daily``）单测。

不触网：用假 ak 对象喂 DataFrame，只验代码路由 / 列映射 / 窗口裁剪 / 降级口径，
同时锁住 A 股与 ETF 原路径不被港股分流影响。
"""

from datetime import date
from unittest.mock import patch

import pandas as pd
import pytest

from app.services.adapters.akshare_adapter import AkshareAdapter

_COLUMNS = ['date', 'open', 'high', 'low', 'close', 'volume', 'amount']


def _frame(rows):
    return pd.DataFrame(rows, columns=_COLUMNS)


class FakeAk:
    """只实现 stock_hk_daily；其余属性访问直接失败，证明未误走别的链路。"""

    def __init__(self, raw, qfq=None, qfq_error=None):
        self.raw = raw
        self.qfq = qfq
        self.qfq_error = qfq_error
        self.calls = []

    def stock_hk_daily(self, symbol, adjust=''):
        self.calls.append((symbol, adjust))
        if adjust == '':
            return self.raw
        if self.qfq_error is not None:
            raise self.qfq_error
        return self.qfq

    def __getattr__(self, name):
        raise AssertionError(f'不应调用 ak.{name}')


@pytest.fixture
def adapter():
    return AkshareAdapter()


def test_hk_symbol_routes_to_5_digit_sina_and_maps_all_fields(adapter):
    """HK00700 → stock_hk_daily('00700')；close 未复权、adj_close 前复权、本地裁剪。"""
    raw = _frame(
        [
            ['2026-12-15', 300, 310, 295, 305, 1000, 1],  # 窗口外，必须裁掉
            ['2026-12-16', 305, 315, 300, 310, 1100, 2],
            ['2026-12-17', 310, 320, 305, 315, 1200, 3],
        ]
    )
    qfq = _frame(
        [
            ['2026-12-15', 290, 300, 285, 295, 1000, 1],
            ['2026-12-16', 295, 305, 290, 300, 1100, 2],
            ['2026-12-17', 300, 310, 295, 305, 1200, 3],
        ]
    )
    fake = FakeAk(raw, qfq)
    with patch('app.core.akshare_lazy.get_akshare', return_value=fake):
        records = adapter.fetch_stock_price('HK00700', start_date=date(2026, 12, 16), end_date=date(2026, 12, 17))

    assert fake.calls == [('00700', ''), ('00700', 'qfq')]
    assert len(records) == 2
    first = records[0]
    assert first['symbol'] == 'HK00700'  # 保留调用方形态，与 price_history 目标池一致
    assert first['trade_date'] == date(2026, 12, 16)
    assert (first['open'], first['high'], first['low']) == (305.0, 315.0, 300.0)
    assert first['close'] == 310.0
    assert first['volume'] == 1100.0
    assert first['adj_close'] == 300.0
    assert first['source'] == 'akshare_sina'


@pytest.mark.parametrize('symbol', ['HK00700', 'hk700', '00700.HK'])
def test_hk_form_variants_all_route_to_5_digit_code(adapter, symbol):
    """三种港股写法都归一成 5 位裸码，且记录里保留原始入参形态。"""
    fake = FakeAk(_frame([['2026-12-17', 1, 2, 0.5, 1.5, 100, 0]]))
    with patch('app.core.akshare_lazy.get_akshare', return_value=fake):
        records = adapter.fetch_stock_price(symbol, start_date=date(2026, 12, 1), end_date=date(2026, 12, 31))

    assert fake.calls[0] == ('00700', '')
    assert records[0]['symbol'] == symbol


def test_qfq_failure_only_degrades_adj_close(adapter):
    """复权因子源异常 → adj_close 回退 close，未复权行情照常返回。"""
    fake = FakeAk(
        _frame([['2026-12-17', 300, 310, 295, 305, 1000, 1]]),
        qfq_error=RuntimeError('qfq factor down'),
    )
    with patch('app.core.akshare_lazy.get_akshare', return_value=fake):
        records = adapter.fetch_stock_price('HK00700', start_date=date(2026, 12, 1), end_date=date(2026, 12, 31))

    assert len(records) == 1
    assert records[0]['close'] == 305.0
    assert records[0]['adj_close'] == 305.0


def test_empty_raw_skips_qfq_request(adapter):
    """无未复权行情时不发第二次请求（不为一只空标的白烧上游配额）。"""
    fake = FakeAk(_frame([]))
    with patch('app.core.akshare_lazy.get_akshare', return_value=fake):
        assert adapter.fetch_stock_price('HK00700') == []

    assert fake.calls == [('00700', '')]


def test_no_window_argument_defaults_to_one_year_clip(adapter):
    """不传窗口时按默认一年裁剪：接口吐回的全历史不整段写库。"""
    fake = FakeAk(
        _frame(
            [
                ['2020-01-01', 1, 1, 1, 1, 1, 1],
                [date.today().isoformat(), 2, 2, 2, 2, 2, 2],
            ]
        )
    )
    with patch('app.core.akshare_lazy.get_akshare', return_value=fake):
        records = adapter.fetch_stock_price('HK00700')

    assert len(records) == 1
    assert records[0]['trade_date'] == date.today()


def test_bare_5_digit_code_is_not_treated_as_hk(adapter):
    """裸 5 位码不猜港股（与 to_security_code 的保守口径一致），也不碰上游。"""
    fake = FakeAk(_frame([['2026-12-17', 1, 2, 0.5, 1.5, 100, 0]]))
    with patch('app.core.akshare_lazy.get_akshare', return_value=fake):
        assert adapter.fetch_stock_price('00700') == []

    assert fake.calls == []


def test_a_share_path_is_unchanged(adapter):
    """A 股仍走 _fetch_daily_frame / _fetch_adj_close_map，不触发港股接口。"""
    raw = pd.DataFrame(
        [
            {
                'date': '2026-12-17',
                'open': 10,
                'high': 11,
                'low': 9,
                'close': 10.5,
                'volume': 100,
            }
        ]
    )
    fake = FakeAk(None)
    with (
        patch('app.core.akshare_lazy.get_akshare', return_value=fake),
        patch.object(adapter, '_fetch_daily_frame', return_value=(raw, 'akshare_sina')) as fetch_frame,
        patch.object(adapter, '_fetch_adj_close_map', return_value={date(2026, 12, 17): 10.0}),
    ):
        records = adapter.fetch_stock_price('SH600519', start_date=date(2026, 12, 1), end_date=date(2026, 12, 31))

    assert fake.calls == []
    assert fetch_frame.call_args.args[1:4] == ('stock', 'SH', '600519')
    assert records[0]['symbol'] == 'SH600519'
    assert records[0]['adj_close'] == 10.0
    assert records[0]['source'] == 'akshare_sina'


def test_etf_path_still_converts_em_volume_to_shares(adapter):
    """ETF 仍按 sec_type 分派，东财「手」→「股」的换算不被港股分流破坏。"""
    raw = pd.DataFrame(
        [
            {
                'date': '2026-12-17',
                'open': 1,
                'high': 2,
                'low': 0.5,
                'close': 1.5,
                'volume': 100,
            }
        ]
    )
    fake = FakeAk(None)
    with (
        patch('app.core.akshare_lazy.get_akshare', return_value=fake),
        patch.object(adapter, '_fetch_daily_frame', return_value=(raw, 'akshare_em')) as fetch_frame,
        patch.object(adapter, '_fetch_adj_close_map', return_value={}),
    ):
        records = adapter.fetch_stock_price('SH510050', start_date=date(2026, 12, 1), end_date=date(2026, 12, 31))

    assert fake.calls == []
    assert fetch_frame.call_args.args[1] == 'etf'
    assert records[0]['volume'] == 10000.0
