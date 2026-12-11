# -*- coding: utf-8 -*-
"""红利温度计抓取层：签名、日期归一、五档映射、回测字段。"""

from base64 import b64decode
from datetime import date

import pytest

from app.services.thermometer import southern_bonus as sb


def test_sign_is_aes_cbc_and_round_trips():
    """签名必须是「能解回原文」的 AES-CBC，而不是随便一串 base64。"""
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    reqrandom = '0123456789ABCDEF'
    token = sb.sign(reqrandom)
    raw = b64decode(token)
    assert len(raw) % 16 == 0
    decryptor = Cipher(algorithms.AES(sb.SIGN_KEY), modes.CBC(sb.SIGN_KEY)).decryptor()
    plain = decryptor.update(raw) + decryptor.finalize()
    assert plain[: -plain[-1]] == reqrandom.encode()


def test_sign_is_deterministic_for_same_input():
    """同一 reqrandom 必须得同一 token（否则「逐字节验证过」的口径不成立）。"""
    assert sb.sign('AAAAAAAAAAAAAAAA') == sb.sign('AAAAAAAAAAAAAAAA')


@pytest.mark.parametrize(
    ('raw', 'expected'),
    [
        ('20261210', date(2026, 12, 10)),
        ('2026-12-10', date(2026, 12, 10)),
        ('', None),
        ('2026', None),
    ],
)
def test_parse_trade_date(raw, expected):
    assert sb.parse_trade_date(raw) == expected


@pytest.mark.parametrize(
    ('value', 'zone'),
    [
        (0, '超低温'),
        (19.9, '超低温'),
        (20, '低温'),
        (39.9, '低温'),
        (40, '中温'),
        (59.9, '中温'),
        (60, '高温'),
        (79.9, '高温'),
        (80, '超高温'),
        (100, '超高温'),
    ],
)
def test_zone_of_boundaries(value, zone):
    assert sb.zone_of(value) == zone


def test_snapshot_zone_prefers_upstream_section_name():
    """上游 section_name 是权威档名：即使数值卡在边界也以它为准。"""
    assert sb.snapshot_zone({'temperature_num': '20', 'section_name': '超低温'}) == '超低温'
    assert sb.snapshot_zone({'temperature_num': '90'}) == '超高温'


def test_snapshot_backtest_keeps_upstream_fields():
    snapshot = {
        'periodBackInfoList': [
            {'period': '1_year', 'avg_return': '12.3', 'win_rate': '78'},
            {'period': '3_year', 'avg_return': '45.6', 'win_rate': '91'},
            {'period': None},
            'not-a-dict',
        ]
    }
    # 代号 → 中文：上游 '1_year' 不该出现在界面上；未知代号原样保留（不吞数据）
    assert sb.snapshot_backtest(snapshot) == [
        {'period': '1_year', 'period_label': '1年', 'avg_return': '12.3', 'win_rate': '78'},
        {'period': '3_year', 'period_label': '3年', 'avg_return': '45.6', 'win_rate': '91'},
    ]


def test_fetch_history_normalizes_and_drops_bad_rows(monkeypatch):
    """日期/温度缺失的行必须丢弃，而不是变成 None 混进序列。"""
    payload = {
        'historyTemperature': [
            {'trade_date': '20261209', 'temperature_num': '55', 'section_name': '中温', 'index_num': '3900'},
            {'trade_date': '', 'temperature_num': '50'},
            {'trade_date': '20261210', 'temperature_num': None},
            {'trade_date': '20200102', 'temperature_num': '43', 'section_name': '中温', 'index_num': '2864'},
        ]
    }
    monkeypatch.setattr(sb, '_call', lambda *a, **kw: payload)
    rows = sb.fetch_history()
    assert [r['trade_date'] for r in rows] == [date(2020, 1, 2), date(2026, 12, 9)]
    assert rows[-1]['temperature_num'] == 55.0


def test_fetch_history_raises_when_all_rows_bad(monkeypatch):
    monkeypatch.setattr(sb, '_call', lambda *a, **kw: {'historyTemperature': [{'trade_date': 'x'}]})
    with pytest.raises(sb.SouthernBonusError):
        sb.fetch_history()


def test_business_code_mismatch_raises(monkeypatch):
    class _Resp:
        status_code = 200

        @staticmethod
        def json():
            return {'code': 'ETS-5BP9999', 'message': 'boom'}

        @staticmethod
        def raise_for_status():
            return None

    monkeypatch.setattr(sb.requests, 'post', lambda *a, **kw: _Resp())
    with pytest.raises(sb.SouthernBonusError):
        sb.fetch_snapshot()


def test_build_records_uses_upstream_trade_date_not_collect_time():
    """记录日期必须是上游交易日：用采集日会让「今天的温度」指向昨天的数据。"""
    from datetime import datetime

    snapshot = {
        'trade_date': '20261210',
        'temperature_num': '90',
        'temperature_type': '5',
        'valuation_num': 93,
        'crowding_num': 91,
        'sentiment_num': 86,
        'periodBackInfoList': [{'period': '1年', 'avg_return': '3.1', 'win_rate': '61'}],
        'configInfoList': [{'temperature_type': '5', 'temperature_describe': '红利拥挤'}],
    }
    records = sb.build_records(snapshot, collected_at=datetime(2026, 12, 11, 20, 0))
    single, composite = records
    assert single['collected_at'] == date(2026, 12, 10)
    assert single['label'] == '超高温'
    assert composite['collected_at'] == date(2026, 12, 10)
    assert composite['data']['breakdown'] == {'valuation': 93.0, 'crowding': 91.0, 'sentiment': 86.0}
    assert composite['data']['backtest'][0]['win_rate'] == '61'
    assert composite['data']['zone_note'] == '红利拥挤'


def test_build_records_appends_history_rows():
    snapshot = {'trade_date': '20261210', 'temperature_num': 90, 'temperature_type': '5'}
    history = [{'trade_date': date(2020, 1, 2), 'temperature_num': 43.0, 'section_name': '中温'}]
    records = sb.build_records(snapshot, history)
    assert len(records) == 3
    assert records[2]['kind'] == 'single_history'
    assert records[2]['label'] == '中温'


def test_build_records_rejects_empty_temperature():
    with pytest.raises(sb.SouthernBonusError):
        sb.build_records({'trade_date': '20261210'})
