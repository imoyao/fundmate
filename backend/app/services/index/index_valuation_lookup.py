# -*- coding: utf-8 -*-
"""指数估值的**读路径聚合**：中证官方优先，缺口回落到本地 Wind（#3804）。

## 为什么单独成模块

``index_profile.py`` 在 services 体量基线里是冻结的（176 行 / max_func 69 /
max_cc 13，只减不增）。2026-12-18 实测发现「只取最新一行」会把有值读成空：

    沪深300 最新行（source=csindex+htbr）pe_1 / dividend_yield_1 为空，
    而前一日中证官方两列有值 → 详情页 PE 与股息率从数字变成「—」。

修法是**逐字段回落最近一条非空行**，但若内联进 ``build_index_profile``，
行数与圈复杂度双双超基线。故把读路径下沉到本模块，主函数只留一次调用。
#3804 又要把「官方没有 → 用本地 Wind 缓存」也放进同一处，理由相同。

## 口径纪律（三条，勿混）

- 官方列只认 ``pe_1`` / ``dividend_yield_1``；华泰增强列（``pe_ttm`` /
  ``dividend_ratio``）与 Wind 都不是同一套口径，**只在官方整块缺失时才整体切换到 Wind**，
  绝不「官方缺 PE 就拿 Wind 的 PE 补、股息率仍用官方」——那样拼出来的是一行
  **两个数据源混算**的估值，页面上无从标注，比显示「—」危险。
- 分位跟随估值源：官方行 → 乐咕月频滚动 PE 窗口现算；Wind 行 → 上游算好的 PE 分位。
  两个口径都写进返回值（``percentile_metric``），前端原样展示。
- **0 一律当「没有」**：上游对没有 PE 的指数回 0（2026-12-20 真机实测 931151 光伏产业
  ``pe=0.0``）而不是 null；入库侧已拒收，读侧再挡一次——历史行若按旧口径写入过 0，
  这里必须显示「—」而不是「市盈率 0」（口径变更要收编存量，见 AGENTS「三之四」）。
"""

from __future__ import annotations

from typing import Any, Dict, Optional, Tuple

from sqlalchemy.orm import Session

from app.domains.indices.models import IndexValuation, IndexValuationBaseline
from app.services.index.index_percentile import MIN_BASELINE_POINTS, compute_percentile, window_cutoff

#: 估值来源标识（与 ``index_valuations.source`` / ``market_multi_items.source`` 对齐）
VALUATION_SOURCE_OFFICIAL = 'csindex'
VALUATION_SOURCE_WIND = 'wind'

#: 口径元数据（前端脚注直接展示，不在前端另建映射）
OFFICIAL_METRIC = '中证指数官方口径'
WIND_METRIC = 'Wind 指数域（成份股加权）'
LG_PERCENTILE_METRIC = '滚动市盈率（乐咕乐股月频）'
WIND_PERCENTILE_METRIC = '市盈率 PE 历史分位（Wind 指数域）'

#: 上游 ``wind_code`` 带交易所/编制方后缀（实测请求裸 ``931151`` 也回 ``931151.CSI``）。
#: 读侧按候选形态精确匹配，**不用 LIKE 前缀模糊**：模糊会把 931151 与 9311510 之类混起来。
#: `.WI` 是万得自有指数（万得全A 881001.WI / 885 系基金指数）的后缀，2026-12-20 实测
#: 请求裸 881001 与 881001.WI 都回 881001.WI——没有它，万得系估值落库也读不到。
_WIND_CODE_SUFFIXES = ('.CSI', '.SH', '.SZ', '.SI', '.CNI', '.WI')


def _latest_with(db: Session, code: str, column: Any) -> Optional[IndexValuation]:
    """该指数在 ``column`` 非空的前提下最新的一行（无则 None）。"""
    return (
        db.query(IndexValuation)
        .filter(IndexValuation.index_code == code, column.isnot(None))
        .order_by(IndexValuation.trade_date.desc())
        .first()
    )


