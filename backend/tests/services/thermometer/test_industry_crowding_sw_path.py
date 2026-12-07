# -*- coding: utf-8 -*-
"""#1431：行业拥挤度「申万官网单源」路径与降级闭环的离线用例（不打网络）。

覆盖两件事：
1. `_sw_share_records()` 的产出形状（申万代码 / 占比分位 / BIASn / crowding_pct 为空 / note）；
2. `fetch_industry_crowding()` 在 PB 源不可用时**先降级到申万路径**、两者都不可用才整组标灰。
"""

import pandas as pd
import pytest

from app.services.thermometer import industry_crowding as ic
from app.services.thermometer import sw_industry_source as sw


def _fake_metrics():
    return {
        '801010': {
            'amount_pct': 12.5,
            'amount_pct_rank': 88.0,
            'history_days': 2000,
            'bias6': 1.2,
            'bias20': -0.5,
            'bias60': -3.0,
        },
        '801030': {
            'amount_pct': 3.0,
            'amount_pct_rank': 15.0,
            'history_days': 2000,
            'bias6': 0.1,
            'bias20': 0.2,
            'bias60': 0.3,
        },
    }


class TestSwShareRecords:
    @pytest.fixture(autouse=True)
    def _enable_sw_fallback(self, monkeypatch):
        """本类验证申万官网单源真实逻辑。

        #1566 起该开关**默认开启**（#1512 把默认值改为关闭系误诊，已回滚）；此处仍显式设值，
        让本类不依赖默认值——默认行为由类外的 test_sw_fallback_enabled_by_default 独立守住。
        """
        monkeypatch.setenv('SW_FALLBACK_AKSHARE_ENABLED', '1')

    def test_shapes_and_fields(self, monkeypatch):
        monkeypatch.setattr(sw, 'list_sw_industries', lambda: {'801010': '农林牧渔', '801030': '化工'})
        monkeypatch.setattr(sw, 'fetch_sw_metrics', lambda *a, **k: _fake_metrics())

        recs = ic._sw_share_records()
        assert len(recs) == 2
        by_code = {r['item_code']: r for r in recs}
        r = by_code['801010']
        assert r['item_name'] == '农林牧渔'
        assert r['source'] == 'industry_crowding'
        assert r['item_type'] == 'industry'
        assert r['stale'] is False
        assert r['data']['amount_pct'] == 12.5
        assert r['data']['amount_pct_rank'] == 88.0
        assert r['data']['bias6'] == 1.2
        assert r['data']['bias20'] == -0.5
        assert r['data']['bias60'] == -3.0
        # 本路径无 PB 源：估值维为空、换手率维为空（东财不可用即空，决策 B 保留列）
        assert r['data']['crowding_pct'] is None
        assert r['data']['turnover'] is None
        assert r['data']['amount_src'] == 'sw_industry_official'
        assert '申万宏源官网' in r['data']['note']

    def test_empty_when_no_industries(self, monkeypatch):
        monkeypatch.setattr(sw, 'list_sw_industries', lambda: {})
        assert ic._sw_share_records() == []

    def test_empty_when_no_metrics(self, monkeypatch):
        monkeypatch.setattr(sw, 'list_sw_industries', lambda: {'801010': '农林牧渔'})
        monkeypatch.setattr(sw, 'fetch_sw_metrics', lambda *a, **k: {})
        assert ic._sw_share_records() == []

    def test_skips_rows_without_rank(self, monkeypatch):
        monkeypatch.setattr(sw, 'list_sw_industries', lambda: {'801010': '农林牧渔', '801030': '化工'})
        monkeypatch.setattr(
            sw,
            'fetch_sw_metrics',
            lambda *a, **k: {'801010': {'amount_pct': 1.0, 'amount_pct_rank': 10.0}, '801030': {'amount_pct': 2.0}},
        )
        recs = ic._sw_share_records()
        assert [r['item_code'] for r in recs] == ['801010']

    def test_never_raises(self, monkeypatch):
        monkeypatch.setattr(sw, 'list_sw_industries', lambda: (_ for _ in ()).throw(RuntimeError('boom')))
        assert ic._sw_share_records() == []


