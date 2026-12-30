# -*- coding: utf-8 -*-
"""fundfof 基金健康度纯函数与降级回归（2026-12-17）。

不发真实网络：HTTP 全部 patch；空数据/异常/关停一律返回 None，不造 0。
"""

from __future__ import annotations

import pytest

from app.services.fundfof import fundfof_fund_health as health


class TestParsers:
    def test_of_code_normalizes_bare_and_suffixed_codes(self):
        assert health.of_code('110011') == '110011.OF'
        assert health.of_code('110011.OF') == '110011.OF'
        assert health.of_code('110011J.OF') == '110011.OF'
        assert health.of_code('') == ''

    def test_drawdown_payload_uses_absolute_values_and_honest_none(self):
        result = health.parse_drawdown_payload(
            {
                'success': True,
                'data': {'max_drawdown': -0.308659, 'current_drawdown': -0.262851},
            }
        )
        assert result['max_drawdown'] == pytest.approx(0.308659)
        assert result['current_drawdown'] == pytest.approx(0.262851)
        assert health.parse_drawdown_payload({'success': False}) == {
            'max_drawdown': None,
            'current_drawdown': None,
        }

    def test_scale_payload_picks_latest_two_reports(self):
        result = health.parse_scale_payload(
            {
                'success': True,
                'data': [
                    {'report_date': '2026-06-30', 'total_asset': 20.0},
                    {'report_date': '2026-09-30', 'total_asset': 15.0},
                ],
            }
        )
        assert result['latest_report_date'] == '2026-09-30'
        assert result['latest_scale'] == 15.0
        assert result['scale_change_ratio'] == pytest.approx(-0.25)

    def test_degenerate_payloads_are_empty_not_zero(self):
        for payload in [None, [], {'success': True, 'data': []}]:
            result = health.parse_scale_payload(payload)
            assert result['latest_scale'] is None


class TestFetch:
    def test_kill_switch_sends_no_request(self, monkeypatch):
        monkeypatch.setenv('FUNDOF_FUND_HEALTH_ENABLED', '0')
        monkeypatch.setattr(
            health.requests,
            'get',
            lambda *a, **kw: pytest.fail('关停后不得发请求'),
        )
        result = health.fetch_fund_health('110011')
        assert result['health_flags'] == []
        assert result['max_drawdown_1y'] is None

    def test_flags_are_facts_only_and_degrade_on_error(self, monkeypatch):
        monkeypatch.setenv('FUNDOF_FUND_HEALTH_ENABLED', '1')
        payloads = {
            'max-drawdown': {
                'success': True,
                'data': {'max_drawdown': -0.35, 'current_drawdown': -0.1},
            },
            'scale-history': {
                'success': True,
                'data': [
                    {'report_date': '2026-06-30', 'total_asset': 20.0},
                    {'report_date': '2026-09-30', 'total_asset': 15.0},
                ],
            },
        }

        def fake_get(url, **kwargs):
            resp = type('Resp', (), {})()
            resp.raise_for_status = lambda: None
            key = 'max-drawdown' if 'max-drawdown' in url else 'scale-history'
            resp.json = lambda: payloads[key]
            return resp

        monkeypatch.setattr(health.requests, 'get', fake_get)
        result = health.fetch_fund_health('110011')
        assert result['max_drawdown_1y'] == pytest.approx(0.35)
        assert result['health_flags'] == ['近一年回撤较大', '最新披露规模环比下降']

        def failing_get(url, **kwargs):
            raise RuntimeError('offline')

        monkeypatch.setattr(health.requests, 'get', failing_get)
        degraded = health.fetch_fund_health('110011')
        assert degraded['max_drawdown_1y'] is None
        assert degraded['health_flags'] == []