def latest_official_valuation(db: Session, code: str) -> Tuple[Optional[float], Optional[float], Optional[str]]:
    """返回 ``(pe, dividend_yield, valuation_date)``，逐字段回落最近非空行。

    Args:
        db: market 域会话（``index_valuations`` 属 market 域）。
        code: 裸 6 位指数码。
    """
    pe_row = _latest_with(db, code, IndexValuation.pe_1)
    dy_row = _latest_with(db, code, IndexValuation.dividend_yield_1)

    pe = float(pe_row.pe_1) if pe_row is not None and pe_row.pe_1 is not None else None
    dividend_yield = (
        float(dy_row.dividend_yield_1) if dy_row is not None and dy_row.dividend_yield_1 is not None else None
    )
    dates = [r.trade_date for r in (pe_row, dy_row) if r is not None and r.trade_date is not None]
    valuation_date = min(dates).isoformat() if dates else None
    return pe, dividend_yield, valuation_date


def _positive(value: Any) -> Optional[float]:
    """只认 ``> 0`` 的估值：0 / 负数 / 非数值一律「没有」（上游用 0 表示缺失）。"""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _percentile(value: Any) -> Optional[float]:
    """分位：只认 ``0 < v <= 100``；0 同样按缺失处理（口径与 ``_positive`` 一致）。"""
    number = _positive(value)
    return number if number is not None and number <= 100 else None


def latest_wind_valuation(db: Session, code: str) -> Optional[Dict[str, Any]]:
    """本地已落库的 Wind 指数估值（``market_multi_items``，``source='wind_valuation'``）。

    数据由每日 ``TemperatureJob`` 写入（目标池 = 宽基 + 申万一级 + 用户触达/核心池，
    见 :mod:`app.services.index.index_valuation_pool`）。取不到 / 该行标 ``stale`` 一律 ``None``
    ——**不拿隔日坏数据顶替官方口径**。
    """
    from app.domains.temperature.models import MarketMultiItem
    from app.services.thermometer.wind_valuation import WIND_VALUATION_SOURCE

    row = (
        db.query(MarketMultiItem)
        .filter(
            MarketMultiItem.source == WIND_VALUATION_SOURCE,
            MarketMultiItem.item_type == 'index',
            MarketMultiItem.item_code.in_([code, *(code + suffix for suffix in _WIND_CODE_SUFFIXES)]),
            MarketMultiItem.stale.is_not(True),
        )
        .order_by(MarketMultiItem.collected_at.desc())
        .first()
    )
    if row is None:
        return None
    data = row.data or {}
    return {
        'pe': _positive(data.get('pe')),
        'pb': _positive(data.get('pb')),
        'dividend_yield': _positive(data.get('dividend_yield')),
        'pe_percentile': _percentile(data.get('pe_percentile')),
        'valuation_date': data.get('valuation_date'),
    }


def latest_wind_profile(db: Session, code: str) -> Optional[Dict[str, Any]]:
    """本地已落库的 Wind 指数**档案**（`market_multi_items`，source=`wind_index_profile`）。

    由每日 `index_wind_profile` job 写入，只含 `index_catalog` 里 source='wind' 的万得系。
    取不到 / stale 一律 None——展示字段缺失由前端降级「—」，不编造。
    """
    from app.domains.temperature.models import MarketMultiItem
    from app.services.adapters.wind_index_profile import SOURCE as PROFILE_SOURCE

    row = (
        db.query(MarketMultiItem)
        .filter(
            MarketMultiItem.source == PROFILE_SOURCE,
            MarketMultiItem.item_type == 'index',
            MarketMultiItem.item_code == code,
            MarketMultiItem.stale.is_not(True),
        )
        .order_by(MarketMultiItem.collected_at.desc())
        .first()
    )
    if row is None:
        return None
    data = row.data or {}
    return {
        'base_date': data.get('base_date'),
        'base_point': _positive(data.get('base_point')),
        'constituent_count': data.get('constituent_count'),
        'publisher_full_name': data.get('publisher_full_name'),
    }


