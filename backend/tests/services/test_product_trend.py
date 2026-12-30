# -*- coding: utf-8 -*-
"""产品历史走势取数（#1967 · 详情页走势区块）。

重点覆盖五件事：
1. 场内取**前复权**（``adj_close``）而非未复权 ``close``——除权日用 close 会画出一条假跳空；
2. 场外按**裸 6 位码**查 ``daily_worth``（入库侧没有 ``OF.`` 前缀），且优先**累计净值**
   ``acc_nav``、缺失回退 ``unit_nav``（#2171）——单位净值分红除息跳空同样是假跳空；
3. 无序列能力的品类（经理 / 投顾组合）返回 ``None``，由端点降级成空序列而不是 404；
4. 指数（#2028）走 ``index_daily``：有日线出曲线，无日线返回 ``None`` 诚实降级。
5. 端点对无序列品类返回 200 + 空序列（前端空态），默认区间 3M，非法 range 400。
"""

from datetime import date, timedelta

import pytest

from app.domains.funds.models import DailyWorth, Fund
from app.domains.indices.models import IndexDaily
from app.domains.price_history.models import PriceHistory
from app.domains.securities.models import Security
from app.services.product.product_trend import fetch_product_trend

TREND_URL = '/api/products/trend/'


def _seed_price_series(db, symbol='SZ000001', points=5, adj_close=None, base_price=10.0):
    """造一段场内日线；``adj_close`` 为 None 时只写未复权 close。"""
    security = db.query(Security).filter(Security.symbol == symbol).first()
    if security is None:
        security = Security(symbol=symbol, name='测试证券', market='CN_A', type='stock')
        db.add(security)
        db.flush()
    start = date.today() - timedelta(days=points + 2)
    for i in range(points):
        db.add(
            PriceHistory(
                security_id=security.id,
                symbol=symbol,
                trade_date=start + timedelta(days=i),
                open=base_price + i - 0.5,
                high=base_price + i + 1,
                low=base_price + i - 1,
                close=base_price + i,
                adj_close=adj_close,
                volume=1000 + i,
                # 真实落库的场内来源码（akshare_adapter：股票走新浪、ETF 走东财）
                source='akshare_sina',
            )
        )
    db.commit()


def _seed_nav_series(db, fund_code='004369', points=5, acc_nav=None):
    """造一段场外净值；``acc_nav`` 为 None 时只写单位净值（模拟 acc_nav 缺失的存量行）。"""
    fund = db.query(Fund).filter(Fund.fund_code == fund_code).first()
    if fund is None:
        fund = Fund(fund_code=fund_code, name='测试基金')
        db.add(fund)
        db.flush()
    start = date.today() - timedelta(days=points + 2)
    for i in range(points):
        db.add(
            DailyWorth(
                fund_code=fund_code,
                date=start + timedelta(days=i),
                unit_nav=2.0 + i * 0.01,
                acc_nav=None if acc_nav is None else acc_nav + i * 0.01,
            )
        )
    db.commit()


def test_close_series_prefers_adjusted_close(db):
    """有 adj_close 时必须用它——close 是未复权价，除权日会跳空。"""
    _seed_price_series(db, adj_close=9.5)

    result = fetch_product_trend(db, 'SZ000001', asset_type='stock', range_key='3M')

    assert result is not None
    assert result['kind'] == 'close'
    assert result['values'], '应有序列'
    # 每点都该是 adj_close=9.5，而不是 close=10.0, 11.0 ...
    assert set(result['values']) == {9.5}


def test_close_series_falls_back_to_close(db):
    """adj_close 缺失时回退 close（存量行可能没回填复权价）。"""
    _seed_price_series(db, adj_close=None)

    result = fetch_product_trend(db, 'SZ000001', asset_type='stock', range_key='1M')

    assert result is not None
    assert result['values'] == [10.0, 11.0, 12.0, 13.0, 14.0]


def test_fund_uses_nav_by_bare_code(db):
    """场外基金按裸 6 位码查 daily_worth，kind=nav。"""
    _seed_nav_series(db, fund_code='004369')

    result = fetch_product_trend(db, '004369', asset_type='fund', range_key='3M')

    assert result is not None
    assert result['kind'] == 'nav'
    assert len(result['values']) == 5
    assert len(result['dates']) == len(result['values']), '日期轴与数值必须等长'


def test_index_has_no_series(db):
    """指数库里无该码日线 → None（诚实降级，不是空数组，由端点决定怎么降级）。"""
    assert fetch_product_trend(db, 'SH999999', asset_type='index', range_key='3M') is None


