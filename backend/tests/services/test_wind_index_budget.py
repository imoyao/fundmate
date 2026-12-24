# -*- coding: utf-8 -*-
"""`wind_index` QPS 节流与额度熔断单测（#4000 成本红线）。"""

import pytest

from app.services.adapters import wind_index, wind_index_budget


class _FakeProvider:
    name = 'wind'

    def __init__(self, transport=None):
        self._transport = transport or _FakeTransport()

    def scope_of(self, capability):
        return capability

    def build_transport(self, _post):
        return self._transport

    def tool_for(self, _capability):
        return 'get_index_kline'

    def map_args(self, _capability, **kwargs):
        return kwargs

    def extract(self, text, columns=None):
        return text


class _FakeProviderWithTransport(_FakeProvider):
    def __init__(self, transport):
        super().__init__(transport)


class _FakeTransport:
    def __init__(self, fail_on=None, exc=None):
        self.fail_on = fail_on
        self.exc = exc or RuntimeError('账户积分余额不足，无法完成当前操作')
        self.calls = []

    def call_tool(self, _tool, args, token=None):
        code = args['windcode']
        self.calls.append(code)
        if code == self.fail_on:
            raise self.exc
        return [{'TIME': '2026-12-23T00:00:00.000+08:00', 'MATCH': '1000.5'}]


@pytest.fixture(autouse=True)
def _isolate(monkeypatch):
    wind_index_budget.reset()
    monkeypatch.setattr(wind_index, 'get_provider', lambda _name: _FakeProvider())
    monkeypatch.setattr(wind_index, 'resolve_token', lambda *_a, **_k: 'tok')
    yield
    wind_index_budget.reset()


def test_throttle_between_codes(monkeypatch):
    """多只连发时相邻调用间隔不小于最小节流值。"""
    sleeps = []
    clock = [1000.0]

    def _fake_sleep(seconds):
        sleeps.append(seconds)
        clock[0] += seconds

    monkeypatch.setattr(wind_index_budget.time, 'sleep', _fake_sleep)
    monkeypatch.setattr(wind_index_budget.time, 'time', lambda: clock[0])

    out = wind_index.fetch_index_daily_many(['801010', '801030', '801040'])
    assert out['errors'] == {}
    assert len(out['rows']) == 3
    assert len(sleeps) == 2
    assert all(s >= wind_index_budget.MIN_INTERVAL_SECONDS for s in sleeps)


def test_quota_error_stops_remaining_codes(monkeypatch):
    """余额不足后同批剩余代码不再发请求，避免无效计费/限流。"""
    transport = _FakeTransport(fail_on='801030')
    monkeypatch.setattr(wind_index, 'get_provider', lambda _n: _FakeProviderWithTransport(transport))
    monkeypatch.setattr(wind_index_budget.time, 'sleep', lambda _s: None)

    codes = ['801010', '801030', '801040', '801050']
    out = wind_index.fetch_index_daily_many(codes)
    assert transport.calls == ['801010', '801030']
    assert '801010' in out['rows']
    for code in codes[2:]:
        assert '额度/频率熔断中' in out['errors'][code]
    assert wind_index_budget.in_cooldown()
    assert wind_index_budget.cooldown_reason() == '账户积分余额不足'


def test_qps_error_short_cooldown_and_recovery(monkeypatch):
    """QPS 超限进 90 秒短冷却，窗口过后恢复请求。"""
    transport = _FakeTransport(fail_on='801030', exc=RuntimeError('当前账号 QPS 超过限制'))
    monkeypatch.setattr(wind_index, 'get_provider', lambda _n: _FakeProviderWithTransport(transport))
    monkeypatch.setattr(wind_index_budget.time, 'sleep', lambda _s: None)
    clock = [1000.0]
    monkeypatch.setattr(wind_index_budget.time, 'time', lambda: clock[0])

    out = wind_index.fetch_index_daily_many(['801010', '801030', '801040'])
    assert transport.calls == ['801010', '801030']
    assert wind_index_budget.cooldown_reason() == 'QPS 超限'

    clock[0] += 91
    out2 = wind_index.fetch_index_daily_many(['801040'])
    assert '801040' in out2['rows']
    assert transport.calls[-1] == '801040'


def test_non_quota_error_does_not_trip_breaker(monkeypatch):
    """普通故障（连接超时）不触发熔断，后续代码照常尝试。"""
    transport = _FakeTransport(fail_on='801030', exc=RuntimeError('连接超时'))
    monkeypatch.setattr(wind_index, 'get_provider', lambda _n: _FakeProviderWithTransport(transport))
    monkeypatch.setattr(wind_index_budget.time, 'sleep', lambda _s: None)

    out = wind_index.fetch_index_daily_many(['801010', '801030', '801040'])
    assert transport.calls == ['801010', '801030', '801040']
    assert not wind_index_budget.in_cooldown()
    assert '801040' in out['rows']


def test_note_error_returns_false_for_unknown():
    assert wind_index_budget.note_error(RuntimeError('上游返回结构异常')) is False
    assert not wind_index_budget.in_cooldown()
    assert wind_index_budget.note_error(RuntimeError('积分余额不足')) is True
    assert wind_index_budget.in_cooldown()
