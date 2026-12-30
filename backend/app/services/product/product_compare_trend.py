# -*- coding: utf-8 -*-
"""产品对比的走势取数（含「全部」区间的在线补全）。

## 为什么单独一层

 ``product_trend.fetch_product_trend`` 是详情页口径：档位式区间（最长 5Y），
数据不足时靠后台按需回补、本请求诚实降级。对比页新增「全部」档（§10.2）需要
**一次拿到全历史**——不能等后台回补，否则用户点「全部」看到的是近 1 年的一条线，
而它被标成「全部」。故这里补一条同步取数路径：

- 基金：先读本地 ``daily_worth`` 全量；本地覆盖明显不足（冷集只留近 1 年）时，
  经 ``XalphaAdapter.fetch_fund_nav(code)`` 一次拉全历史（``pingzhongdata``，753KB，
  不是逐日分页），文件层 TTL 24h 缓存，**不落库**（数据策略：按需取、不堆存量）；
- 指数：本地 ``index_daily`` 全量（起点 1990），无日线照旧空序列；
- 管理：走势以代表作基金净值代理，由 ``product_compare_manager`` 调用本模块。

在线取数失败/为空时降级为本地可用段并记 warning——「降级」与「静默」的区别是这条日志。
开关沿用 ``FUND_NAV_ON_DEMAND_ENABLED``：置 0/false/no/off 时只读本地，不再打外部源。

## 不做的事

- 不把在线序列写库（写库是 ``fund_nav_on_demand`` 后台回补的职责，读路径不抢写）；
- 不重试轰炸：失败一次即降级，同日不重复打源（TTL 只缓存成功结果，失败靠上层
  每次请求重试一次的代价可接受——用户点「全部」本就不是高频动作）。
"""

from __future__ import annotations

import datetime as dt
import os
from typing import Any, List, Sequence, Tuple

from loguru import logger
from sqlalchemy.orm import Session

from app.core.cache import CacheService
from app.services.product import product_trend

#: 「全部」区间在库内的取数起点：1990 年早于国内公募基金诞生（1998），等价于全历史
_ALL_START = dt.date(1990, 1, 1)
#: 全历史净值缓存 TTL（秒）：一天一次足够——净值每日更新，且「全部」不是高频动作
_ALL_CACHE_TTL_SECONDS = 24 * 3600
#: 本地序列跨度短于该天数时认为「盖不住全历史」，尝试在线补全
#: （冷集只留近 1 年 ⇒ 会触发；热集全历史 ⇒ 直接读本地，不打外部源）
_MIN_LOCAL_SPAN_DAYS = 365 * 3

_all_nav_cache = CacheService(namespace='compare_all_nav')

_TRUTHY_OFF = {'0', 'false', 'no', 'off'}

Series = List[Tuple[dt.date, float]]


def _online_allowed() -> bool:
    """在线取数开关（与 ``fund_nav_on_demand`` 同一体例：空值/乱值不改变默认开启）。"""
    return os.getenv('FUND_NAV_ON_DEMAND_ENABLED', '1').strip().lower() not in _TRUTHY_OFF


def _local_fund_series(db: Session, fund_code: str) -> Series:
    """本地净值全量（``acc_nav`` 优先，缺失回退 ``unit_nav``，与详情页同源）。"""
    return product_trend._fetch_nav_series(db, fund_code, _ALL_START)


def _local_index_series(db: Session, index_code: str) -> Series:
    """本地指数日线全量；无日线返回空序列（诚实降级，不画假曲线）。"""
    series, _source = product_trend._fetch_index_series(db, index_code, _ALL_START)
    return series


