# -*- coding: utf-8 -*-
"""探市·大类资产观察 service 单测（#1436 / #1444 收口实现）。

不依赖真实网络 / akshare：用假 akshare 模块替换 app.core.akshare_lazy.get_akshare，
并用假腾讯直连替换 market_service.fetch_kline_tencent（A 股宽基已换源，#1829），验证：
1. 可取数资产能算出 change_pct 与相对位置分位；
2. 任一取数失败 → 该资产降级为软占位（available=false + reason），整体不崩；
3. 境外指数 / 中证2000 / 美元指数 / 离岸人民币走东财日线（#3817，替代原先的软占位与中行牌价）；
4. 整体返回 20 资产、仅比特币 1 个软占位、债券收益率轨 best-effort 解析；
5. A 股宽基 3 指数走腾讯直连、腾讯失败回退新浪、双失败软占位（#1829）。
"""

import pandas as pd
import pytest

from app.services.market import market_service
from app.services.market.market_service import MarketOverviewService


def _make_series_df(n: int = 520, base: float = 3000.0, kind: str = 'stock'):
    """构造 (date, close) 的假 DataFrame。"""
    import numpy as np

    dates = pd.date_range('2024-01-01', periods=n, freq='D').strftime('%Y-%m-%d')
    # 用正弦 + 趋势，保证分位可计算且非平凡
    xs = np.linspace(0, 6 * np.pi, n)
    closes = base + 50 * np.sin(xs) + np.linspace(0, 150, n)
    if kind == 'currency':
        # 汇率口径：中行折算价列
        return pd.DataFrame({'日期': dates, '中行折算价': closes / 400.0})
    return pd.DataFrame({'date': dates, 'close': closes})


class FakeAk:
    """假 akshare：所有已用 source 返回合理假 DataFrame。"""

    def stock_zh_index_daily(self, *args):
        return _make_series_df()

    def stock_hk_index_daily_sina(self, *args):
        return _make_series_df(base=18000.0)

    def index_us_stock_sina(self, *args):
        return _make_series_df(base=4500.0)

    def fund_etf_hist_sina(self, *args):
        return _make_series_df(base=110.0)

    def futures_main_sina(self, *args):
        return _make_series_df(base=400.0)

    def stock_us_daily(self, *args):
        return _make_series_df(base=95.0)

    def currency_boc_sina(self, *args, **kwargs):
        return _make_series_df(kind='currency')

    def bond_zh_us_rate(self, *args, **kwargs):
        # 真实 akshare 签名支持 start_date；服务层传它以避免「不传则翻 19 页拉全历史」（#1461）。
        # 故假实现必须接受关键字参数，否则会 FakeAk.bond_zh_us_rate() 报 unexpected kwarg。
        dates = pd.date_range('2024-01-01', periods=520, freq='D').strftime('%Y-%m-%d')
        return pd.DataFrame(
            {
                '日期': dates,
                '中国国债收益率10年': [1.85 + 0.001 * i for i in range(520)],
                '美国国债收益率10年': [4.12 - 0.0008 * i for i in range(520)],
            }
        )


def _make_tencent_rows(n: int = 520, base: float = 3000.0):
    """构造腾讯 fetch_kline_tencent 形态的 [(trade_date, close), ...] 升序序列。"""
    import numpy as np

    dates = pd.date_range('2024-01-01', periods=n, freq='D').strftime('%Y-%m-%d')
    xs = np.linspace(0, 6 * np.pi, n)
    closes = base + 50 * np.sin(xs) + np.linspace(0, 150, n)
    return [(d, float(c)) for d, c in zip(dates, closes)]


def _fake_tencent(symbol, start, end, **kwargs):
    return _make_tencent_rows()


# 东财日线各 secid 的基准点位（只用于让分位/涨跌非平凡，数值本身不重要）
_EM_BASE = {
    '100.N225': 60000.0,
    '100.FTSE': 10500.0,
    '100.GDAXI': 25000.0,
    '100.FCHI': 8100.0,
}


def _fake_eastmoney(secid, days=800, **kwargs):
    """假东财日线：(dates, closes) 双列，形态与 `fetch_series_eastmoney` 一致。"""
    rows = _make_tencent_rows(base=_EM_BASE.get(secid, 3000.0))
    return [d for d, _ in rows], [c for _, c in rows]


def _fake_csindex(index_code, *args, **kwargs):
    """假中证官网日线：[(trade_date, close), ...] 升序（与 direct_feeds 契约一致）。"""
    return _make_tencent_rows(base=2600.0)


@pytest.fixture(autouse=True)
def _patch_tencent(monkeypatch):
    """腾讯直连假实现（#1829）：A 股宽基已换源，必须挡掉一切真网络调用。"""
    monkeypatch.setattr(market_service, 'fetch_kline_tencent', _fake_tencent)


@pytest.fixture(autouse=True)
def _patch_eastmoney(monkeypatch):
    """东财日线假实现（#3817）：境外指数 / 汇率已换源，同样挡掉真网络。"""
    monkeypatch.setattr(market_service, 'fetch_series_eastmoney', _fake_eastmoney)


