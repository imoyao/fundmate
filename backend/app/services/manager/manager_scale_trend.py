# -*- coding: utf-8 -*-
"""规模稀释 × 资金流双轴序列（S5，2026-12-23）。

回答两个具体问题（对应原始 HTML 里的 D / E 两块）：

- **规模稀释**：滚动 52 周 α 与季末净资产是否同步走低？规模变大后超额有没有被摊薄？
- **资金流负反馈**：季内净申购/赎回占**上期末份额**多少？高位涌入后是否伴随持续赎回？

## α 口径只有一个

滚动 α 直接调用 `manager_attribution.factor_regression`，窗口为截至报告期（含）
最近 `ROLLING_ALPHA_DAYS` 个共同交易日，**与「因子暴露」块的年化 α 同源**。
前端若自己拿净值减指数画一条「α 曲线」，就是第二份口径，必然与上面的 α 徽标对不上。

## 独立降级

季频规模数据与日频因子腿是两条独立链路：因子腿缺失时仍给规模与申赎点，
`rolling_alpha_annual` 留 `None` 并写明原因；规模未采集时整块 `available=False`。
"""

from bisect import bisect_right
from datetime import date
from typing import Any, Dict, List, Mapping, Optional

from sqlalchemy.orm import Session

from app.services.manager.manager_attribution import factor_regression
from app.services.manager.manager_scale import SCALE_HISTORY_MISSING_REASON, load_scale_history

#: 滚动窗口：约 52 周的交易日数（与 `TRADING_DAYS_PER_YEAR` 同口径）
ROLLING_ALPHA_DAYS = 252
#: 少于这么多共同交易日不出滚动 α（回归自由度不够）
MIN_ROLLING_DAYS = 200
#: 一次最多展示多少期（季频 24 期 = 6 年，足够看完整轮规模周期）
MAX_POINTS = 24


def rolling_alpha_series(
    fund_returns: Mapping[date, float],
    legs: Mapping[str, Mapping[date, float]],
    report_dates: List[date],
    window_days: int = ROLLING_ALPHA_DAYS,
    min_days: int = MIN_ROLLING_DAYS,
) -> Dict[date, float]:
    """按报告期给出「截至该期最近 `window_days` 个交易日」的年化 α（百分数）。

    取基金 + 全部因子腿的**共同交易日**升序排列；对每个报告期取 `bisect_right - 1`
    作为窗口终点（报告期当天往往非交易日，取之前最近一个交易日），窗口不足
    `min_days` 就不出点——不用更少天数硬凑，否则早期几个点的噪声会被当成「规模小时
    α 很高」的衰减证据。
    """
    needed = ('market', 'size', 'style')
    if not all(legs.get(k) for k in needed):
        return {}
    dates = sorted(set(fund_returns).intersection(*(set(legs[k]) for k in needed)))
    if len(dates) < min_days:
        return {}

    out: Dict[date, float] = {}
    for rd in sorted(set(report_dates)):
        end = bisect_right(dates, rd) - 1
        if end < 0:
            continue
        window = dates[max(0, end - window_days + 1) : end + 1]
        if len(window) < min_days:
            continue
        sub_fund = {d: fund_returns[d] for d in window}
        sub_legs = {k: {d: legs[k][d] for d in window} for k in needed}
        reg = factor_regression(sub_fund, sub_legs, min_days=min_days)
        if reg.alpha_annual is not None:
            out[rd] = round(reg.alpha_annual * 100.0, 2)
    return out


def build_scale_trend(
    db: Session,
    subject: Optional[str],
    fund_returns: Mapping[date, float],
    legs: Mapping[str, Mapping[date, float]],
) -> Dict[str, Any]:
    """组装双轴序列（按报告期升序，便于前端直接画折线/柱）。"""
    if not subject:
        return {'available': False, 'reason': '无可分析的在管基金'}
    points = load_scale_history(db, subject, limit=MAX_POINTS)
    if not points:
        return {
            'available': False,
            'reason': SCALE_HISTORY_MISSING_REASON,
        }
    asc = list(reversed(points))  # load_scale_history 降序 → 绘图需要升序
    alphas = rolling_alpha_series(fund_returns, legs, [p.report_date for p in asc])

    rows: List[Dict[str, Any]] = []
    for i, p in enumerate(asc):
        prev_shares = asc[i - 1].total_shares if i > 0 else None
        net_flow = (
            p.subscribe_shares - p.redeem_shares
            if p.subscribe_shares is not None and p.redeem_shares is not None
            else None
        )
        net_flow_pct = (
            net_flow / prev_shares * 100.0 if net_flow is not None and prev_shares and prev_shares > 0 else None
        )
        rows.append(
            {
                'report_date': p.report_date.isoformat(),
                'net_assets': None if p.net_assets is None else round(p.net_assets, 4),
                'total_shares': None if p.total_shares is None else round(p.total_shares, 4),
                'net_flow_shares': None if net_flow is None else round(net_flow, 4),
                'net_flow_pct': None if net_flow_pct is None else round(net_flow_pct, 2),
                'rolling_alpha_annual': alphas.get(p.report_date),
            }
        )

    return {
        'available': True,
        'points': rows,
        'alpha_available': bool(alphas),
        'reason': None if alphas else '风格参照数据不足或窗口太短，滚动 α 未计算（规模与申赎照常展示）',
        'basis': (
            '规模=季报期末净资产（亿元）；滚动 α=截至报告期最近 252 个交易日三因子回归年化截距；'
            '净流入=期间申购−赎回，分母为上期末总份额'
        ),
    }


__all__ = ['ROLLING_ALPHA_DAYS', 'MIN_ROLLING_DAYS', 'MAX_POINTS', 'rolling_alpha_series', 'build_scale_trend']