def _online_fund_series(fund_code: str) -> Series:
    """在线全历史净值（天天基金公开接口，TTL 缓存，不落库）。

    只缓存**成功且非空**的结果：空结果若也缓存，等于把一次网络抖动变成一天的数据缺失。
    """
    cache_key = f'nav:{fund_code}'
    cached = _all_nav_cache.get(cache_key)
    if isinstance(cached, list):
        try:
            return [(dt.date.fromisoformat(str(day)), float(value)) for day, value in cached]
        except (TypeError, ValueError):
            # 缓存结构不认识（版本演进/脏数据）：当未命中，重新取一次
            _all_nav_cache.invalidate(cache_key)

    try:
        from app.services.adapters.xalpha_adapter import XalphaAdapter

        records = XalphaAdapter().fetch_fund_nav(fund_code)
    except Exception as exc:  # noqa: BLE001 — 外部源失败不得让对比页 500
        logger.warning(f'对比页「全部」区间在线取净值失败 fund {fund_code}：{exc}')
        return []

    series: Series = []
    for row in records or []:
        day = row.get('date')
        value = row.get('acc_nav')
        if value is None:
            value = row.get('unit_nav')
        if not isinstance(day, dt.date) or value is None:
            continue
        try:
            numeric = float(value)
        except (TypeError, ValueError):
            continue
        if numeric <= 0:
            continue
        series.append((day, round(numeric, 4)))
    if not series:
        return []
    series.sort(key=lambda item: item[0])
    _all_nav_cache.set(
        cache_key,
        [[day.isoformat(), value] for day, value in series],
        ttl=_ALL_CACHE_TTL_SECONDS,
    )
    return series


def _needs_online(local: Series) -> bool:
    """本地是否明显盖不住全历史（跨度不足 3 年视为不足）。"""
    if len(local) < 2:
        return True
    return (local[-1][0] - local[0][0]).days < _MIN_LOCAL_SPAN_DAYS


def _all_fund_series(db: Session, fund_code: str) -> Series:
    """基金全历史：本地优先，覆盖不足时在线补全，取更长的一份。"""
    local = _local_fund_series(db, fund_code)
    if not _needs_online(local) or not _online_allowed():
        return local
    online = _online_fund_series(fund_code)
    if not online:
        return local
    if not local:
        return online
    return online if len(online) > len(local) else local


def fetch_series(
    db: Session,
    symbol: str,
    asset_type: str,
    range_key: str,
) -> Series:
    """按区间取单标的序列（日期, 数值），失败返回空序列而非抛错。

    ``range_key == 'ALL'`` 走全历史分支；其余档位复用详情页 ``fetch_product_trend``，
    与详情页同一口径（含场内 K 线未复权 / 基金累计净值等既有约定）。
    """
    code = (symbol or '').strip().upper()
    if not code:
        return []
    try:
        if range_key == 'ALL':
            if asset_type == 'fund':
                return _all_fund_series(db, code)
            if asset_type == 'index':
                return _local_index_series(db, code)
            return []
        trend = product_trend.fetch_product_trend(db, code, asset_type, range_key)
    except Exception as exc:  # noqa: BLE001 — 单标的失败只少一条线
        logger.warning(f'对比页走势取数失败 {asset_type} {code}（{range_key}）：{exc}')
        return []
    if not trend:
        return []
    dates = trend.get('dates') or []
    values = trend.get('values') or []
    if len(dates) != len(values):
        return []
    out: Series = []
    for day, value in zip(dates, values):
        if value is None:
            continue
        try:
            out.append((dt.date.fromisoformat(str(day)), float(value)))
        except (TypeError, ValueError):
            continue
    return out


def normalized_points(series: Sequence[Tuple[dt.date, float]]) -> List[List[Any]]:
    """序列归一到起点 = 100（同区间起点同刻度，才比得出相对强弱）。"""
    if len(series) < 2:
        return []
    base = next((value for _day, value in series if value and value > 0), None)
    if base is None:
        return []
    return [[day.isoformat(), round(value / base * 100, 2)] for day, value in series if value]


def points_for(db: Session, symbol: str, asset_type: str, range_key: str) -> List[List[Any]]:
    """前端直接可画的归一化点（``[[日期, 点位], ...]``）。"""
    return normalized_points(fetch_series(db, symbol, asset_type, range_key))


__all__ = ['fetch_series', 'normalized_points', 'points_for']
