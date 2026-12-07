# -*- coding: utf-8 -*-
"""fundfof 外部临时源（#1431）的离线用例：开关 / 缓存与降级 / 字段映射 / 主链路优先级。

一律不打网络（HTTP 用 monkeypatch 替身），缓存指向 tmp_path。
"""

import json
import os

import pytest

from app.services.thermometer import fundfof_crowding as fc
from app.services.thermometer import industry_crowding as ic
from app.services.thermometer import sw_industry_source as sw

# 接口真实返回形状（字段名以 2026-09-14 实测为准）
FAKE_ITEMS = [
    {
        'code': '801010.SI',
        'name': '农林牧渔',
        'crowding': 44.4,
        'crowding_pct': 56.95,
        'turnover_ratio': 2.61,
        'turnover_pct': 99.79,
        'turnover_rate': 2.8,
        'turnover_rate_pct': 98.89,
        'ma60_ratio': 9.77,
        'ma60_pct': 4.96,
        'high60_ratio': 33.91,
        'high60_pct': 62.77,
        'margin_ratio': 27.62,
        'margin_pct': 8.11,
        'big_order': 70.57,
        'big_order_pct': None,
    },
    {'code': '801030.SI', 'name': '化工'},  # 缺 crowding 等必需字段：应被跳过
]

FAKE_PAYLOAD = {'success': True, 'trading_day': '2026-09-11', 'data': FAKE_ITEMS}


class _FakeResp:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self._payload


@pytest.fixture(autouse=True)
def _cache_in_tmp(tmp_path, monkeypatch):
    """缓存重定向到用例私有目录：不污染源码树、用例互不干扰。

    #1539：目录不再由模块级常量指定，而是**调用期**解析 env `CACHE_FILE_DIR`
    （`fc.fundfof_cache_dir()` → `<CACHE_FILE_DIR>/fundfof_crowding`），故这里只设 env。
    """
    monkeypatch.setenv('CACHE_FILE_DIR', str(tmp_path))
    monkeypatch.setenv('FUNDFOF_CROWDING_ENABLED', '1')
    # 显式关停申万补齐以隔离本类（开启态由 TestMergeSwBias 覆盖；默认值由守卫用例独立守住）
    monkeypatch.setenv('FUNDFOF_CROWDING_MERGE_SW_BIAS', '0')


class TestToggle:
    def test_disabled_returns_empty(self, monkeypatch):
        monkeypatch.setenv('FUNDFOF_CROWDING_ENABLED', '0')
        monkeypatch.setattr(fc.requests, 'get', lambda *a, **k: _FakeResp(FAKE_PAYLOAD))
        assert fc.enabled() is False
        assert fc.fetch_fundfof_crowding() == []

    @pytest.mark.parametrize('value', ['0', 'false', 'NO', 'off'])
    def test_off_values(self, monkeypatch, value):
        monkeypatch.setenv('FUNDFOF_CROWDING_ENABLED', value)
        assert fc.enabled() is False

    @pytest.mark.parametrize('value', ['1', 'true', 'yes', 'on', 'TRUE', 'ON'])
    def test_on_values(self, monkeypatch, value):
        monkeypatch.setenv('FUNDFOF_CROWDING_ENABLED', value)
        assert fc.enabled() is True


def test_enabled_defaults_to_off(monkeypatch):
    """`FUNDFOF_CROWDING_ENABLED` 默认必须是**关闭**（#1502 止血，2026-12-07）。

    为什么这条要钉住：本仓是 **public 仓库**，模块 docstring 里写着 `www.fundfof.com`、
    接口路径与字段映射——代码里能看到 = 全世界都能看到。一个**未授权**源不该在生产
    默认开启。与 `_merge_sw_bias_enabled` 的默认**开**相反，两者方向不同、不可混用。

    回归意义：这条用例把「默认值」钉成关闭。有人日后为了「先跑起来」把它改回默认开，
    本用例立刻转红。
    """
    monkeypatch.delenv('FUNDFOF_CROWDING_ENABLED', raising=False)
    assert fc.enabled() is False


