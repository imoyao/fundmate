# -*- coding: utf-8 -*-
"""指数详情页指标（#2278 · 阶段性收益 / 年化波动率 / 十大权重）。

重点覆盖六件事：
1. **窗口口径**：锚点 = 序列最新数据日（非日历 today()——2026-10-17 实测锚日历
   会在周末把基期前移一个交易日，931151 y1 偏中证官网 4.6pp）；基期 = 「<= 锚点
   回溯 N 自然月的最后一个交易日」（节假日天然跳过）；今年至今基期 = 上一年最后
   一个交易日；历史不足窗口 → 该窗口 null 不编数；
2. **数据链路由**：中证官网优先（9 系唯一源），腾讯兜底必须带交易所后缀
   （裸码会把 000300 误路由成 sz——实测坑）；两路全空全字段 null；
3. **年化波动率**：日频简单收益样本标准差 × √252，历史不足 1 年 → null；
4. **TTL 缓存**：同码第二次构建零外部请求（含「两路全空」的负结果也进缓存）；
5. **权重聚合**：中文列名解析（实测 2026-10-17）、top10 降序、前十大集中度、
   成分码前导零防御（'591' → '000591'）、接口失败/空 df 整块降级；
6. **权重源路由**（2026-11-03）：中证口径优先且**不额外打国证请求**；只有「口径
   不覆盖」才回退国证（深证/国证系），真网络故障不回退；两套表头先归一；
7. **聚合测试一律不联网**：direct_feeds 两路、akshare 权重、国证权重全部 monkeypatch，
   缓存按用例注入 tmp_path 隔离（file_dir）；date.today() 钉死为周六 2026-10-17，
   作为「窗口锚点不吃日历」回归用例的判别背景。
"""

from contextlib import closing
from datetime import date, timedelta

import pandas as pd
import pytest

from app.core.cache import CacheService
from app.core.db_factory import market_session_factory
from app.domains.indices.models import IndexCatalog
from app.services.index import index_metrics as im
from app.services.index.index_metrics import (
    _shift_months,
    build_index_returns,
    build_index_weights,
    compute_period_returns,
)

FIXED_TODAY = date(2026, 10, 17)

RETURNS_URL = '/api/products/index-returns/'
WEIGHTS_URL = '/api/products/index-weights/'


class _FixedDate(date):
    """today() 固定的 date 子类：fromisoformat 等继承真实实现。"""

    @classmethod
    def today(cls) -> date:
        return FIXED_TODAY


def _series(start: date, end: date, daily_growth: float = 1.001) -> list:
    """自然日连续序列（含周末——合成数据只为窗口算术确定性）：closes 等比增长。"""
    days = (end - start).days + 1
    return [((start + timedelta(days=i)).isoformat(), round(1000.0 * daily_growth**i, 6)) for i in range(days)]


def _close_at(rows: list, day: date) -> float:
    for d, close in rows:
        if d == day.isoformat():
            return close
    raise AssertionError(f'series 里没有 {day}')


@pytest.fixture(autouse=True)
def _isolated(monkeypatch, tmp_path):
    """三重隔离：缓存注入 tmp_path、today 固定、外部源默认全空（具体用例再覆写）。"""
    monkeypatch.setattr(im, '_METRICS_CACHE', CacheService(namespace='test_index_metrics', file_dir=tmp_path))
    monkeypatch.setattr(im, 'date', _FixedDate)
    monkeypatch.setattr(im.direct_feeds, 'fetch_daily_csindex', lambda code, **k: [])
    monkeypatch.setattr(im.direct_feeds, 'fetch_daily_tencent', lambda symbol, **k: [])
    # 权重第二路（国证）默认不外呼：需要时由具体用例覆写，否则单测会真打国证站
    monkeypatch.setattr(im, 'fetch_weights_cni', lambda code, **k: None)
    yield


def _seed_catalog_row(code='931151', name='光伏产业', exchange='CSI'):
    """名录种子：带 exchange（#1365 字段，路由腾讯兜底的后缀来源）。"""
    with closing(market_session_factory()()) as db:
        row = db.query(IndexCatalog).filter(IndexCatalog.index_code == code).first()
        if row is None:
            row = IndexCatalog(index_code=code, name=name, source='csindex')
            db.add(row)
        row.name = name
        row.exchange = exchange
        db.commit()