@pytest.fixture(autouse=True)
def _patch_csindex(monkeypatch):
    """中证官网日线假实现（#3817 中证2000 换源）：不联网。"""
    monkeypatch.setattr(market_service, 'fetch_daily_csindex', _fake_csindex)


@pytest.fixture
def patch_akshare(monkeypatch):
    monkeypatch.setattr(market_service, 'get_akshare', lambda: FakeAk())


def _find(overview, name):
    for g in overview['groups']:
        for a in g['assets']:
            if a['name'] == name:
                return a
    return None


def test_overview_structure_and_available(patch_akshare):
    ov = MarketOverviewService.get_overview(force_refresh=True)
    # 20 资产
    total = sum(len(g['assets']) for g in ov['groups'])
    assert total == 20, f'应有 20 资产，实际 {total}'
    # 只剩比特币 1 个软占位（#3817 补源后中证2000 / 日经 / 富时 / DAX / CAC 均已可取）
    assert ov['unavailable_count'] == 1, ov['unavailable_count']
    # 分组顺序与数量
    cats = [g['category'] for g in ov['groups']]
    assert cats == ['A股', '港股', '海外', '债券', '商品', '汇率']

    # 可取数资产：上证指数
    sh = _find(ov, '上证指数')
    assert sh['available'] is True
    assert sh['change_pct'] is not None
    assert sh['position'] is not None
    assert 0 <= sh['position']['percentile'] <= 100
    assert sh['position']['basis'] == '价格分位'


def test_missing_assets_now_use_eastmoney(patch_akshare, monkeypatch):
    """#3817：原先 6 个软占位里，4 个境外指数改走东财日线，中证2000 走中证官网。

    断言「按 secid / index_code 取数」而不是「卡片有没有值」——后者靠假实现，
    前者才能钉住真实配置。
    """
    calls: list = []
    cs_calls: list = []

    def spy(secid, *args, **kwargs):
        calls.append(secid)
        return _fake_eastmoney(secid)

    def cs_spy(index_code, *args, **kwargs):
        cs_calls.append(index_code)
        return _fake_csindex(index_code)

    monkeypatch.setattr(market_service, 'fetch_series_eastmoney', spy)
    monkeypatch.setattr(market_service, 'fetch_daily_csindex', cs_spy)

    ov = MarketOverviewService.get_overview(force_refresh=True)

    assert sorted(calls) == sorted(_EM_BASE), f'东财取数的 secid 集合不符：{sorted(calls)}'
    assert cs_calls == ['932000'], f'中证2000 应走中证官网，实际 {cs_calls}'
    for name in ('中证2000', '日经225', '富时100', '德国DAX', '法国CAC40'):
        item = _find(ov, name)
        assert item['available'] is True, f'{name} 仍不可取数'
        assert item['change_pct'] is not None and item['position'] is not None
    # 汇率两张卡仍走中行牌价（东财 push2his 会按 IP 限流，不拿能用的卡去换更准的口径）
    assert '在岸' in (_find(ov, '离岸人民币')['caliber'] or '')
    assert _find(ov, '美元指数')['caliber'] == '中行牌价，不是标准美元指数'


def test_bitcoin_placeholder(patch_akshare):
    ov = MarketOverviewService.get_overview(force_refresh=True)
    btc = _find(ov, '比特币')
    assert btc['available'] is False
    assert btc['reason']


def test_eastmoney_failure_degrades_gracefully(patch_akshare, monkeypatch):
    """东财整条通道不可用时，4 个境外指数降级为软占位，整体仍返回 20 项（不 500）。

    中证2000 走中证官网、汇率走 akshare——不把全部补源押在同一台服务器上，
    正是这次把「东财会按 IP 限流」实测记下来的原因。
    """

    def boom(*args, **kwargs):
        raise ConnectionError('东财通道不可达（模拟）')

    monkeypatch.setattr(market_service, 'fetch_series_eastmoney', boom)

    ov = MarketOverviewService.get_overview(force_refresh=True)

    for name in ('日经225', '富时100', '德国DAX', '法国CAC40'):
        item = _find(ov, name)
        assert item['available'] is False and item['reason'], f'{name} 应软占位'
    assert _find(ov, '中证2000')['available'] is True, '中证2000 走中证官网，不该被东财故障带走'
    assert _find(ov, '离岸人民币')['available'] is True, '汇率走 akshare，不该被东财故障带走'
    total = sum(len(g['assets']) for g in ov['groups'])
    assert total == 20
    assert ov['unavailable_count'] == 5  # 4 个东财资产 + 比特币