def test_empty_string_does_not_enable_unauthorized_source(monkeypatch):
    """空串**不得**被当成开启——未授权源只能被显式打开。

    这条是 #1502 止血里最容易写错的一处：若沿用「不在关停名单里就算开」的旧写法，
    空串会命中兜底分支被判成**开**，于是「部署时环境变量没配」这种最常见的情形
    反而把未授权源打开了。故开关是显式白名单（`1/true/yes/on`）而非黑名单。
    """
    monkeypatch.setenv('FUNDFOF_CROWDING_ENABLED', '')
    assert fc.enabled() is False


@pytest.mark.parametrize('value', ['bogus', '2', 'enabled', 'yes please'])
def test_garbage_value_does_not_enable_unauthorized_source(monkeypatch, value):
    """乱值一律判关（fail-safe 方向）：配置写错时宁可少功能，不可静默开未授权源。"""
    monkeypatch.setenv('FUNDFOF_CROWDING_ENABLED', value)
    assert fc.enabled() is False


def test_merge_sw_bias_enabled_by_default(monkeypatch):
    """`FUNDFOF_CROWDING_MERGE_SW_BIAS` 默认必须是**开启**（#1566 回滚 #1512 的误诊默认值）。

    补齐路径调的是 `akshare.index_hist_sw`——其实现 `index_research_sw.py` 只有 `requests.get`，
    **不 import py_mini_racer**，与 V8 原生崩溃没有因果关系。关掉它只会丢行业 BIASn 三列。
    真正的 V8 并发风险由 `app/core/v8_guard.py` 在进程级覆盖。
    """
    monkeypatch.delenv('FUNDFOF_CROWDING_MERGE_SW_BIAS', raising=False)
    assert fc._merge_sw_bias_enabled() is True


@pytest.mark.parametrize('value', ['0', 'false', 'NO', 'off'])
def test_merge_sw_bias_disabled_by_explicit_off(monkeypatch, value):
    """显式 `0/false/no/off` 仍能关停（白名单语义保留，便于临时排查）。"""
    monkeypatch.setenv('FUNDFOF_CROWDING_MERGE_SW_BIAS', value)
    assert fc._merge_sw_bias_enabled() is False


class TestMapping:
    def test_fields_and_code_normalization(self):
        recs = fc.to_records({'items': FAKE_ITEMS})
        assert len(recs) == 1  # 缺必需字段的行被跳过
        rec = recs[0]
        assert rec['item_code'] == '801010'  # .SI 后缀归一化，与申万清单口径一致
        assert rec['item_name'] == '农林牧渔'
        assert rec['source'] == 'industry_crowding'
        assert rec['item_type'] == 'industry'
        assert rec['stale'] is False

        data = rec['data']
        assert data['crowding_pct'] == 56.95
        assert data['crowding_value'] == 44.4
        assert data['amount_pct'] == 2.61 and data['amount_pct_rank'] == 99.79
        assert data['turnover'] == 2.8 and data['turnover_rank'] == 98.89
        assert data['ma60_ratio'] == 9.77 and data['ma60_ratio_pct'] == 4.96
        assert data['high60_ratio'] == 33.91 and data['high60_ratio_pct'] == 62.77
        assert data['margin_ratio'] == 27.62 and data['margin_ratio_pct'] == 8.11
        assert data['big_order'] == 70.57
        assert data['big_order_pct'] is None  # 该接口实测为 null，不得用 0 顶替
        assert data['crowd_src'] == 'fundfof'
        assert 'fundfof' in data['note']
        # PB 三列为该接口不提供的维度：必须留空，绝不与其它口径混用
        assert data['multiple'] is None
        assert data['ind_pb'] is None
        assert data['mkt_pb'] is None

    def test_non_numeric_becomes_none(self):
        recs = fc.to_records(
            {'items': [{'code': '801010.SI', 'name': '农林牧渔', 'crowding': 'abc', 'ma60_pct': '--'}]}
        )
        assert recs[0]['data']['crowding_value'] is None
        assert recs[0]['data']['ma60_ratio_pct'] is None

    def test_bool_is_not_a_number(self):
        recs = fc.to_records({'items': [{'code': '801010.SI', 'name': '农林牧渔', 'crowding': True}]})
        assert recs[0]['data']['crowding_value'] is None

    def test_empty_items(self):
        assert fc.to_records({'items': []}) == []
        assert fc.to_records({}) == []