# ── 阶段性收益：窗口算术 ──────────────────────────────────────────────
def test_returns_all_windows_computed(monkeypatch):
    """4 年自然日序列：六窗口全部有值，m1/ytd 与手算一致，等比序列波动率为 0。"""
    _seed_catalog_row()
    rows = _series(date(2022, 8, 1), date(2026, 10, 16))
    calls = []

    def _fake_csindex(code, **k):
        calls.append(('csindex', code))
        return rows

    monkeypatch.setattr(im.direct_feeds, 'fetch_daily_csindex', _fake_csindex)

    with closing(market_session_factory()()) as db:
        data = build_index_returns(db, '931151')

    assert calls == [('csindex', '931151')]  # 中证官网优先且只打这一路
    assert data['as_of'] == '2026-10-16'
    assert data['source'] == 'csindex'

    latest = rows[-1][1]
    # m1 基期锚数据最新日 2026-10-16 回溯 1 自然月 = 09-16（非日历 today 10-17 → 09-17）
    base_m1 = _close_at(rows, _shift_months(date(2026, 10, 16), -1))
    assert data['returns']['m1'] == round((latest / base_m1 - 1) * 100, 2)
    base_ytd = _close_at(rows, date(2025, 12, 31))
    assert data['returns']['ytd'] == round((latest / base_ytd - 1) * 100, 2)
    # 严格递增序列：窗口越长收益越大；等比日收益 → 样本标准差 0 → 年化波动率 0.0
    assert data['returns']['y1'] is not None
    assert data['returns']['y2'] > data['returns']['y1']
    assert data['returns']['y3'] > data['returns']['y2']
    assert data['volatility_y1'] == 0.0


def test_returns_short_history_nulls(monkeypatch):
    """仅 1 个多月历史：m3/ytd/y1-y3 全 null（窗口不足）；m1 可算；
    波动率样本 ≥20 → 可算（几何序列为 0.0，非 None）。"""
    _seed_catalog_row()
    rows = _series(date(2026, 9, 1), date(2026, 10, 16))
    monkeypatch.setattr(im.direct_feeds, 'fetch_daily_csindex', lambda code, **k: rows)

    with closing(market_session_factory()()) as db:
        data = build_index_returns(db, '931151')

    latest, base_m1 = rows[-1][1], _close_at(rows, _shift_months(date(2026, 10, 16), -1))
    assert data['returns']['m1'] == round((latest / base_m1 - 1) * 100, 2)
    assert data['returns']['m3'] is None
    assert data['returns']['ytd'] is None  # 序列全部在本年内，无上年末基期
    assert data['returns']['y1'] is None
    assert data['returns']['y2'] is None
    assert data['returns']['y3'] is None
    # ~45 个日收益 ≥ 20 → 年化波动率可算（几何序列 = 0.0），不是 None
    assert data['volatility_y1'] == 0.0


def test_returns_tencent_fallback_with_exchange_suffix(monkeypatch):
    """中证官网空 → 腾讯兜底；名录带 exchange 时必须拼后缀（000300 是沪市，裸码会误路由）。"""
    _seed_catalog_row(code='000300', name='沪深300', exchange='SH')
    calls = []
    rows = _series(date(2025, 1, 1), date(2026, 10, 16))

    def _fake_tencent(symbol, **k):
        calls.append(symbol)
        return rows

    monkeypatch.setattr(im.direct_feeds, 'fetch_daily_tencent', _fake_tencent)

    with closing(market_session_factory()()) as db:
        data = build_index_returns(db, '000300')

    assert calls == ['000300.SH']
    assert data['source'] == 'tencent'
    assert data['returns']['y1'] is not None


def test_returns_both_sources_empty_degrades_and_negatively_cached(monkeypatch):
    """两路全空：200 语义的全 null 形态，且负结果进缓存（第二次零外部请求）。"""
    _seed_catalog_row()
    calls = []

    def _csindex(code, **k):
        calls.append('csindex')
        return []

    def _tencent(symbol, **k):
        calls.append(f'tencent:{symbol}')
        return []

    monkeypatch.setattr(im.direct_feeds, 'fetch_daily_csindex', _csindex)
    monkeypatch.setattr(im.direct_feeds, 'fetch_daily_tencent', _tencent)

    with closing(market_session_factory()()) as db:
        first = build_index_returns(db, '931151')
        second = build_index_returns(db, '931151')

    assert first == {
        'index_code': '931151',
        'as_of': None,
        'source': None,
        'returns': {'m1': None, 'm3': None, 'ytd': None, 'y1': None, 'y2': None, 'y3': None},
        'volatility_y1': None,
        'close': None,
        'day_change_pct': None,
    }
    assert first == second
    assert len(calls) == 2  # csindex + tencent 各一次，第二次构建零请求