def test_index_series_from_index_daily(db):
    """指数有日线（index_daily，交易所后缀原生形态）→ 出单线曲线（#2028）。"""
    start = date.today() - timedelta(days=8)
    for i in range(5):
        db.add(
            IndexDaily(
                index_code='000300.SH',
                trade_date=start + timedelta(days=i),
                close=4000.0 + i * 10,
                source='tencent',
            )
        )
    db.commit()

    # 入口是裸码 / 带前缀形态，都要能命中 000300.SH
    result = fetch_product_trend(db, 'SH000300', asset_type='index', range_key='1M')

    assert result is not None
    assert result['kind'] == 'close'
    assert result['values'] == [4000.0, 4010.0, 4020.0, 4030.0, 4040.0]
    # 指数日线无 OHLCV——前端画单线而非 K 线
    assert result['ohlc'] == []
    # 来源要出站点名（内部码 tencent → 腾讯）
    assert result['source'] == '腾讯'


def test_invalid_range_raises(db):
    # 2026-10-17：3Y/5Y 已转为合法档（长区间补充），非法反例改用 7Y。
    with pytest.raises(ValueError):
        fetch_product_trend(db, 'SZ000001', asset_type='stock', range_key='7Y')


def test_long_ranges_3y_5y_accepted(db):
    """3Y / 5Y 档合法且 requested_days 正确（2026-10-17 长区间补充档）。"""
    _seed_price_series(db, points=5)

    r3 = fetch_product_trend(db, 'SZ000001', asset_type='stock', range_key='3Y')
    r5 = fetch_product_trend(db, 'SZ000001', asset_type='stock', range_key='5Y')

    assert r3['requested_days'] == 1095
    assert r5['requested_days'] == 1825


def test_available_days_reflects_real_span(db):
    """available_days 反映实际跨度，供前端「无长历史自动收敛可用档」。"""
    _seed_price_series(db, points=5)

    result = fetch_product_trend(db, 'SZ000001', asset_type='stock', range_key='3M')

    assert result is not None
    assert result['requested_days'] == 90
    assert 0 < result['available_days'] < 90, '点数少时可用跨度应远小于请求的 90 天'


def test_endpoint_returns_empty_series_for_index(client, db):
    """端点对无序列品类返回 200 + 空序列（前端渲染空态），而不是 404。"""
    resp = client.get(TREND_URL, query_string={'symbol': 'SH000300', 'asset_type': 'index'})

    assert resp.status_code == 200
    data = resp.get_json()['data']
    assert data['dates'] == []
    assert data['values'] == []


def test_endpoint_invalid_range_returns_400(client, db):
    # 2026-10-17：5Y 已转合法档，非法反例改用 7Y。
    resp = client.get(TREND_URL, query_string={'symbol': 'SZ000001', 'range': '7Y'})

    assert resp.status_code == 400
    assert resp.get_json()['error_code'] == 1001  # ErrorCode.INVALID_PARAMS


# ── 数据来源表述（#1969）──────────────────────────────────────────────
def test_source_is_site_name_not_internal_table(db):
    """出场的是**站点名**，不是内部表名。

    此前这里给的是 `'price_history 前复权收盘价'` —— 用户既看不懂 `price_history`，
    也看不出这根线到底来自哪个网站。口径信息改由 `basis` 单独承担。
    """
    _seed_price_series(db, points=5)

    result = fetch_product_trend(db, 'SZ000001', asset_type='stock', range_key='1M')

    assert result is not None
    assert result['source'] == '新浪财经'
    assert 'price_history' not in result['source']
    # 口径要说清「图上画的是未复权 K 线，而区间涨跌幅按前复权」——两者不同，
    # 不讲清楚用户会拿图上首尾差去核对涨跌幅（#1969）
    assert 'K 线' in result['basis'] and '前复权' in result['basis']


def test_fund_source_is_daily_fund_site(db):
    """场外基金净值来自天天基金（xalpha → pingzhongdata / lsjz）。"""
    _seed_nav_series(db, fund_code='004369')

    result = fetch_product_trend(db, '004369', asset_type='fund', range_key='3M')

    assert result is not None
    assert result['source'] == '天天基金'
    assert '累计净值' in result['basis']


# ── 累计净值口径（#2171）────────────────────────────────────────────
def test_fund_prefers_acc_nav_over_unit_nav(db):
    """有 acc_nav 必须用它（#2171）。

    反向验证目标：还原为只查 unit_nav 的旧实现，本条必须转红（values 会变成
    2.00/2.01…而非 2.50/2.51…）。单位净值遇现金分红除息跳空，画出来是
    「产品暴跌」的假象；累计净值（分红不再投近似复权）才是持有期间真实涨幅。
    """
    _seed_nav_series(db, fund_code='004369', acc_nav=2.5)

    result = fetch_product_trend(db, '004369', asset_type='fund', range_key='3M')

    assert result is not None
    assert result['values'][0] == 2.5, '每点都该是 acc_nav，而不是 unit_nav=2.0'
    assert result['values'] == [2.5, 2.51, 2.52, 2.53, 2.54]


