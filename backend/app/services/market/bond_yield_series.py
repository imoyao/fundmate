# -*- coding: utf-8 -*-
"""10 年期中国国债收益率**日频序列**（#1944 ERP 股债性价比的输入）。

## 为什么单开一个模块

库内只有 ``market_bond_yield_daily``（#1460 P1）：**每天一行快照**，从上线日起
才逐日累积；而 ERP 分位要**近 5 年月频对齐**的国债序列，用快照凑不出历史。
``market_service._fetch_bond_yield_10y`` 又只取近 30 天（首屏要快）且只回两个数。

本模块只做一件事：拿到「某日起的 10Y 国债日频序列」，供 ERP 计算使用。

## 口径

- 源 = akshare ``bond_zh_us_rate(start_date=...)``（与 ``market_service`` /
  ``thermometer/fetchers`` 同一个源），列名精确匹配 ``^中国国债收益率\\s*10\\s*年$``
  ——**不能**用「含 10年」匹配，否则会被「中国国债收益率10年-2年」期限利差列覆盖
  （market_service 里 2026-09-12 实测过的坑）。
- **按需抓 + TTL 缓存（24h）+ 不落库**：与 ``/api/products/index-returns/``
  同一数据策略（用户打开页面才抓，缓存内零外部请求）。
- **降级顺序**：akshare → 库内 ``market_bond_yield_daily`` 快照（有几条用几条）。
  两条都空 → 返回空列表，调用方判 ``available=False``，不补 0、不外推。
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any, Callable, Dict, List, Optional, Tuple

from loguru import logger
from sqlalchemy.orm import Session

from app.core.cache import CacheService

SOURCE_YIELD = 'akshare bond_zh_us_rate / market_bond_yield_daily'

#: 序列回看天数：5 年分位窗口（含闰年冗余），与 ``index_percentile.PERCENTILE_WINDOW_DAYS`` 同量级。
SERIES_LOOKBACK_DAYS = 5 * 366

#: 缓存 TTL（秒）：国债日频，一天抓一次足够。
YIELD_CACHE_TTL = 24 * 3600

#: 列名精确匹配（理由见模块 docstring）。
_CN_10Y_RE = re.compile(r'^中国国债收益率\s*10\s*年$')

_CACHE = CacheService(namespace='bond_yield_series')


def _series_from_frame(df: Any) -> List[Tuple[date, float]]:
    """DataFrame → ``[(date, cn_10y)]``（升序、去空、去重）。"""
    if df is None or getattr(df, 'empty', True) or not hasattr(df, 'columns'):
        return []
    col = None
    for c in df.columns:
        if _CN_10Y_RE.match(str(c).strip()):
            col = c
            break
    if col is None:
        logger.warning('10Y 国债序列：未匹配到「中国国债收益率10年」列，列名={}', list(df.columns))
        return []
    out: Dict[date, float] = {}
    for d, v in zip(df['日期'], df[col]):
        if v is None:
            continue
        try:
            fv = float(v)
        except (TypeError, ValueError):
            continue
        if fv <= 0:
            continue
        try:
            day = date.fromisoformat(str(d)[:10])
        except ValueError:
            continue
        out[day] = fv
    return sorted(out.items())


def fetch_cn_10y_from_akshare(start_date: date) -> List[Tuple[date, float]]:
    """akshare ``bond_zh_us_rate`` 取 ``start_date`` 起的 10Y 国债日频序列（best-effort）。"""
    try:
        from app.core.akshare_lazy import get_akshare

        df = get_akshare().bond_zh_us_rate(start_date=start_date.strftime('%Y%m%d'))
        return _series_from_frame(df)
    except Exception as e:  # noqa: BLE001 - 外部源失败由调用方降级，不抛到视图
        logger.warning('10Y 国债序列取数失败（降级）: {}', e)
        return []


def _series_from_db(db: Optional[Session], since: date) -> List[Tuple[date, float]]:
    """库内 ``market_bond_yield_daily`` 快照（有几条用几条，空则空列表）。"""
    if db is None:
        return []
    try:
        from app.domains.market.models import MarketBondYieldDaily

        rows = (
            db.query(MarketBondYieldDaily.trade_date, MarketBondYieldDaily.cn_10y)
            .filter(MarketBondYieldDaily.trade_date >= since, MarketBondYieldDaily.cn_10y.isnot(None))
            .order_by(MarketBondYieldDaily.trade_date)
            .all()
        )
    except Exception as e:  # noqa: BLE001 - 表缺失/查询失败不该让 ERP 整块报错
        logger.warning('读库内 10Y 国债快照失败（降级）: {}', e)
        return []
    out: List[Tuple[date, float]] = []
    for d, v in rows:
        try:
            fv = float(v)
        except (TypeError, ValueError):
            continue
        if fv > 0:
            out.append((d, fv))
    return out


def load_cn_10y_series(
    db: Optional[Session],
    *,
    today: Optional[date] = None,
    lookback_days: int = SERIES_LOOKBACK_DAYS,
    fetcher: Optional[Callable[[date], List[Tuple[date, float]]]] = None,
) -> List[Tuple[date, float]]:
    """10Y 国债日频序列：akshare（TTL 24h 缓存）→ 库内快照兜底。

    Returns:
        ``[(date, yield_pct)]`` 升序；两条通道都空返回 ``[]``（调用方判不可用）。
    """
    base = today or date.today()
    start = base - timedelta(days=lookback_days)
    fetch = fetcher or fetch_cn_10y_from_akshare

    def _compute() -> List[Tuple[date, float]]:
        series = fetch(start)
        if series:
            return [day for day in series if day[0] >= start]
        return _series_from_db(db, start)

    cached = _CACHE.get_or_set(f'cn10y:{start.isoformat()}', _compute, ttl=YIELD_CACHE_TTL)
    return list(cached or [])


__all__ = [
    'SERIES_LOOKBACK_DAYS',
    'SOURCE_YIELD',
    'fetch_cn_10y_from_akshare',
    'load_cn_10y_series',
]