def test_returns_cached_across_builds(monkeypatch):
    """缓存命中：同码两次构建只拉一次数据（带前缀形态同码 → 命中同一缓存键）。"""
    _seed_catalog_row()
    rows = _series(date(2025, 1, 1), date(2026, 10, 16))
    calls = []

    def _csindex(code, **k):
        calls.append(code)
        return rows

    monkeypatch.setattr(im.direct_feeds, 'fetch_daily_csindex', _csindex)

    with closing(market_session_factory()()) as db:
        build_index_returns(db, '931151')
        build_index_returns(db, 'SH931151')

    assert len(calls) == 1


def test_unknown_index_returns_none():
    with closing(market_session_factory()()) as db:
        assert build_index_returns(db, '999999') is None
        assert build_index_weights(db, '999999') is None


def test_blank_symbol_raises():
    with closing(market_session_factory()()) as db:
        with pytest.raises(ValueError):
            build_index_returns(db, '   ')


# ── 十大权重 ──────────────────────────────────────────────────────────
def _weights_df(n: int = 12, weight_col='权重', trade_date='2026-09-30') -> pd.DataFrame:
    rows = []
    for i in range(n):
        rows.append(
            {
                '日期': trade_date,
                '指数代码': '931151',
                '指数名称': '光伏产业',
                '成分券代码': str(600000 + i),
                '成分券名称': f'成分股{i}',
                '交易所': '上海证券交易所',
                weight_col: round(10.0 - i * 0.5, 3),  # 严格递减：首位 10.0
            }
        )
    return pd.DataFrame(rows)


def _patch_akshare(monkeypatch, df=None, exc=None):
    class _FakeAk:
        @staticmethod
        def index_stock_cons_weight_csindex(symbol: str):
            if exc is not None:
                raise exc
            return df

    monkeypatch.setattr('app.core.akshare_lazy.get_akshare', lambda: _FakeAk())


def test_weights_top10_shape_and_concentration(monkeypatch):
    """top10 降序切片 + 集中度/总数/合计正确；成分码前导零防御（'591' → '000591'）。"""
    _seed_catalog_row()
    df = _weights_df(n=12)
    df.loc[0, '成分券代码'] = '591'  # 模拟 pandas 吃掉前导零
    _patch_akshare(monkeypatch, df=df)

    with closing(market_session_factory()()) as db:
        data = build_index_weights(db, '931151')

    assert data['as_of'] == '2026-09-30'
    assert data['frequency'] == 'monthly'
    assert data['constituent_count'] == 12
    assert data['total_weight'] == round(sum(10.0 - i * 0.5 for i in range(12)), 2)
    assert len(data['top10']) == 10
    weights = [row['weight'] for row in data['top10']]
    assert weights == sorted(weights, reverse=True)
    assert data['top10'][0]['code'] == '000591'  # 前导零已补齐
    assert data['top10'][0]['weight'] == 10.0
    assert data['top10_weight'] == round(sum(10.0 - i * 0.5 for i in range(10)), 2)


def test_weights_degrade_on_error_and_empty(monkeypatch):
    """接口抛异常 / 空 df → 统一空形态，不抛出阻断详情页。"""
    _seed_catalog_row()

    _patch_akshare(monkeypatch, exc=RuntimeError('network down'))
    with closing(market_session_factory()()) as db:
        assert build_index_weights(db, '931151')['top10'] == []

    _patch_akshare(monkeypatch, df=pd.DataFrame())
    with closing(market_session_factory()()) as db:
        data = build_index_weights(db, '931151')
    assert data['top10'] == []
    assert data['top10_weight'] is None
    assert data['as_of'] is None


def _capture_log_levels(monkeypatch) -> list:
    """替换 im.logger，记录调用过的日志级别（验证降噪没有连真故障一起吞掉）。"""
    levels: list = []

    class _Recorder:
        def debug(self, msg):
            levels.append('debug')

        def warning(self, msg):
            levels.append('warning')

    monkeypatch.setattr(im, 'logger', _Recorder())
    return levels


