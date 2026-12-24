# -*- coding: utf-8 -*-
"""东财日线取数单测（#3817）：解析形态 + 熔断语义。不联网。"""

import pytest

from app.services.adapters import eastmoney_series


class _FakeResp:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


@pytest.fixture(autouse=True)
def _reset_breaker():
    eastmoney_series.reset_breaker()
    yield
    eastmoney_series.reset_breaker()


def test_parses_dates_and_closes(monkeypatch):
    calls = []

    def fake_get(url, params=None, headers=None, timeout=None):
        calls.append(params['secid'])
        return _FakeResp({'data': {'klines': ['2026-12-17,100.5', '2026-12-18,101.25']}})

    monkeypatch.setattr(eastmoney_series.requests, 'get', fake_get)

    dates, closes = eastmoney_series.fetch_series_eastmoney('100.N225', days=10)

    assert calls == ['100.N225']
    assert dates == ['2026-12-17', '2026-12-18']
    assert closes == [100.5, 101.25]
    assert eastmoney_series.is_blocked() is False


def test_empty_klines_raises_and_opens_breaker(monkeypatch):
    def fake_get(url, params=None, headers=None, timeout=None):
        return _FakeResp({'data': {'klines': []}})

    monkeypatch.setattr(eastmoney_series.requests, 'get', fake_get)

    with pytest.raises(ValueError):
        eastmoney_series.fetch_series_eastmoney('100.UDI')

    assert eastmoney_series.is_blocked() is True


def test_breaker_short_circuits_without_request(monkeypatch):
    """熔断窗口内不得再打东财：7 个资产共用一条通道，失败后逐个重试会变成请求风暴。"""
    attempts = []

    def boom(*args, **kwargs):
        attempts.append(1)
        raise ConnectionError('Remote end closed connection without response')

    monkeypatch.setattr(eastmoney_series.requests, 'get', boom)

    with pytest.raises(ValueError):
        eastmoney_series.fetch_series_eastmoney('100.N225')
    assert len(attempts) == 1

    with pytest.raises(ValueError):
        eastmoney_series.fetch_series_eastmoney('2.932000')
    assert len(attempts) == 1  # 第二次直接熔断，没有新连接


def test_reset_breaker_allows_retry(monkeypatch):
    def boom(*args, **kwargs):
        raise ConnectionError('blocked')

    monkeypatch.setattr(eastmoney_series.requests, 'get', boom)
    with pytest.raises(ValueError):
        eastmoney_series.fetch_series_eastmoney('100.UDI')
    assert eastmoney_series.is_blocked() is True

    eastmoney_series.reset_breaker()
    assert eastmoney_series.is_blocked() is False