class TestCacheAndDegrade:
    def test_second_call_hits_cache(self, monkeypatch):
        calls = {'n': 0}

        def _get(*a, **k):
            calls['n'] += 1
            return _FakeResp(FAKE_PAYLOAD)

        monkeypatch.setattr(fc.requests, 'get', _get)
        first = fc.fetch_latest()
        assert calls['n'] == 1 and len(first['items']) == 2
        second = fc.fetch_latest()
        assert calls['n'] == 1  # 命中缓存，未再请求
        assert second['trading_day'] == '2026-09-11'

    def test_force_bypasses_cache(self, monkeypatch):
        calls = {'n': 0}

        def _get(*a, **k):
            calls['n'] += 1
            return _FakeResp(FAKE_PAYLOAD)

        monkeypatch.setattr(fc.requests, 'get', _get)
        fc.fetch_latest()
        fc.fetch_latest(force=True)
        assert calls['n'] == 2

    def test_falls_back_to_stale_cache_when_unreachable(self, monkeypatch):
        monkeypatch.setattr(fc.requests, 'get', lambda *a, **k: _FakeResp(FAKE_PAYLOAD))
        fc.fetch_latest()

        # 令缓存"过期"（早于 TTL 窗口），再让接口不可达 → 应降级用旧缓存而非返回空
        cache_file = fc._cache_file('sw')
        with open(cache_file, encoding='utf-8') as fh:
            payload = json.load(fh)
        payload['_cached_at'] = '2020-01-01T00:00:00'
        with open(cache_file, 'w', encoding='utf-8') as fh:
            json.dump(payload, fh, ensure_ascii=False)

        def _boom(*a, **k):
            raise RuntimeError('network down')

        monkeypatch.setattr(fc.requests, 'get', _boom)
        out = fc.fetch_latest()
        assert out is not None and len(out['items']) == 2

    def test_empty_when_unreachable_and_no_cache(self, monkeypatch):
        def _boom(*a, **k):
            raise RuntimeError('network down')

        monkeypatch.setattr(fc.requests, 'get', _boom)
        assert fc.fetch_latest() is None
        assert fc.fetch_fundfof_crowding() == []

    def test_bad_shape_does_not_write_cache(self, monkeypatch):
        monkeypatch.setattr(fc.requests, 'get', lambda *a, **k: _FakeResp({'success': False, 'message': 'boom'}))
        assert fc.fetch_latest() is None
        assert not fc._read_cache_any_age()


class TestMergeBias:
    def test_patches_bias_from_sw_source(self, monkeypatch):
        monkeypatch.setattr(sw, 'list_sw_industries', lambda: {'801010': '农林牧渔'})
        monkeypatch.setattr(
            sw,
            'fetch_sw_metrics',
            lambda *a, **k: {'801010': {'bias6': 1.5, 'bias20': -2.0, 'bias60': 3.5}},
        )
        recs = fc.to_records({'items': FAKE_ITEMS})
        fc._merge_sw_bias(recs)
        assert recs[0]['data']['bias6'] == 1.5
        assert recs[0]['data']['bias20'] == -2.0
        assert recs[0]['data']['bias60'] == 3.5

    def test_failure_is_silent(self, monkeypatch):
        monkeypatch.setattr(sw, 'list_sw_industries', lambda: (_ for _ in ()).throw(RuntimeError('boom')))
        recs = fc.to_records({'items': FAKE_ITEMS})
        fc._merge_sw_bias(recs)  # 不得抛异常
        assert 'bias6' not in recs[0]['data']

    def test_sw_source_partial_coverage(self, monkeypatch):
        """申万源只覆盖部分行业时：未覆盖的行保持无 BIAS 字段，不影响其它字段。"""
        monkeypatch.setattr(sw, 'list_sw_industries', lambda: {'801010': '农林牧渔', '801030': '化工'})
        monkeypatch.setattr(sw, 'fetch_sw_metrics', lambda *a, **k: {'801030': {'bias6': 9.9}})
        recs = fc.to_records({'items': [FAKE_ITEMS[0], {**FAKE_ITEMS[0], 'code': '801030.SI', 'name': '化工'}]})
        fc._merge_sw_bias(recs)
        by_code = {r['item_code']: r for r in recs}
        assert 'bias6' not in by_code['801010']['data']
        assert by_code['801030']['data']['bias6'] == 9.9
        assert by_code['801010']['data']['crowding_pct'] == 56.95  # 主数据未受影响