def test_weights_scope_miss_logs_debug_not_warning(monkeypatch):
    """中证口径外（深证/国证系）是「不适用」而非故障：记 debug，不报 WARNING。

    399006 的真实表现：中证官网无该指数权重文件 → 返回 HTML 404 → akshare 内部
    pandas 抛「Excel file format cannot be determined」。
    """
    _seed_catalog_row()
    # 独立缓存：避免命中同码既有的权重缓存而根本不进 _compute
    monkeypatch.setattr(im, '_METRICS_CACHE', CacheService(namespace='index_detail_scope_miss'))
    levels = _capture_log_levels(monkeypatch)
    _patch_akshare(
        monkeypatch,
        exc=ValueError('Excel file format cannot be determined, you must specify an engine manually.'),
    )

    with closing(market_session_factory()()) as db:
        data = build_index_weights(db, '931151')

    assert data['top10'] == []
    assert data['constituent_count'] == 0
    assert levels == ['debug']


def test_weights_real_failure_still_warns(monkeypatch):
    """真故障（网络 / 解析）仍报 WARNING，不能被降噪一起吞掉。"""
    _seed_catalog_row()
    monkeypatch.setattr(im, '_METRICS_CACHE', CacheService(namespace='index_detail_real_fail'))
    levels = _capture_log_levels(monkeypatch)
    _patch_akshare(monkeypatch, exc=RuntimeError('network down'))

    with closing(market_session_factory()()) as db:
        assert build_index_weights(db, '931151')['top10'] == []

    assert levels == ['warning']


def test_weights_cached(monkeypatch):
    """月频数据 TTL 24h：同码两次构建只调一次 akshare。"""
    _seed_catalog_row()
    calls = []

    class _FakeAk:
        @staticmethod
        def index_stock_cons_weight_csindex(symbol: str):
            calls.append(symbol)
            return _weights_df(n=12)

    monkeypatch.setattr('app.core.akshare_lazy.get_akshare', lambda: _FakeAk())

    with closing(market_session_factory()()) as db:
        build_index_weights(db, '931151')
        build_index_weights(db, '931151')

    assert len(calls) == 1


# ── 权重源路由：中证优先 / 口径不覆盖回退国证（2026-11-03）─────────────
def _cni_weights_df(n: int = 12, trade_date: str = '2026-10-30') -> pd.DataFrame:
    """国证官网实测表头：``样本代码`` 是 int（前导零已被源侧吃掉）、权重列名带
    全角括号、**没有「交易所」列**——三点都是一旦按中证口径写死就会踩的坑。"""
    return pd.DataFrame(
        [
            {
                '日期': trade_date,
                '样本代码': 937 + i,
                '样本简称': f'样本{i}',
                '所属行业': '工业',
                '总市值(亿元)': 100.0 + i,
                '权重（%）': round(9.0 - i * 0.5, 3),
            }
            for i in range(n)
        ]
    )


def test_normalize_weight_columns_maps_cni_headers():
    """国证表头 → 标准形状；中证表头映射幂等（列名不得被改坏）。"""
    cni = im._normalize_weight_columns(_cni_weights_df(n=3))
    assert {'日期', '成分券代码', '成分券名称', '权重'} <= set(cni.columns)
    assert '样本代码' not in cni.columns

    csindex = im._normalize_weight_columns(_weights_df(n=3))
    assert list(csindex.columns) == list(_weights_df(n=3).columns)


def test_normalize_weight_columns_tolerates_non_frame():
    """非 DataFrame / None 原样返回，交下游「列缺失 → None」判据处理。"""
    assert im._normalize_weight_columns(None) is None
    assert im._normalize_weight_columns([1, 2, 3]) == [1, 2, 3]


