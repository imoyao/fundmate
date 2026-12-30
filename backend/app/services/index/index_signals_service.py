# -*- coding: utf-8 -*-
"""指数衍生信号组装（#1944 第 1、4 项）：ERP 股债性价比 + 估值分位定投回测。

纯计算在 ``services/analytics/index_signals.py``；本模块只做**取数 + 组装**：

- PE 序列：``index_valuation_baselines``（乐咕月频，近 5 年窗口，与 ``index-profile``
  的 PE 分位同一个表同一窗口，不另起口径）；
- 10Y 国债：``services/market/bond_yield_series``（akshare + TTL 缓存，库内快照兜底）；
- 指数日线：与 ``/api/products/index-returns/`` **同一份**取数
  （``index_metrics._catalog_entry`` + ``_fetch_daily_series``，不新建第二套日线链）。

口径纪律：
- 名录未命中返回 ``None``（调用方转 404，与 index-profile / index-returns 同约定）；
- 缺数逐块 ``available=False`` + ``reason``，不补 0、不静默降级成「健康」；
- 固定带 ``disclaimer='客观参考，非投资建议'``，不给买卖指令。
"""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Optional, Tuple

from loguru import logger
from sqlalchemy.orm import Session

from app.core.cache import CacheService
from app.services.analytics.index_signals import DISCLAIMER, dca_backtest, erp_signal
from app.services.analytics.index_trend import build_trend_position
from app.services.index.index_percentile import window_cutoff
from app.services.market.bond_yield_series import SOURCE_YIELD, load_cn_10y_series

SOURCE_SIGNALS = 'index_valuation_baselines（乐咕月频 PE）/ 10Y 国债 / index_daily'

_CACHE = CacheService(namespace='index_signals')
#: 结果缓存 1h：PE 月频 + 国债日频，吃缓存挡重复外部请求（与 index-returns 同档）。
_SIGNALS_TTL_SECONDS = 3600


def _pe_series(db: Session, code: str) -> List[Tuple[date, Optional[float]]]:
    """乐咕月频 PE 基线（近 5 年窗口，与 index-profile 的 PE 分位同表同窗口）。"""
    from app.domains.indices.models import IndexValuationBaseline

    rows = (
        db.query(IndexValuationBaseline.trade_date, IndexValuationBaseline.pe_ttm)
        .filter(
            IndexValuationBaseline.index_code == code,
            IndexValuationBaseline.trade_date >= window_cutoff(),
        )
        .order_by(IndexValuationBaseline.trade_date)
        .all()
    )
    return [(d, float(pe) if pe is not None else None) for d, pe in rows]


def _index_daily(db: Session, code: str, exchange: Optional[str]) -> List[Tuple[date, float]]:
    """指数日线（与 ``/api/products/index-returns/`` 同一条取数链，不另起口径）。"""
    from app.services.index import index_metrics

    rows, _source = index_metrics._fetch_daily_series(db, code, exchange)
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


def _drawdown_position(series: List[Tuple[date, float]]) -> Dict[str, Any]:
    """回撤位置（客观事实）：最新点位距近 1 年最高点的距离（%）。

    只回答「离高点还有多远」，不判断该不该卖（止盈是用户自己的目标，不由代码代答）。
    """
    block: Dict[str, Any] = {
        'available': False,
        'reason': None,
        'source': 'index_daily（与 index-returns 同源）',
        'as_of': None,
        'age_note': '近 1 年窗口内最高点与最新点位比较；不含分红再投',
        'drawdown_from_high_pct': None,
        'high_date': None,
        'high_close': None,
        'close': None,
        'days': 0,
    }
    if not series:
        block['reason'] = '暂无该指数日线点位序列'
        return block
    recent = series[-243:]
    closes = [c for _, c in recent]
    hi_idx = max(range(len(recent)), key=lambda i: recent[i][1])
    hi_date, hi_close = recent[hi_idx]
    last_date, last_close = recent[-1]
    block.update(
        {
            'available': True,
            'as_of': last_date.isoformat(),
            'drawdown_from_high_pct': round((last_close / hi_close - 1) * 100, 2) if hi_close > 0 else None,
            'high_date': hi_date.isoformat(),
            'high_close': round(hi_close, 4),
            'close': round(last_close, 4),
            'days': len(recent),
        }
    )
    return block


def _build(db: Session, code: str) -> Dict[str, Any]:
    from app.services.index import index_metrics

    pe = _pe_series(db, code)
    yield_series = load_cn_10y_series(db)
    erp = erp_signal(pe, yield_series)
    if not erp.get('available') and not yield_series:
        erp['source'] = f'{pe and SOURCE_SIGNALS or SOURCE_YIELD}'
    exchange = None
    entry = index_metrics._catalog_entry(db, code)
    if entry is not None:
        exchange = entry[1]
    daily = _index_daily(db, code, exchange)
    return {
        'index_code': code,
        'as_of': (daily[-1][0].isoformat() if daily else None),
        'disclaimer': DISCLAIMER,
        'erp': erp,
        'dca_backtest': dca_backtest(pe, daily),
        'drawdown_position': _drawdown_position(daily),
        'trend_position': build_trend_position(daily),
        'caveats': [
            'ERP 与定投回测都是历史分布的事实与假设，不构成投资建议',
            '均线偏离与区间动量只描述历史点位，不预测趋势、不构成买卖建议',
            '10Y 国债与 PE 基线为月频/日频对齐后的序列；点间隔不等于交易日',
        ],
    }


def build_index_signals(db: Session, symbol: str) -> Optional[Dict[str, Any]]:
    """单只指数的衍生信号（ERP / 定投回测 / 回撤位置）；名录未命中返回 None。"""
    from app.services.index import index_metrics

    entry = index_metrics._catalog_entry(db, symbol)
    if entry is None:
        return None
    code, _exchange = entry

    def _compute() -> Dict[str, Any]:
        try:
            return _build(db, code)
        except Exception as e:  # noqa: BLE001 - 单块失败不 500，按块降级
            logger.warning(f'指数衍生信号组装失败 code={code}: {e}')
            return {
                'index_code': code,
                'as_of': None,
                'disclaimer': DISCLAIMER,
                'erp': erp_signal([], []),
                'dca_backtest': dca_backtest([], []),
                'drawdown_position': _drawdown_position([]),
                'trend_position': build_trend_position([]),
                'caveats': ['信号组装失败，各块已按不可用降级'],
            }

    return _CACHE.get_or_set(f'signals:{code}', _compute, ttl=_SIGNALS_TTL_SECONDS)


__all__ = ['SOURCE_SIGNALS', 'build_index_signals']
