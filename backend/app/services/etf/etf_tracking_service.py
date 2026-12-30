# -*- coding: utf-8 -*-
"""ETF 跟踪偏离三层拆解的取数 + 组装（#1944 第 2 项）。

纯计算在 ``services/analytics/etf_tracking.py``；本模块只负责**取数**：

| 层 | 取数 | 说明 |
|---|---|---|
| 指数日线 | ``index_metrics`` 同一条链（中证官网 → 腾讯 → 本地） | 不另起口径 |
| ETF 净值 | akshare ``fund_etf_fund_info_em`` 的**日增长率**复利 | 净值遇分红跳空，只有日增长率自洽 |
| ETF 场内价 | ``direct_feeds.fetch_daily_tencent``（前复权） | 与 etf_compare 同一路 |
| 运作费率 | ``etf_scale_fee.build_fee_map``（管理费 + 托管费） | 缺项 → 费率拖累 null |
| 跟踪指数 | ``channel_links``（``index_etf`` 反向查） | 覆盖率约 66.4%，无关联 → 整块不可用 |

数据策略与 ``etf_compare`` 同款：**按需抓 + TTL 缓存 + 不入库 + 可降级**（用户打开
ETF 详情页才抓，缓存内零外部请求；任一源失败只让对应层 ``null``，不整块 500）。
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.core.cache import CacheService
from app.services.analytics.etf_tracking import (
    DISCLAIMER,
    MIN_COMMON_DAYS,
    nav_points_from_growth,
    premium_rate,
    tracking_decomposition,
)
from app.services.etf.etf_scale_fee import build_fee_map

SOURCE_ETF_TRACKING = 'ETF 净值（日增长率复利）/ 指数日线 / ETF 场内价 / etf_fee_rates'

_CACHE = CacheService(namespace='etf_tracking')
_TTL_SECONDS = 3600
#: 日线回看天数：覆盖近 1 年（12 自然月 ≈ 366 天）+ 节假日余量。
_LOOKBACK_DAYS = 430


def _pick_frame(df: Any) -> Tuple[List[Tuple[date, Optional[float]]], Optional[Tuple[date, float]]]:
    """``fund_etf_fund_info_em`` DataFrame → ``(日增长率序列, 最新单位净值)``。

    两样都要，因为**口径不同**：
    - 日增长率 → 复利成**归一化净值链**（起点 1.0），用于算净值偏离（分红再投口径，
      单位净值遇分红除息会跳空）；
    - 最新**单位净值** → 与场内价同一尺度，用于算折溢价率（拿归一化链去比场内价
      会得出 300% 这种荒唐数——2026-12-23 实测踩过）。

    坏行（日期解析失败 / 数值非数值）跳过，不补 0。
    """
    if df is None or getattr(df, 'empty', True) or not hasattr(df, 'columns'):
        return [], None
    if '净值日期' not in df.columns or '日增长率' not in df.columns:
        return [], None
    rows: Dict[date, Tuple[float, Optional[float]]] = {}
    for i in range(len(df)):
        rec = df.iloc[i]
        try:
            day = date.fromisoformat(str(rec['净值日期'])[:10])
            growth = float(rec['日增长率'])
        except (TypeError, ValueError, KeyError):
            continue
        if growth != growth:  # NaN
            continue
        unit: Optional[float] = None
        if '单位净值' in df.columns:
            try:
                value = float(rec['单位净值'])
                if value == value and value > 0:
                    unit = value
            except (TypeError, ValueError, KeyError):
                unit = None
        rows[day] = (growth, unit)
    ordered = sorted(rows.items())
    growth_rows: List[Tuple[date, Optional[float]]] = [(d, g) for d, (g, _u) in ordered]
    latest_nav: Optional[Tuple[date, float]] = None
    for d, (_g, unit) in reversed(ordered):
        if unit is not None:
            latest_nav = (d, unit)
            break
    return growth_rows, latest_nav


def fetch_etf_nav_frame(
    code: str, lookback_days: int = _LOOKBACK_DAYS
) -> Tuple[List[Tuple[date, Optional[float]]], Optional[Tuple[date, float]]]:
    """akshare ``fund_etf_fund_info_em`` 取 (日增长率序列, 最新单位净值)；失败返回 ([], None)。"""
    try:
        from app.core.akshare_lazy import get_akshare

        end = date.today()
        start = end - timedelta(days=lookback_days)
        df = get_akshare().fund_etf_fund_info_em(
            fund=code, start_date=start.strftime('%Y%m%d'), end_date=end.strftime('%Y%m%d')
        )
        return _pick_frame(df)
    except Exception as e:  # noqa: BLE001 - 外部源失败 → 该层 null
        from loguru import logger

        logger.warning(f'ETF 净值序列取数失败 code={code}: {e}')
        return [], None


def fetch_etf_growth_series(code: str, lookback_days: int = _LOOKBACK_DAYS) -> List[Tuple[date, Optional[float]]]:
    """只取日增长率序列（兼容旧调用方；取数与折溢价共用上面那一次请求）。"""
    return fetch_etf_nav_frame(code, lookback_days)[0]


def _tracking_index_of(db: Session, etf_code: str) -> Optional[Tuple[str, Optional[str]]]:
    """ETF → 跟踪指数（``channel_links`` 的 ``index_etf`` 反向查）；无关联返回 None。"""
    from app.domains.funds.models import ChannelLink
    from app.domains.indices.models import IndexCatalog

    row = db.query(ChannelLink).filter(ChannelLink.link_type == 'index_etf', ChannelLink.to_symbol == etf_code).first()
    if row is None:
        return None
    catalog = db.query(IndexCatalog.exchange).filter(IndexCatalog.index_code == row.from_symbol).first()
    return row.from_symbol, (catalog.exchange if catalog is not None else None)


def _feeder_code_of(db: Session, etf_code: str) -> Optional[str]:
    """ETF → 场外联接基金（``channel_links`` 的 ``etf_feeder``）；无关联返回 None。"""
    from app.domains.funds.models import ChannelLink

    row = (
        db.query(ChannelLink).filter(ChannelLink.link_type == 'etf_feeder', ChannelLink.from_symbol == etf_code).first()
    )
    return row.to_symbol if row is not None else None


def _feeder_annual_fee_pct(db: Session, feeder_code: str) -> Optional[float]:
    """联接基金年化运作费率（管理费 + 托管费 + 销售服务费，**百分数**）。

    三项齐全才算可算——与 ``fund_fee_ledger._annual_cost_block`` 同一判据：
    把「没同步到」当成「本来没有」会造出偏低的费率，比缺数更贵。

    ⚠️ 单位：``fee_ratios.rate`` 存的是**小数**（0.005 = 0.5%），而
    ``etf_scale_fee.build_fee_map`` 返回的是**百分数**（0.15 = 0.15%/年）。
    两者必须换算到同一尺度再相减，否则费率差会差 100 倍（实测踩过）。
    """
    from app.services.fund.fund_fee_ledger import _annual_fee_rates  # 单一取数实现，不另写一份

    rates = _annual_fee_rates(db, feeder_code)
    parts = [rates.get('management'), rates.get('custody'), rates.get('sales_service')]
    if any(v is None for v in parts):
        return None
    return round(sum(float(v) for v in parts if v is not None) * 100, 4)


def _feeder_block(db: Session, etf_code: str, etf_fee_pct: Optional[float]) -> Dict[str, Any]:
    """联接层损耗块：联接基金 vs 场内 ETF 的年化费率差（只出费率差，见 ``feeder_cost_gap``）。"""
    from app.services.analytics.etf_tracking import feeder_cost_gap

    feeder_code = _feeder_code_of(db, etf_code)
    if feeder_code is None:
        return feeder_cost_gap(None, None) | {
            'reason': '该 ETF 没有场外联接基金记录（关联按名称匹配建立，覆盖率约 68%）',
            'feeder_code': None,
            'feeder_annual_fee_pct': None,
            'etf_annual_fee_pct': etf_fee_pct,
        }
    feeder_fee = _feeder_annual_fee_pct(db, feeder_code)
    block = feeder_cost_gap(feeder_fee, etf_fee_pct)
    block['feeder_code'] = feeder_code
    return block


def _price_points(etf_code: str) -> List[Tuple[date, float]]:
    """ETF 场内前复权收盘价（与 etf_compare 同一路：腾讯日线）。"""
    from app.services.adapters import direct_feeds

    rows = direct_feeds.fetch_daily_tencent(etf_code, start_date=date.today() - timedelta(days=_LOOKBACK_DAYS))
    out: List[Tuple[date, float]] = []
    for d, close in rows or []:
        try:
            day = date.fromisoformat(str(d)[:10])
            value = float(close)
        except (TypeError, ValueError):
            continue
        if value > 0:
            out.append((day, value))
    return sorted(out, key=lambda x: x[0])


def _index_points(db: Session, index_code: str, exchange: Optional[str]) -> List[Tuple[date, float]]:
    from app.services.index import index_metrics

    rows, _source = index_metrics._fetch_daily_series(db, index_code, exchange)
    out: List[Tuple[date, float]] = []
    for d, close in rows or []:
        try:
            day = date.fromisoformat(str(d)[:10])
            value = float(close)
        except (TypeError, ValueError):
            continue
        if value > 0:
            out.append((day, value))
    return sorted(out, key=lambda x: x[0])


def _annual_fee_pct(db: Session, etf_code: str) -> Optional[float]:
    """ETF 年化运作费率（管理费 + 托管费，%）；任一缺项返回 None（不补 0）。"""
    try:
        fee = build_fee_map(db, [etf_code]).get(etf_code) or {}
    except Exception as e:  # noqa: BLE001 - 费率链挂 → 该层 null
        from loguru import logger

        logger.warning(f'ETF 费率抓取失败 code={etf_code}: {e}')
        return None
    mgmt, custody = fee.get('mgmt_fee_pct'), fee.get('custody_fee_pct')
    if mgmt is None or custody is None:
        return None
    return float(mgmt) + float(custody)


def _empty(etf_code: str, reason: str) -> Dict[str, Any]:
    block = tracking_decomposition([], [])
    block['reason'] = reason
    return {
        'etf_code': etf_code,
        'index_code': None,
        'as_of': None,
        'disclaimer': DISCLAIMER,
        'tracking': block,
        'feeder': {
            'available': False,
            'reason': reason,
            'source': 'fee_ratios（联接）/ etf_fee_rates（ETF）',
            'as_of': None,
            'age_note': None,
            'feeder_annual_fee_pct': None,
            'etf_annual_fee_pct': None,
            'fee_gap_pp': None,
            'caveats': [],
        },
        'premium': {
            'available': False,
            'reason': reason,
            'source': SOURCE_ETF_TRACKING,
            'as_of': None,
            'age_note': '场内价用最近一条日线与最近一条净值比较',
            'premium_pct': None,
            'price': None,
            'nav': None,
        },
        'caveats': ['ETF 跟踪偏离依赖「指数↔ETF」关联关系（按名称匹配建立，覆盖率约 66.4%）'],
    }


def _build(db: Session, etf_code: str) -> Dict[str, Any]:
    found = _tracking_index_of(db, etf_code)
    if found is None:
        return _empty(etf_code, '该 ETF 没有关联指数记录（指数↔ETF 关联按名称匹配建立），无法拆解跟踪偏离')
    index_code, exchange = found

    growth, latest_nav = fetch_etf_nav_frame(etf_code)
    nav_points = nav_points_from_growth(growth)
    index_points = _index_points(db, index_code, exchange)
    price_points = _price_points(etf_code)
    fee_pct = _annual_fee_pct(db, etf_code)

    tracking = tracking_decomposition(nav_points, index_points, price_points, fee_pct)
    price_last = price_points[-1] if price_points else None
    # 折溢价率必须用**实际单位净值**（与场内价同尺度）；归一化净值链只用于算净值偏离
    nav_last = latest_nav
    rate = premium_rate(price_last[1] if price_last else None, nav_last[1] if nav_last else None)
    premium = {
        'available': rate is not None,
        'reason': None if rate is not None else '场内价或净值缺项，无法计算折溢价率',
        'source': SOURCE_ETF_TRACKING,
        'as_of': (min(price_last[0], nav_last[0]).isoformat() if price_last and nav_last else None),
        'age_note': '场内价用日线最新收盘、净值用最新单位净值；两者日期可能差一天',
        'premium_pct': rate,
        'price': round(price_last[1], 4) if price_last else None,
        'nav': round(nav_last[1], 4) if nav_last else None,
    }
    return {
        'etf_code': etf_code,
        'index_code': index_code,
        'as_of': tracking.get('as_of'),
        'disclaimer': DISCLAIMER,
        'tracking': tracking,
        'feeder': _feeder_block(db, etf_code, fee_pct),
        'premium': premium,
        'caveats': [
            '净值序列用日增长率复利构造（单位净值遇分红跳空，口径不连续）',
            f'共同交易日下限 {MIN_COMMON_DAYS} 天，不足时不出三层拆解',
            '费率取最近一次同步快照；缺项时费率拖累与残差为 null',
        ],
    }


def build_etf_tracking(db: Session, etf_code: str) -> Dict[str, Any]:
    """ETF 跟踪偏离三层拆解 + 折溢价率（纯读 + 按需抓，TTL 1h）。"""
    code = (etf_code or '').strip()
    if not code:
        raise ValueError('缺少 etf_code')

    def _compute() -> Dict[str, Any]:
        try:
            return _build(db, code)
        except Exception as e:  # noqa: BLE001 - 单块失败不 500
            from loguru import logger

            logger.warning(f'ETF 跟踪偏离组装失败 code={code}: {e}')
            return _empty(code, '跟踪偏离组装失败，已按不可用降级')

    return _CACHE.get_or_set(f'tracking:{code}', _compute, ttl=_TTL_SECONDS)


__all__ = ['SOURCE_ETF_TRACKING', 'build_etf_tracking', 'fetch_etf_growth_series']