def test_weights_fall_back_to_cni_on_scope_miss(monkeypatch):
    """中证口径不覆盖（ValueError: Excel file format）→ 回退国证并采用其结果。

    深证/国证系（399001 等）在中证官网没有权重文件，中证路必然抛这个错；
    回退后前导零已被源侧吃掉（937），最终仍须还原成 000937。
    """
    _seed_catalog_row(code='399001', name='深证成指', exchange='SZ')
    cni_calls = []
    _patch_akshare(
        monkeypatch,
        exc=ValueError('Excel file format cannot be determined, you must specify an engine manually.'),
    )
    monkeypatch.setattr(im, 'fetch_weights_cni', lambda code, **k: (cni_calls.append(code), _cni_weights_df(n=12))[1])

    with closing(market_session_factory()()) as db:
        data = build_index_weights(db, '399001')

    assert cni_calls == ['399001']
    assert data['source'] == 'cni'
    assert data['as_of'] == '2026-10-30'
    assert data['constituent_count'] == 12
    assert data['top10'][0]['code'] == '000937'
    assert data['top10'][0]['exchange'] is None  # 国证没有交易所列 → 诚实 null
    weights = [row['weight'] for row in data['top10']]
    assert weights == sorted(weights, reverse=True)


def test_weights_no_cni_request_when_csindex_covers(monkeypatch):
    """中证系指数一次拿到 ⇒ 不得再多打一次国证请求（成本约束，非可选优化）。"""
    _seed_catalog_row()
    cni_calls = []
    _patch_akshare(monkeypatch, df=_weights_df(n=12))
    monkeypatch.setattr(im, 'fetch_weights_cni', lambda code, **k: cni_calls.append(code))

    with closing(market_session_factory()()) as db:
        data = build_index_weights(db, '931151')

    assert cni_calls == []
    assert data['source'] == 'csindex'


def test_weights_no_fallback_on_real_network_error(monkeypatch):
    """中证通道真故障（网络）**不回退**国证：否则「中证挂了」被掩盖成「国证没有」，
    两路都空时没有任何排查线索。"""
    _seed_catalog_row(code='399001', name='深证成指', exchange='SZ')
    cni_calls = []
    monkeypatch.setattr(im, '_METRICS_CACHE', CacheService(namespace='index_detail_weight_net_fail'))
    _patch_akshare(monkeypatch, exc=RuntimeError('network down'))
    monkeypatch.setattr(im, 'fetch_weights_cni', lambda code, **k: cni_calls.append(code))

    with closing(market_session_factory()()) as db:
        data = build_index_weights(db, '399001')

    assert cni_calls == []
    assert data['top10'] == []
    assert data['source'] is None


def test_weights_empty_csindex_frame_falls_back_to_cni(monkeypatch):
    """中证返回空帧（非异常）也试国证：空帧同样是「这次没有数据」，不构成口径判据。"""
    _seed_catalog_row(code='399012', name='国证地产', exchange='SZ')
    _patch_akshare(monkeypatch, df=pd.DataFrame())
    monkeypatch.setattr(im, 'fetch_weights_cni', lambda code, **k: _cni_weights_df(n=3))

    with closing(market_session_factory()()) as db:
        data = build_index_weights(db, '399012')

    assert data['source'] == 'cni'
    assert data['constituent_count'] == 3


def test_weights_both_sources_empty_degrades_and_negatively_cached(monkeypatch):
    """两路都取不到 → 空形态，且负结果进 24h 缓存（第二次零外部请求）。"""
    _seed_catalog_row(code='399001', name='深证成指', exchange='SZ')
    cni_calls = []
    _patch_akshare(
        monkeypatch,
        exc=ValueError('Excel file format cannot be determined, you must specify an engine manually.'),
    )
    monkeypatch.setattr(im, 'fetch_weights_cni', lambda code, **k: (cni_calls.append(code), None)[1])

    with closing(market_session_factory()()) as db:
        first = build_index_weights(db, '399001')
        second = build_index_weights(db, '399001')

    assert first == {
        'index_code': '399001',
        'as_of': None,
        'frequency': 'monthly',
        'source': None,
        'constituent_count': 0,
        'total_weight': None,
        'top10_weight': None,
        'top10': [],
    }
    assert first == second
    assert cni_calls == ['399001']  # 第二次命中缓存，不再打国证


# ── 端点契约 ──────────────────────────────────────────────────────────
def test_endpoint_returns_ok(client, db, monkeypatch):
    _seed_catalog_row()
    rows = _series(date(2025, 1, 1), date(2026, 10, 16))
    monkeypatch.setattr(im.direct_feeds, 'fetch_daily_csindex', lambda code, **k: rows)

    resp = client.get(RETURNS_URL, query_string={'symbol': '931151'})

    assert resp.status_code == 200
    data = resp.get_json()['data']
    assert data['index_code'] == '931151'
    assert data['returns']['ytd'] is not None