class TestMainChainPriority:
    def test_external_source_takes_precedence(self, monkeypatch):
        """外部源有数据时优先返回，且不再走 PB / 申万 / legulegu 路径。"""
        monkeypatch.setattr(ic, 'fetch_fundfof_crowding', lambda: [{'item_code': '801010'}])
        monkeypatch.setattr(ic, 'market_pb_series', lambda: (None, {'src': 'unreachable'}))
        assert ic.fetch_industry_crowding() == [{'item_code': '801010'}]

    def test_falls_through_when_external_empty(self, monkeypatch):
        """外部源为空（关停/不可达）时，行为与接入前一致：回落原三路径。"""
        monkeypatch.setattr(ic, 'fetch_fundfof_crowding', lambda: [])
        monkeypatch.setattr(ic, 'market_pb_series', lambda: (None, {'src': 'unreachable'}))
        monkeypatch.setattr(ic, '_sw_share_records', lambda: [{'item_code': '801030'}])
        assert ic.fetch_industry_crowding() == [{'item_code': '801030'}]


class TestTrackCategory:
    """赛道维度（#1431 决策）：category=track，落 track_crowding / concept，无 BIASn。"""

    def test_track_maps_to_concept_source(self):
        recs = fc.to_records({'items': FAKE_ITEMS}, 'track')
        assert recs[0]['source'] == 'track_crowding'
        assert recs[0]['item_type'] == 'concept'
        assert '赛道' in recs[0]['data']['note']

    def test_sw_maps_to_industry_source(self):
        recs = fc.to_records({'items': FAKE_ITEMS})
        assert recs[0]['source'] == 'industry_crowding'
        assert recs[0]['item_type'] == 'industry'

    def test_source_kind_marks_external(self):
        """前端据此显示「外部临时源」提示条，不依赖解析 note 文案。"""
        recs = fc.to_records({'items': FAKE_ITEMS}, 'track')
        assert recs[0]['data']['source_kind'] == 'external_temp'

    def test_numeric_code_normalized(self):
        """赛道 code 形态混杂：概念指数为数字（12693.0）、申万细分为 801030.SI。"""
        recs = fc.to_records(
            {
                'items': [
                    {'code': 12693.0, 'name': '光通信', 'crowding': 22.13},
                    {'code': '801030.SI', 'name': '基础化工', 'crowding': 1.0},
                ]
            },
            'track',
        )
        assert [r['item_code'] for r in recs] == ['12693', '801030']

    def test_unknown_category_falls_back_to_sw(self):
        recs = fc.to_records({'items': FAKE_ITEMS}, 'nope')
        assert recs[0]['source'] == 'industry_crowding'

    def test_track_cache_file_derived(self):
        """sw 用 `latest.json`，赛道派生 `latest_track.json`；两者同目录（#1539）。"""
        sw_path = fc._cache_file('sw')
        track_path = fc._cache_file('track')
        assert sw_path.endswith(fc.CACHE_FILE_NAME)
        assert track_path.endswith('_track.json')
        assert track_path != sw_path
        assert os.path.dirname(track_path) == os.path.dirname(sw_path) == fc.fundfof_cache_dir()

    def test_latest_passes_category_param(self, monkeypatch):
        seen = {}

        def _get(url, params=None, **kwargs):
            seen.update(params or {})
            return _FakeResp(FAKE_PAYLOAD)

        monkeypatch.setattr(fc.requests, 'get', _get)
        fc.fetch_latest('track', force=True)
        assert seen.get('category') == 'track'

    def test_track_does_not_merge_bias(self, monkeypatch):
        """赛道无行业乖离率：即使开关打开也不合并 BIASn。"""
        monkeypatch.setenv('FUNDFOF_CROWDING_MERGE_SW_BIAS', '1')
        monkeypatch.setattr(sw, 'list_sw_industries', lambda: {'12693': '光通信'})
        monkeypatch.setattr(sw, 'fetch_sw_metrics', lambda *a, **k: {'12693': {'bias6': 9.9}})
        monkeypatch.setattr(
            fc.requests,
            'get',
            lambda *a, **k: _FakeResp(
                {
                    'success': True,
                    'trading_day': '2026-09-11',
                    'data': [{'code': 12693.0, 'name': '光通信', 'crowding': 1.0}],
                }
            ),
        )
        recs = fc.fetch_fundfof_crowding('track')
        assert len(recs) == 1
        assert 'bias6' not in recs[0]['data']

    def test_track_returns_empty_when_disabled(self, monkeypatch):
        monkeypatch.setenv('FUNDFOF_CROWDING_ENABLED', '0')
        assert fc.fetch_fundfof_track_crowding() == []


