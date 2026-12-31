# -*- coding: utf-8 -*-
"""#1941 覆盖面扩大：规模史「按需回补」的触发策略（仿 fund_nav_on_demand 的四条闸门）。

重点不是「能不能触发」，而是**会不会把外部源打爆**：
防抖（同只 30 分钟一次）、全局节流（任意两只间隔 ≥3 秒）、一键关停、期数够了不触发。
另有一条防「误触发」：**期数够 5 期就不得触发**（否则每次打开详情页都回补一轮）。
"""

from __future__ import annotations

import pytest

from app.services.fund import fund_scale_on_demand as mod


@pytest.fixture(autouse=True)
def _clean_state(monkeypatch):
    from app.core.cache import CacheService

    monkeypatch.setattr(mod, '_cache', CacheService(namespace='test_scale_on_demand'))
    mod.reset_attempt_state()
    yield
    mod.reset_attempt_state()


@pytest.fixture
def triggered(monkeypatch):
    """记录 `async_backfill.trigger_backfill` 的调用参数。"""
    calls = []

    def _fake_trigger(asset_type, code):
        calls.append((asset_type, code))

    from app.services.common import async_backfill

    monkeypatch.setattr(async_backfill, 'trigger_backfill', _fake_trigger)
    return calls


class TestNeedsBackfill:
    """判定：只看**期数**够不够（不是「数据看起来旧」）。"""

    def test_fewer_than_min_periods_needs(self):
        assert mod.needs_backfill(0) is True
        assert mod.needs_backfill(4) is True

    def test_exactly_min_periods_is_enough(self):
        # 5 期 = 最新 + 4 期前 ⇒ RF2 算得出来，不该再打上游
        assert mod.needs_backfill(mod.MIN_PERIODS) is False
        assert mod.needs_backfill(20) is False

    def test_min_periods_matches_scale_surge_requirement(self):
        """`MIN_PERIODS` 必须与 `scale_surge` 的回看期数一致（漏改一处就会「补了仍算不出」）。"""
        from app.services.analytics.scale_surge import SCALE_SURGE_LOOKBACK_QUARTERS

        assert mod.MIN_PERIODS == SCALE_SURGE_LOOKBACK_QUARTERS + 1


class TestTriggerGates:
    def test_triggers_when_short(self, triggered):
        assert mod.maybe_trigger_scale_backfill('000001', 0) is True
        assert triggered == [('scale', '000001')]

    def test_does_not_trigger_when_enough(self, triggered):
        assert mod.maybe_trigger_scale_backfill('000001', mod.MIN_PERIODS) is False
        assert triggered == []

    def test_debounce_same_fund(self, triggered):
        """同一只基金 30 分钟内只触发一次。"""
        assert mod.maybe_trigger_scale_backfill('000001', 0) is True
        mod._last_trigger_at = None  # 绕开全局节流，只测防抖
        assert mod.maybe_trigger_scale_backfill('000001', 0) is False
        assert len(triggered) == 1

    def test_global_throttle(self, triggered):
        """全局节流：任意两只间隔 < 3 秒 ⇒ 第二只不触发。"""
        assert mod.maybe_trigger_scale_backfill('000001', 0) is True
        assert mod.maybe_trigger_scale_backfill('000002', 0) is False
        assert len(triggered) == 1

    def test_kill_switch(self, monkeypatch, triggered):
        monkeypatch.setenv('FUND_SCALE_ON_DEMAND_ENABLED', '0')
        assert mod.enabled() is False
        assert mod.maybe_trigger_scale_backfill('000001', 0) is False
        assert triggered == []

    def test_empty_code_does_nothing(self, triggered):
        assert mod.maybe_trigger_scale_backfill('   ', 0) is False
        assert triggered == []

    def test_trigger_failure_does_not_raise(self, monkeypatch):
        from app.services.common import async_backfill

        def _boom(*_args, **_kw):
            raise RuntimeError('boom')

        monkeypatch.setattr(async_backfill, 'trigger_backfill', _boom)
        assert mod.maybe_trigger_scale_backfill('000001', 0) is False


class TestSwitchSemantics:
    """开关语义照 fund_nav_on_demand 体例：空值 / 乱值不改变默认（默认开）。"""

    def test_empty_or_garbage_keeps_enabled(self, monkeypatch):
        for value in ('', ' ', 'maybe', '2'):
            monkeypatch.setenv('FUND_SCALE_ON_DEMAND_ENABLED', value)
            assert mod.enabled() is True, f'{value!r} 不该关停链路'

    def test_off_values_disable(self, monkeypatch):
        for value in ('0', 'false', 'no', 'off', 'FALSE'):
            monkeypatch.setenv('FUND_SCALE_ON_DEMAND_ENABLED', value)
            assert mod.enabled() is False, f'{value!r} 应当关停'