class TestFetchIndustryCrowdingFallback:
    @pytest.fixture(autouse=True)
    def _disable_external_source(self, monkeypatch):
        """本类验证的是「无外部源」时的原三路径降级链。

        #1431 起 `fetch_industry_crowding` 默认优先走 fundfof 外部临时源（有网即命中），
        会先于本类断言的路径返回，故这里显式关停（环境变量即真实开关，顺带验证其可关性）。
        """
        monkeypatch.setenv('FUNDFOF_CROWDING_ENABLED', '0')

    def test_falls_back_to_sw_path_when_pb_unavailable(self, monkeypatch):
        monkeypatch.setattr(ic, 'market_pb_series', lambda: (None, {'src': 'unavailable'}))
        monkeypatch.setattr(ic, '_sw_share_records', lambda: [{'item_code': '801010', 'source': 'industry_crowding'}])
        out = ic.fetch_industry_crowding()
        assert len(out) == 1
        assert out[0]['item_code'] == '801010'

    def test_placeholder_when_both_sources_unavailable(self, monkeypatch):
        monkeypatch.setattr(ic, 'market_pb_series', lambda: (None, {'src': 'unavailable'}))
        monkeypatch.setattr(ic, '_sw_share_records', lambda: [])
        out = ic.fetch_industry_crowding()
        assert len(out) == 1
        assert out[0]['item_code'] == '__NA__'
        assert out[0]['stale'] is True
        assert '申万官网源均不可用' in out[0]['data']['note']

    def test_prefers_sw_path_over_legulegu(self, monkeypatch):
        """决策 D：默认路径为申万 31 行业；legulegu（仅 8 个中证行业）降为最后兜底。"""
        mkt = pd.Series([1.0, 1.1], index=pd.to_datetime(['2026-09-11', '2026-09-14']))
        monkeypatch.setattr(ic, 'market_pb_series', lambda: (mkt, {'src': 'legulegu', 'hist_ok': True}))
        monkeypatch.setattr(ic, '_sw_share_records', lambda: [{'item_code': '801010'}])
        monkeypatch.delenv('TUSHARE_TOKEN', raising=False)
        monkeypatch.setattr(ic, 'BAO_OK', False)
        assert ic.fetch_industry_crowding() == [{'item_code': '801010'}]

    def test_falls_back_to_legulegu_when_sw_path_empty(self, monkeypatch):
        """申万路径无产出时，仍回退到既有 legulegu 路径（不因新增路径而丢原有能力）。"""
        mkt = pd.Series([1.0, 1.1], index=pd.to_datetime(['2026-09-11', '2026-09-14']))
        monkeypatch.setattr(ic, 'market_pb_series', lambda: (mkt, {'src': 'legulegu', 'hist_ok': True}))
        monkeypatch.setattr(ic, '_sw_share_records', lambda: [])
        monkeypatch.delenv('TUSHARE_TOKEN', raising=False)
        monkeypatch.setattr(ic, 'BAO_OK', False)
        called = {'n': 0}

        def _fake_pb(_code):
            called['n'] += 1
            return None  # 该用例只验证「确实进入了 legulegu 分支」

        monkeypatch.setattr(ic, 'industry_pb_legulegu', _fake_pb)
        monkeypatch.setattr(ic, '_csindex_hist', lambda *a, **k: None)
        monkeypatch.setattr(ic.time, 'sleep', lambda *_: None)  # legulegu 分支每行业 sleep 1.5s
        out = ic.fetch_industry_crowding()
        assert called['n'] > 0
        assert out and out[0]['stale'] is True  # 无有效记录 → 占位


class TestSwIndustryListAligned:
    def test_sw_industry_dict_matches_current_31(self):
        """决策 D：清单对齐申万现行 31 个——剔除过时 801020，补入 2021 版新增 4 个。"""
        codes = {c.split('.')[0] for c in ic.SW_INDUSTRY.values()}
        assert len(codes) == sw.EXPECTED_INDUSTRY_COUNT
        assert '801020' not in codes
        assert {'801950', '801960', '801970', '801980'} <= codes


def test_sw_fallback_enabled_by_default(monkeypatch):
    """`SW_FALLBACK_AKSHARE_ENABLED` 默认必须是**开启**（#1566 回滚 #1512 的误诊默认值）。

    该路径调的是 `akshare.index_hist_sw`，其实现（`index_research_sw.py`）只有 `requests.get`，
    **不 import py_mini_racer**，与 V8 原生崩溃无因果关系；关掉它只会让前端少掉 31 个申万行业的
    成交额占比分位与 BIASn。V8 并发风险由 `app/core/v8_guard.py` 在进程级覆盖。
    """
    monkeypatch.delenv('SW_FALLBACK_AKSHARE_ENABLED', raising=False)
    monkeypatch.setattr(sw, 'list_sw_industries', lambda: {'801010': '农林牧渔'})
    monkeypatch.setattr(sw, 'fetch_sw_metrics', lambda *a, **k: _fake_metrics())

    assert ic._sw_share_records(), '默认值被改回关闭了——申万单源路径会静默失效'