def test_currency_boc_sina_uses_recent_dates(monkeypatch):
    """#1451/#1481：akshare 的 `currency_boc_sina` 默认日期被硬编码成 20230304~20231110，

    会让探市页「美元指数 / 离岸人民币」两张卡永远显示 2023 年数据（复盘实测尾部停在
    2023-11-10）。`_fetch_close_series` 必须给该源强制传入近期窗口，否则即使换源也修不好。
    """
    fake = FakeAk()
    captured: dict = {}

    def spy(*args, **kwargs):
        captured.update(kwargs)
        return fake.currency_boc_sina(*args, **kwargs)

    monkeypatch.setattr(fake, 'currency_boc_sina', spy)
    monkeypatch.setattr(market_service, 'get_akshare', lambda: fake)

    MarketOverviewService.get_overview(force_refresh=True)

    assert captured.get('start_date'), (
        '未给 currency_boc_sina 传 start_date：会退化为 2023 年硬编码窗口，探市页汇率卡仍显示陈旧数据'
    )
    assert not str(captured['start_date']).startswith('2023'), (
        f'start_date 仍是 2023 硬编码窗口（{captured.get("start_date")}），汇率卡会显示 2023 年数据'
    )


def test_bond_yield_parsed(patch_akshare):
    ov = MarketOverviewService.get_overview(force_refresh=True)
    by = ov['bond_yield']
    assert by is not None
    assert by['cn_10y'] is not None
    assert by['us_10y'] is not None
    # 中债 10Y 末值 = 1.85 + 0.001*519 = 2.369
    assert abs(by['cn_10y'] - 2.369) < 0.01


def test_bond_yield_passes_start_date(monkeypatch):
    """#1461：`bond_zh_us_rate` 必须带 `start_date`。

    不传时 akshare 会翻 19 页拉全历史（≈9500 行 / ~29s），是 `/api/market/overview`
    首屏超时的主因。此断言锁住该修复，避免回退成全量翻页。
    """
    fake = FakeAk()
    captured: dict = {}

    def spy(*args, **kwargs):
        captured.update(kwargs)
        return fake.bond_zh_us_rate(*args, **kwargs)

    monkeypatch.setattr(fake, 'bond_zh_us_rate', spy)
    monkeypatch.setattr(market_service, 'get_akshare', lambda: fake)

    MarketOverviewService.get_overview(force_refresh=True)

    assert captured.get('start_date'), '未给 bond_zh_us_rate 传 start_date：会退化为全量翻页（~29s），首屏仍会超时'


def test_a_share_index_uses_tencent_direct(monkeypatch):
    """#1829：A 股宽基 3 指数走腾讯直连，成功时不触发新浪回退。"""
    fake = FakeAk()
    sina_calls = []
    orig = fake.stock_zh_index_daily

    def sina_spy(*args, **kwargs):
        sina_calls.append(args)
        return orig(*args, **kwargs)

    fake.stock_zh_index_daily = sina_spy
    monkeypatch.setattr(market_service, 'get_akshare', lambda: fake)

    tencent_calls = []

    def tencent_spy(symbol, start, end, **kwargs):
        tencent_calls.append(symbol)
        return _make_tencent_rows()

    monkeypatch.setattr(market_service, 'fetch_kline_tencent', tencent_spy)

    ov = MarketOverviewService.get_overview(force_refresh=True)

    assert sorted(tencent_calls) == ['sh000001', 'sh000300', 'sh000905'], (
        f'腾讯直连应恰好覆盖 3 只宽基，实际 {sorted(tencent_calls)}'
    )
    assert sina_calls == [], '腾讯直连成功却触发了新浪回退（换源未生效）'
    sh = _find(ov, '上证指数')
    assert sh['available'] is True
    assert sh['change_pct'] is not None
    assert sh['position'] is not None
    assert 0 <= sh['position']['percentile'] <= 100


def test_tencent_failure_falls_back_to_sina(patch_akshare, monkeypatch):
    """#1829：腾讯直连失败（空结果）→ 回退新浪，卡片仍可用、不软占位。"""
    monkeypatch.setattr(market_service, 'fetch_kline_tencent', lambda *a, **k: [])

    ov = MarketOverviewService.get_overview(force_refresh=True)

    sh = _find(ov, '上证指数')
    assert sh['available'] is True, '腾讯失败后新浪回退也失效了（应仍可用）'
    assert sh['change_pct'] is not None
    assert sh['position'] is not None
    assert 0 <= sh['position']['percentile'] <= 100


def test_tencent_and_sina_double_failure_degrades(monkeypatch):
    """#1829：腾讯 + 新浪双失败 → 软占位（不 500，整体仍 20 资产）。"""

    class FakeAkRaiseIndex(FakeAk):
        def stock_zh_index_daily(self, *args):
            raise ConnectionError('新浪通道不可达（模拟）')

    monkeypatch.setattr(market_service, 'get_akshare', lambda: FakeAkRaiseIndex())
    monkeypatch.setattr(market_service, 'fetch_kline_tencent', lambda *a, **k: [])

    ov = MarketOverviewService.get_overview(force_refresh=True)

    for name in ('上证指数', '沪深300', '中证500'):
        item = _find(ov, name)
        assert item['available'] is False and item['reason'], f'{name} 双失败后应软占位'
    total = sum(len(g['assets']) for g in ov['groups'])
    assert total == 20  # 不丢资产，仅降级