def test_fund_falls_back_to_unit_nav_when_acc_missing(db):
    """acc_nav 缺失（存量行）时回退 unit_nav——与 fund_metrics.load_nav_points 同源。"""
    _seed_nav_series(db, fund_code='004369', acc_nav=None)

    result = fetch_product_trend(db, '004369', asset_type='fund', range_key='3M')

    assert result is not None
    assert result['values'] == [2.0, 2.01, 2.02, 2.03, 2.04]


# ── 建仓期显式起始日（#2171 P1）──────────────────────────────────────
def test_explicit_start_date_overrides_range(db):
    """``start_date`` 给定时忽略档位，窗口从起始日算起（建仓期区间）。

    区间长度因人而异（有人持有了三年，有人三天），档位 1M/3M/6M/1Y 表达不了。
    反向验证目标：删掉 start_date 分支改回只用 RANGE_DAYS，本条转红
    （requested_days 会变 90、dates 会包含起始日之前的点）。
    """
    _seed_nav_series(db, fund_code='004369', points=10, acc_nav=2.5)
    start = date.today() - timedelta(days=5)

    result = fetch_product_trend(db, '004369', asset_type='fund', range_key='3M', start_date=start)

    assert result is not None
    assert result['requested_days'] == 6, '跨度按显式起始日算（含今天）'
    assert all(d >= start.isoformat() for d in result['dates']), '不含起始日之前的点'


def test_start_date_in_future_clamps_to_today(db):
    """起始日晚于今天（首笔买入日就是今天）按今天算：窗口 1 天，不报错。"""
    _seed_nav_series(db, fund_code='004369', points=5, acc_nav=2.5)

    result = fetch_product_trend(
        db,
        '004369',
        asset_type='fund',
        range_key='3M',
        start_date=date.today() + timedelta(days=5),
    )

    assert result is not None
    assert result['requested_days'] == 1
    assert all(d <= date.today().isoformat() for d in result['dates'])


# ── K 线数据（#1969）──────────────────────────────────────────────────
def test_ohlc_is_exchange_only(db):
    """场内回未复权 OHLCV（画 K 线与成交量）；场外为空数组（改画净值线）。

    这条同时锁住「K 线用未复权」：与 `values`（前复权收盘价）**有意不同**——K 线要能跟
    持仓成本对账，前复权价对不上用户实际成交价。
    """
    _seed_price_series(db, points=5)

    result = fetch_product_trend(db, 'SZ000001', asset_type='stock', range_key='1M')

    assert result is not None
    assert len(result['ohlc']) == 5, '每个交易日一根 K 线'
    bar = result['ohlc'][0]
    assert bar['date'] == result['dates'][0]
    assert bar['close'] == 10.0
    assert bar['open'] == 9.5
    assert bar['high'] == 11.0
    assert bar['low'] == 9.0
    assert bar['volume'] == 1000


def test_ohlc_keeps_null_intraday_prices(db):
    """`open/high/low` 缺失时原样回 None——**不用收盘价编造盘中数据**（由前端降级绘制）。"""
    symbol = 'SZ000002'
    _seed_price_series(db, symbol=symbol, points=3)
    db.query(PriceHistory).filter(PriceHistory.symbol == symbol).update(
        {PriceHistory.open: None, PriceHistory.high: None, PriceHistory.low: None}
    )
    db.commit()

    result = fetch_product_trend(db, symbol, asset_type='stock', range_key='1M')

    assert result is not None
    assert result['ohlc'][0]['open'] is None
    assert result['ohlc'][0]['high'] is None
    assert result['ohlc'][0]['close'] == 10.0, '收盘价仍在，K 线才画得出来'


def test_ohlc_empty_for_fund(db):
    """场外基金没有 OHLC → 空数组，前端据此画净值线而不是 K 线。"""
    _seed_nav_series(db, fund_code='004369')

    result = fetch_product_trend(db, '004369', asset_type='fund', range_key='3M')

    assert result is not None
    assert result['ohlc'] == []


def test_endpoint_default_range_is_3m(client, db):
    """设计 §12 ⑤：默认档 3M。"""
    _seed_price_series(db)

    resp = client.get(TREND_URL, query_string={'symbol': 'SZ000001', 'asset_type': 'stock'})

    assert resp.status_code == 200
    assert resp.get_json()['data']['range'] == '3M'