def test_sw_fallback_disabled_by_explicit_off(monkeypatch):
    """显式 `0/false/no/off` 仍能关停（白名单语义保留，便于临时排查）。"""
    monkeypatch.setattr(sw, 'list_sw_industries', lambda: {'801010': '农林牧渔'})
    monkeypatch.setattr(sw, 'fetch_sw_metrics', lambda *a, **k: _fake_metrics())

    for off in ('0', 'false', 'NO', 'off'):
        monkeypatch.setenv('SW_FALLBACK_AKSHARE_ENABLED', off)
        assert ic._sw_share_records() == [], f'{off!r} 应关停申万单源路径'


# ── #1502 验收第 1 条：关停外部源后，行业维度仍出「成交额占比分位 + BIASn」 ──────


def test_1502_acceptance_1_degraded_path_still_yields_amount_pct_and_bias(monkeypatch):
    """#1502 验收第 1 条（原文）：

    > `FUNDFOF_CROWDING_ENABLED=0` 时，行业维度仍能出「成交额占比分位 + BIASn」，
    > 且前端提示条正确显示「已降级」。

    本用例钉住前半句的**数据面**：关停未授权外部源后，`fetch_industry_crowding()`
    仍走申万单源路径产出行业记录，且每条带 `amount_pct_rank`（成交额占比分位）
    与 `bias6/20/60`（BIASn）。`source_kind` 不再标 `external_temp`。

    为什么必须钉：#1502 止血把外部源默认关停了，若某次重构让「关停 ⇒ 整组标灰」，
    用户会看到 31 个行业全灰——这正是「关停反而比开着更糟」的形态。
    """
    # 关停外部源（且**不设**任何显式开启值——靠默认值关停，这正是 #1502 的新行为）
    monkeypatch.delenv('FUNDFOF_CROWDING_ENABLED', raising=False)
    # PB 源不可用 ⇒ 必然落到申万单源路径
    monkeypatch.setattr(ic, 'market_pb_series', lambda: (None, {'src': 'unavailable'}))
    monkeypatch.setattr(sw, 'list_sw_industries', lambda: {'801010': '农林牧渔', '801030': '化工'})
    monkeypatch.setattr(sw, 'fetch_sw_metrics', lambda *a, **k: _fake_metrics())
    monkeypatch.setenv('SW_FALLBACK_AKSHARE_ENABLED', '1')

    out = ic.fetch_industry_crowding()

    assert out, '关停外部源后行业拥挤度不应为空'
    assert out[0]['item_code'] == '801010'
    assert out[0].get('stale') is not True, '申万单源路径可用时不应整组标灰'
    data = out[0]['data']
    # 成交额占比分位
    assert data.get('amount_pct_rank') is not None, '关停后应仍有成交额占比分位'
    # BIASn（乖离率）三档
    assert data.get('bias6') is not None
    assert data.get('bias20') is not None
    assert data.get('bias60') is not None
    # 前端靠这个字段判「外部临时源」提示条；关停后不应再标
    assert data.get('source_kind') != 'external_temp', '关停后不应再标外部临时源'


def test_1502_acceptance_1_external_source_not_called_when_default_off(monkeypatch):
    """关停时**不得**真的去请求未授权接口——这是 #1502 止血的合规要害。

    用一个「一旦被调用就失败」的假 transport：若代码在开关关停时仍发请求，
    本用例会红（而不是静默地打一次未授权源）。
    """
    monkeypatch.delenv('FUNDFOF_CROWDING_ENABLED', raising=False)
    called = {'n': 0}

    def _boom(*args, **kwargs):
        called['n'] += 1
        raise AssertionError('开关默认关闭时不得请求 fundfof 未授权接口')

    monkeypatch.setattr(ic.requests, 'get', _boom)
    monkeypatch.setattr(ic, 'market_pb_series', lambda: (None, {'src': 'unavailable'}))
    monkeypatch.setattr(ic, '_sw_share_records', lambda: [{'item_code': '801010'}])
    monkeypatch.setenv('SW_FALLBACK_AKSHARE_ENABLED', '1')

    ic.fetch_industry_crowding()

    assert called['n'] == 0, '开关关闭时仍发出了外部请求'