def _history_payload(freq='weekly', mode='value', indicator='crowding'):
    return {
        'success': True,
        'dates': ['2026-09-04', '2026-09-11'],
        'data': [
            {'code': '801010.SI', 'name': '农林牧渔', 'values': [1.0, 2.0]},
            {'code': '801030.SI', 'name': '基础化工', 'values': [None, 3.0]},
        ],
        'freq': freq,
        'mode': mode,
        'indicator': indicator,
    }


class TestHistory:
    """趋势视图用的历史序列（不落库、按需代理 + 缓存）。"""

    def test_invalid_params_rejected_without_request(self, monkeypatch):
        def _boom(*a, **k):
            raise AssertionError('参数非法时不应发起请求')

        monkeypatch.setattr(fc.requests, 'get', _boom)
        assert fc.fetch_history(category='nope') is None
        assert fc.fetch_history(indicator='nope') is None
        assert fc.fetch_history(freq='daily') is None  # 实测 daily 会 422
        assert fc.fetch_history(mode='nope') is None

    def test_disabled_returns_none(self, monkeypatch):
        monkeypatch.setenv('FUNDFOF_CROWDING_ENABLED', '0')
        assert fc.fetch_history() is None

    def test_ok_then_cache_hit(self, monkeypatch):
        calls = {'n': 0, 'params': None}

        def _get(url, params=None, **kwargs):
            calls['n'] += 1
            calls['params'] = params
            assert url.endswith('/api/market/crowding/history')
            return _FakeResp(_history_payload())

        monkeypatch.setattr(fc.requests, 'get', _get)
        first = fc.fetch_history()
        assert first is not None
        assert first['items'][0]['name'] == '农林牧渔'
        assert first['source_kind'] == 'external_temp'
        assert calls['params'] == {'category': 'sw', 'indicator': 'crowding', 'freq': 'weekly', 'mode': 'value'}

        second = fc.fetch_history()
        assert second is not None and calls['n'] == 1  # 第二次命中磁盘缓存

    def test_monthly_and_mode_pct_forwarded(self, monkeypatch):
        seen = {}

        def _get(url, params=None, **kwargs):
            seen.update(params or {})
            return _FakeResp(_history_payload(freq='monthly', mode='pct'))

        monkeypatch.setattr(fc.requests, 'get', _get)
        out = fc.fetch_history(category='track', indicator='turnover_rate', freq='monthly', mode='pct')
        assert out is not None and out['freq'] == 'monthly'
        assert seen == {'category': 'track', 'indicator': 'turnover_rate', 'freq': 'monthly', 'mode': 'pct'}

    def test_unreachable_without_cache_returns_none(self, monkeypatch):
        def _boom(*a, **k):
            raise RuntimeError('network down')

        monkeypatch.setattr(fc.requests, 'get', _boom)
        assert fc.fetch_history(category='track', freq='monthly') is None

    def test_bad_shape_returns_none(self, monkeypatch):
        monkeypatch.setattr(fc.requests, 'get', lambda *a, **k: _FakeResp({'success': False}))
        assert fc.fetch_history() is None
