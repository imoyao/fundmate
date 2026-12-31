# -*- coding: utf-8 -*-
"""组合级风险三件套的取数层：日序列来自收益日历（与 TWR / 基准对比同源）。

计算全在 ``services/analytics/portfolio_risk.py``（纯函数，便于单测）；本模块只负责
「按三级作用域取近 1 年逐日序列 → 交给纯函数 → 组信封」。

## 为什么要多取 10 天

``pnl_calendar`` 每天的行只给 ``daily_pnl`` / ``net_worth``，日收益因子需要**前一天**
净资产做分母。窗口首日没有前一日 ⇒ 若只从窗口首日起取，首日会被跳过、样本少一天。
故从「窗口首日往前 10 个自然日」起取，算完再裁回窗口内——与
``benchmark_comparison`` 给基准前扩 30 天同因。
"""

from __future__ import annotations

import datetime as dt
from typing import Any, Dict, List, Optional

from loguru import logger
from sqlalchemy.orm import Session

from app.core.time_utils import today_shanghai
from app.services.analytics.portfolio_risk import WINDOW_DAYS, compute_portfolio_risk
from app.services.common.scope import resolve_scope_label
from app.services.pnl.pnl_calendar import build_daily_pnl_series

DISCLAIMER = '客观参考，非投资建议'
SOURCE_RISK = 'pnl_calendar（逐日盈亏 / 净资产）'

#: 序列前扩天数：拿到窗口首日的前一天当分母（见模块 docstring）。
_LOOKBACK_DAYS = 10


def _block(
    *,
    available: bool,
    reason: Optional[str],
    as_of: Optional[str],
    age_note: Optional[str],
    **payload: Any,
) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        'available': available,
        'reason': reason,
        'source': SOURCE_RISK,
        'as_of': as_of,
        'age_note': age_note,
    }
    out.update(payload)
    return out


def _window_days(days: List[Dict[str, Any]], start: dt.date) -> List[Dict[str, Any]]:
    """只保留窗口内的日行（前扩那几天只用于算首日分母）。"""
    out = []
    for day in days:
        raw = day.get('date')
        if isinstance(raw, str):
            try:
                if dt.date.fromisoformat(raw) < start:
                    continue
            except ValueError:
                continue
        out.append(day)
    return out


def build_portfolio_risk(
    db: Session,
    family_id: int = 1,
    *,
    ledger_id: Optional[int] = None,
    portfolio_id: Optional[int] = None,
    today: Optional[dt.date] = None,
) -> Dict[str, Any]:
    """组合级风险（家庭 / 账户 / 组合三级，近 1 年窗口）。

    Returns：
        ``available`` 为假时（无持仓 / 样本不足）指标全为 ``None`` + ``reason``；
        缺数据从不补 0。
    """
    end = today or today_shanghai()
    start = end - dt.timedelta(days=WINDOW_DAYS)
    result: Dict[str, Any] = {
        'as_of': end.isoformat(),
        'scope': resolve_scope_label(ledger_id, portfolio_id),
        'disclaimer': DISCLAIMER,
        'degraded': False,
        'window_days': WINDOW_DAYS,
        'window_start': start.isoformat(),
        'window_end': end.isoformat(),
    }
    try:
        payload = build_daily_pnl_series(
            db,
            family_id=family_id,
            start_date=(start - dt.timedelta(days=_LOOKBACK_DAYS)).isoformat(),
            end_date=end.isoformat(),
            ledger_id=ledger_id,
            portfolio_id=portfolio_id,
        )
    except ValueError:
        raise
    except Exception as exc:  # noqa: BLE001 - 展示接口失败不应整体 500
        logger.warning(f'组合风险：收益日历取数失败（降级为空）: {exc}')
        result['degraded'] = True
        result.update(
            _block(
                available=False,
                reason='持仓收益序列取数失败，暂时算不出组合风险指标',
                as_of=end.isoformat(),
                age_note=None,
                annual_volatility=None,
                sharpe=None,
                var_95=None,
                var_95_yuan=None,
                annual_return=None,
                max_drawdown_pct=None,
                sample_returns=0,
                risk_free_rate_pct=None,
                caveats=[],
            )
        )
        return result

    days = _window_days(payload.get('days') or [], start)
    metrics = compute_portfolio_risk(days)
    available = metrics['annual_volatility'] is not None
    result.update(
        _block(
            available=available,
            reason=metrics['insufficient_reason'],
            as_of=metrics['as_of'] or end.isoformat(),
            age_note='日收益因子 = 当日盈亏 / 前一日净资产（与 TWR / 收益日历同源）；年化波动率 ×√252，年化收益按 365 天',
            annual_volatility=metrics['annual_volatility'],
            sharpe=metrics['sharpe'],
            var_95=metrics['var_95'],
            var_95_yuan=metrics['var_95_yuan'],
            annual_return=metrics['annual_return'],
            max_drawdown_pct=metrics['max_drawdown_pct'],
            sample_returns=metrics['sample_returns'],
            risk_free_rate_pct=metrics['risk_free_rate_pct'],
            caveats=metrics['caveats'],
        )
    )
    return result


__all__ = ['DISCLAIMER', 'SOURCE_RISK', 'build_portfolio_risk']