def test_endpoint_weights_ok(client, db, monkeypatch):
    _seed_catalog_row()
    _patch_akshare(monkeypatch, df=_weights_df(n=12))

    resp = client.get(WEIGHTS_URL, query_string={'symbol': 'SH931151'})

    assert resp.status_code == 200
    data = resp.get_json()['data']
    assert data['constituent_count'] == 12
    assert len(data['top10']) == 10


def test_endpoint_404_unknown(client, db):
    resp = client.get(RETURNS_URL, query_string={'symbol': '999999'})

    assert resp.status_code == 404
    assert resp.get_json()['error_code'] == 1002


def test_endpoint_422_missing_symbol(client, db):
    for url in (RETURNS_URL, WEIGHTS_URL):
        resp = client.get(url)

        assert resp.status_code == 422
        assert resp.get_json()['error_code'] == 1001


# ── 纯函数单测（合并 B 的自然月口径确定性用例；键名适配 A 的 returns / volatility_y1）──
def test_shift_months_month_end_clamps():
    """月末钳位：03-31 回 1 月 → 02-28（2026 平年）/ 02-29（2024 闰年），不越界。"""
    assert _shift_months(date(2026, 3, 31), -1) == date(2026, 2, 28)
    assert _shift_months(date(2024, 3, 31), -1) == date(2024, 2, 29)
    assert _shift_months(date(2026, 1, 15), -12) == date(2025, 1, 15)
    assert _shift_months(date(2026, 3, 15), -3) == date(2025, 12, 15)
    assert _shift_months(date(2026, 3, 15), -36) == date(2023, 3, 15)


def test_shift_months_across_year_boundary():
    assert _shift_months(date(2026, 1, 10), -1) == date(2025, 12, 10)
    assert _shift_months(date(2026, 1, 31), -1) == date(2025, 12, 31)


# 锚点稀疏但覆盖 3 年的序列：各窗口基准收盘已知 → 期望收益率手算可验。
_FULL = [
    ('2023-06-14', 60.0),
    ('2024-06-14', 70.0),
    ('2025-06-13', 80.0),
    ('2025-12-31', 85.0),
    ('2026-03-14', 90.0),
    ('2026-05-14', 100.0),
    ('2026-06-15', 110.0),
]
_TODAY = date(2026, 6, 15)


def test_compute_windows_full_history():
    """7 点锚点序列：6 窗口全部可算，逐个核对手算值（%）；1y 窗口样本 < 20 → 波动率 None。"""
    result = compute_period_returns(_FULL, today=_TODAY)
    assert result is not None
    assert result['as_of'] == '2026-06-15'
    w = result['returns']
    # 后端 _ret 已 round(..., 2)，与前端 toFixed(2) 口径一致
    assert w['m1'] == pytest.approx(10.0, abs=1e-9)
    assert w['m3'] == pytest.approx(22.22, abs=1e-9)
    assert w['ytd'] == pytest.approx(29.41, abs=1e-9)
    assert w['y1'] == pytest.approx(37.5, abs=1e-9)
    assert w['y2'] == pytest.approx(57.14, abs=1e-9)
    assert w['y3'] == pytest.approx(83.33, abs=1e-9)
    # 7 点 → 1y 窗口内仅 3 个日收益 < 20 → 波动率诚实降级
    assert result['volatility_y1'] is None


def test_compute_close_and_day_change_pct():
    """首屏锚点：close = 最新收盘点位，day_change_pct = 昨收 → 最新（日口径）。"""
    result = compute_period_returns(_FULL, today=_TODAY)
    assert result is not None
    assert result['close'] == 110.0
    # 昨收 100 → 最新 110：+10.00%（与 m1 的窗口收益 10.0 撞值，但口径不同：
    # day_change_pct 锚的是前一根 K 线，不是 1 个月前）
    assert result['day_change_pct'] == pytest.approx(10.0, abs=1e-9)


def test_compute_day_change_pct_none_when_prev_close_not_positive():
    """前收 ≤ 0（脏数据）：日涨跌给 None，不拿它当分母、也不把「不知道」写成 0。"""
    rows = [('2026-06-12', 0.0), ('2026-06-15', 110.0)]
    result = compute_period_returns(rows, today=_TODAY, volatility=False)
    assert result is not None
    assert result['close'] == 110.0
    assert result['day_change_pct'] is None


