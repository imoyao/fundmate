# -*- coding: utf-8 -*-
"""费率按需回补（2026-12-25）：判据、闸门与「不重复打源」的回归网。

重点不是「能不能触发」，而是**会不会把外部源打爆**：
同一只基金 30 分钟内只一次、全局节流、一键关停、档位齐全就不触发。
"""

from __future__ import annotations

import pytest

from app.services.fund import fund_fee_on_demand as mod

_FULL_LEDGER = {
    'purchase': [{'start_quota': 0, 'end_quota': None, 'rate': 0.015}],
    'redeem': [{'start_day': 0, 'end_day': 7, 'rate': 0.015}],
    'annual_cost': {'available': True},
}


@pytest.fixture(autouse=True)
def _clean_state(monkeypatch):
    from app.core.cache import CacheService

    monkeypatch.setattr(mod, '_cache', CacheService(namespace='test_fee_on_demand'))
    mod.reset_attempt_state()
    yield
    mod.reset_attempt_state()


@pytest.fixture
def triggered(monkeypatch):
    calls = []

    def _fake_trigger(asset_type, code):
        calls.append((asset_type, code))

    from app.services.common import async_backfill

    monkeypatch.setattr(async_backfill, 'trigger_backfill', _fake_trigger)
    return calls


class TestNeedsBackfill:
    def test_complete_ledger_does_not_need(self):
        assert mod.needs_backfill(_FULL_LEDGER) is False

    def test_missing_purchase_needs(self):
        assert mod.needs_backfill({**_FULL_LEDGER, 'purchase': []}) is True

    def test_missing_redeem_needs(self):
        assert mod.needs_backfill({**_FULL_LEDGER, 'redeem': []}) is True

    def test_missing_annual_cost_needs(self):
        assert mod.needs_backfill({**_FULL_LEDGER, 'annual_cost': {'available': False}}) is True

    def test_garbage_input_counts_as_gap(self):
        assert mod.needs_backfill(None) is True  # type: ignore[arg-type]


class TestTriggerGates:
    def test_triggers_when_incomplete(self, triggered):
        assert mod.maybe_trigger_fee_backfill('005827', {'purchase': []}) is True
        assert triggered == [('fee', '005827')]

    def test_does_not_trigger_when_complete(self, triggered):
        assert mod.maybe_trigger_fee_backfill('005827', _FULL_LEDGER) is False
        assert triggered == []

    def test_debounced_within_ttl(self, triggered, monkeypatch):
        monkeypatch.setattr(mod, '_MIN_TRIGGER_INTERVAL', 0.0)
        assert mod.maybe_trigger_fee_backfill('005827', {'purchase': []}) is True
        assert mod.maybe_trigger_fee_backfill('005827', {'purchase': []}) is False
        assert len(triggered) == 1

    def test_global_throttle(self, triggered):
        # 不同基金也要排队：节流不按 code 区分，防「遍历全市场」
        assert mod.maybe_trigger_fee_backfill('005827', {'purchase': []}) is True
        assert mod.maybe_trigger_fee_backfill('000001', {'purchase': []}) is False

    def test_kill_switch(self, triggered, monkeypatch):
        monkeypatch.setenv('FUND_FEE_ON_DEMAND_ENABLED', '0')
        assert mod.maybe_trigger_fee_backfill('005827', {'purchase': []}) is False
        assert triggered == []

    def test_blank_code_never_triggers(self, triggered):
        assert mod.maybe_trigger_fee_backfill('  ', {'purchase': []}) is False