def _baseline_percentile(db: Session, code: str) -> Tuple[Optional[float], Optional[str]]:
    """乐咕月频基线窗口现算的 PE 分位，返回 ``(percentile, 基线最新采样日)``。"""
    rows = (
        db.query(IndexValuationBaseline.trade_date, IndexValuationBaseline.pe_ttm)
        .filter(
            IndexValuationBaseline.index_code == code,
            IndexValuationBaseline.trade_date >= window_cutoff(),
        )
        .order_by(IndexValuationBaseline.trade_date)
        .all()
    )
    series = [float(pe) for _d, pe in rows if pe is not None]
    if len(series) < MIN_BASELINE_POINTS:
        return None, None
    # current = 序列最新点（同口径自比：乐咕滚动 PE 在乐咕序列里的位置——
    # 不可拿中证官方 pe_1 去比乐咕序列，两套口径不可混）
    percentile = compute_percentile(series[-1], series, direction='asc')
    return percentile, (rows[-1][0].isoformat() if rows[-1][0] else None)


def latest_index_valuation(db: Session, code: str) -> Dict[str, Any]:
    """详情页估值聚合：中证官方优先，整块缺失时回落本地 Wind。

    Args:
        db: market 域会话。
        code: 裸 6 位指数码。

    Returns:
        ``pe / dividend_yield / valuation_date``（缺失为 ``None``，前端降级「—」）、
        ``valuation_source``（``csindex`` | ``wind``）、``valuation_metric``（口径元数据）、
        ``pe_percentile / percentile_metric / percentile_date``（分位与源同口径）。
    """
    pe, dividend_yield, valuation_date = latest_official_valuation(db, code)
    valuation_source = VALUATION_SOURCE_OFFICIAL
    valuation_metric = OFFICIAL_METRIC
    percentile, percentile_metric, percentile_date = None, LG_PERCENTILE_METRIC, None

    # 官方口径整块缺失（中证只给自有/合作指数发 indicator 文件）才切 Wind：
    # 逐字段混拼会让同一行估值来自两个源，页面又没地方标注。
    wind_used = False
    if pe is None and dividend_yield is None:
        wind = latest_wind_valuation(db, code)
        if wind is not None and (wind['pe'] is not None or wind['dividend_yield'] is not None):
            pe, dividend_yield, valuation_date = wind['pe'], wind['dividend_yield'], wind['valuation_date']
            valuation_source, valuation_metric = VALUATION_SOURCE_WIND, WIND_METRIC
            percentile, percentile_metric, percentile_date = (
                wind['pe_percentile'],
                WIND_PERCENTILE_METRIC,
                wind['valuation_date'],
            )
            wind_used = True
    if not wind_used:
        percentile, percentile_date = _baseline_percentile(db, code)

    result: Dict[str, Any] = {
        'pe': pe,
        'dividend_yield': dividend_yield,
        'valuation_date': valuation_date,
        'valuation_source': valuation_source,
        'valuation_metric': valuation_metric,
        'pe_percentile': percentile,
        'percentile_metric': percentile_metric,
        'percentile_date': percentile_date,
    }
    # 万得系档案（发布机构全称 / 基期 / 成份数）：只填 `index_profile` 已有的
    # `publish_date` / `cons_number` 两个键，经 **valuation 覆盖中证官网的 None。
    # 档案表只存 source='wind' 的万得码 ⇒ 不会误伤中证/国证指数的权威快照字段。
    # 键存在但值为 None 时也不覆盖：让 basic 的值或前端「—」保持原样。
    profile = latest_wind_profile(db, code)
    if profile:
        if profile.get('base_date'):
            result['publish_date'] = profile['base_date']
        if profile.get('constituent_count') is not None:
            result['cons_number'] = profile['constituent_count']
    return result


__all__ = [
    'OFFICIAL_METRIC',
    'VALUATION_SOURCE_OFFICIAL',
    'VALUATION_SOURCE_WIND',
    'WIND_METRIC',
    'latest_index_valuation',
    'latest_official_valuation',
    'latest_wind_valuation',
]