def test_compute_insufficient_history_windows_none():
    """今年才成立的序列：1m/3m 有基准可算，1y/2y/3y 与 ytd 全 None（不编数）。"""
    series = [
        ('2026-01-20', 100.0),
        ('2026-05-20', 105.0),
        ('2026-06-15', 110.0),
    ]
    result = compute_period_returns(series, today=_TODAY)
    assert result is not None
    w = result['returns']
    assert w['ytd'] is None  # 无上年末交易日
    assert w['y1'] is None
    assert w['y2'] is None
    assert w['y3'] is None
    assert w['m1'] == pytest.approx((110 / 100 - 1) * 100, abs=1e-9)
    assert w['m3'] == pytest.approx((110 / 100 - 1) * 100, abs=1e-9)


def test_compute_too_short_series_none():
    """单点 / 空序列算不出任何收益 → None（整块降级）。"""
    assert compute_period_returns([('2026-06-15', 100.0)], today=_TODAY) is None
    assert compute_period_returns([], today=_TODAY) is None


def test_compute_bad_latest_close_none():
    """最新收盘 ≤ 0（脏数据）→ None，不用它当分母。"""
    assert compute_period_returns([('2026-06-14', 100.0), ('2026-06-15', 0.0)], today=_TODAY) is None


def test_compute_unsorted_input_handled_by_baseline():
    """防御性排序：乱序输入仍给出与升序一致的正确 1y（锚定 today）。"""
    result = compute_period_returns(sorted(_FULL, reverse=True), today=_TODAY)
    assert result is not None
    assert result['returns']['y1'] == pytest.approx(37.5, abs=1e-9)


def test_compute_anchor_follows_data_not_calendar():
    """窗口锚点 = 序列最新数据日，不吃日历 today()（#2278 复测回归）。

    数据止于周五 2026-10-16、date.today() 被夹具钉在周六 2026-10-17 时，
    m1 基期必须是 2026-09-16（数据日回溯 1 自然月），不是 2026-09-17。
    2026-10-17 实测：锚日历会让 931151 的 y1 偏离中证官网 4.6pp。
    """
    rows = _series(date(2025, 1, 1), date(2026, 10, 16))
    result = compute_period_returns(rows)  # 不注入 today → 走默认锚点
    latest = rows[-1][1]
    base_data = _close_at(rows, _shift_months(date(2026, 10, 16), -1))  # 09-16：正确锚点
    base_cal = _close_at(rows, _shift_months(date(2026, 10, 17), -1))  # 09-17：日历锚点（错误）
    assert base_data != base_cal  # 等比序列上两种锚点结果不同 → 判别有效
    assert result['returns']['m1'] == round((latest / base_data - 1) * 100, 2)
    assert result['returns']['m1'] != round((latest / base_cal - 1) * 100, 2)


def test_volatility_constant_series_zero():
    """常数序列：日收益全 0 → 年化波动率 0.0（真实语义，不是缺数）。"""
    series = [(f'2026-{m:02d}-{d:02d}', 100.0) for m, d in [(1, i) for i in range(1, 29)]]
    # 2026-01-01..2026-01-28 共 28 点 → 27 个日收益 ≥ 20（整体落在近 1 年内）
    result = compute_period_returns(series, today=date(2026, 1, 28))
    assert result is not None
    assert result['volatility_y1'] == pytest.approx(0.0, abs=1e-12)


def test_volatility_too_few_samples_none():
    """日收益样本 < 20 → None（样本太小的波动率没意义）。"""
    series = [(f'2026-01-{i:02d}', 100.0 + i) for i in range(1, 15)]  # 14 点 → 13 收益
    result = compute_period_returns(series, today=date(2026, 1, 14))
    assert result is not None
    assert result['volatility_y1'] is None


def test_volatility_positive_for_varying_series():
    """跨 >1 年的工作日序列（有波动）→ 年化波动率 > 0（数量级合理）。"""
    rows = []
    d = date(2024, 1, 1)
    close = 100.0
    while d <= date(2026, 6, 15):
        if d.weekday() < 5:  # 仅工作日模拟交易日
            close *= 1.01 if (d.day % 2 == 0) else 0.99
            rows.append((d.isoformat(), round(close, 4)))
        d += timedelta(days=1)
    result = compute_period_returns(rows, today=date(2026, 6, 15))
    assert result is not None
    vol = result['volatility_y1']
    assert vol is not None and vol > 0
