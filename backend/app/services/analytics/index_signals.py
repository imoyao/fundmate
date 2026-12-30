# -*- coding: utf-8 -*-
"""指数衍生信号（#1944 第 1、4 项）：ERP 股债性价比 + 估值分位定投回测。

两块都是**纯计算**：不查库、不抓数、不落库，输入是已取好的序列。

口径（改动前先读）：
1. **ERP = 1/PE − 10 年期中债国债收益率**（百分数表示）。PE 取乐咕月频基线
   （``index_valuation_baselines.pe_ttm``），国债取日频序列；**按月对齐**：
   每个 PE 采样日取「该日或之前最近一条」国债，不外推、不插值。
2. **ERP 分位**：当前 ERP 在近 5 年月频序列里的位置（``asc``，越高 = 股票相对
   债券越便宜）。方向与 ``index_percentile`` 同口径，样本 < 12 点不出分位。
3. **定投回测防未来函数**：每个定投日的估值分位**只用当时已公开的 PE 历史**
   （``pe_date <= 定投日``）；后面的点绝不参与前面的分位。
4. **档位倍数**：分位 < 30% → 2 倍、> 70% → 0.5 倍、其余 1 倍（假设，写进
   ``multiplier_rule`` 随值下发）；对比组是每月等额定投。
5. **只出事实，不出动作**：不给「现在该加仓 / 该止盈」这类指令性措辞
   （D112「客观参考，非投资建议」）。
6. **样本门槛**：月频点 < 12 不出 ERP 分位；定投可算月份 < 12 不出回测——
   小样本的「历史回测」是噪音，不是证据。
"""

from __future__ import annotations

from bisect import bisect_right
from datetime import date
from typing import Any, Dict, List, Optional, Sequence, Tuple

from app.services.index.index_percentile import MIN_BASELINE_POINTS, compute_percentile

DISCLAIMER = '客观参考，非投资建议'

SOURCE_ERP = 'index_valuation_baselines（乐咕月频 PE）/ 10Y 国债日频'
SOURCE_DCA = 'index_valuation_baselines（乐咕月频 PE）/ index_daily（阶段收益同源日线）'

#: ERP 分位的最少月频点数：与 ``index_percentile.MIN_BASELINE_POINTS`` 同口径（一年）。
MIN_ERP_POINTS = MIN_BASELINE_POINTS
#: 定投回测的最少期数（月）：不足一年不做「回测」。
MIN_DCA_MONTHS = 12
#: 每期基准定投额（元）：只影响金额量级，不影响两组对比结论。
DCA_BASE_AMOUNT = 1000.0
#: 分档阈值（%）：与再平衡客观参考的估值分位带同源（≥80 偏高 / <20 偏低）。
DCA_LOW_PERCENTILE = 30.0
DCA_HIGH_PERCENTILE = 70.0
#: 分档倍数（假设；随值下发，别在前端再写一份）。
DCA_MULTIPLIER_LOW = 2.0
DCA_MULTIPLIER_MID = 1.0
DCA_MULTIPLIER_HIGH = 0.5

_ERP_CAVEATS = [
    'ERP = 1/PE − 10 年期中债国债收益率；PE 为乐咕月频采样、国债取采样日当日或之前最近一条',
    '分位是「当前 ERP 在近 5 年月频样本里的位置」，不是收益预测，也不构成买卖建议',
    'PE 口径切换（如指数调样、口径修订）会让历史分位失真',
]

_DCA_CAVEATS = [
    '回测按「每月首个交易日定投固定金额」模拟，用指数日线收盘点位，不含申赎费、税费与现金管理收益',
    '档位倍数（分位 <30% → 2 倍 / >70% → 0.5 倍）是参数假设，不是最优参数；换阈值结论会变',
    '历史回测不代表未来收益；越细的分档在样本量小的时候越容易过拟合',
    '分位用「当时已公开的 PE 历史」算（扩展窗口），后面数据不参与前面分位',
]


def _block(
    *, available: bool, reason: Optional[str], source: str, as_of: Optional[str], age_note: str
) -> Dict[str, Any]:
    """统一块信封：每块都带这五个键，缺数目的一律 None（不补 0）。"""
    return {
        'available': available,
        'reason': reason,
        'source': source,
        'as_of': as_of,
        'age_note': age_note,
    }


# ── ERP：按月对齐的股债性价比 ────────────────────────────────────────────


def build_erp_series(
    pe_series: Sequence[Tuple[date, Optional[float]]],
    yield_series: Sequence[Tuple[date, Optional[float]]],
) -> List[Tuple[date, float]]:
    """把月频 PE 与日频 10Y 国债对齐成 ERP 序列（百分数表示）。

    对齐规则：每个 PE 采样日取「该日或之前最近一条」国债，取不到（早于国债序列
    起点）则该点跳过——不外推、不插值。
    """
    ys: List[Tuple[date, float]] = sorted(
        (d, float(y)) for d, y in (yield_series or []) if y is not None and float(y) > 0
    )
    if not ys:
        return []
    y_dates = [d for d, _ in ys]
    out: List[Tuple[date, float]] = []
    for d, pe in sorted((x for x in (pe_series or []) if x[1] is not None), key=lambda x: x[0]):
        pe_f = float(pe)
        if pe_f <= 0:
            continue
        idx = bisect_right(y_dates, d) - 1
        if idx < 0:
            continue
        out.append((d, round(100.0 / pe_f - ys[idx][1], 4)))
    return out


def erp_signal(
    pe_series: Sequence[Tuple[date, Optional[float]]],
    yield_series: Sequence[Tuple[date, Optional[float]]],
) -> Dict[str, Any]:
    """ERP 股债性价比 + 历史分位（纯函数）。样本不足返回 ``available=False``。

    ``pe_series`` 为月频 ``[(date, pe_ttm)]``、``yield_series`` 为日频
    ``[(date, 10Y 收益率 %)]``；两者都按日期升序（函数内部再排一次）。
    """
    series = build_erp_series(pe_series, yield_series)
    block = _block(
        available=False,
        reason=None,
        source=SOURCE_ERP,
        as_of=None,
        age_note='ERP 为月频对齐序列；分位在近 5 年月频样本里现算',
    )
    block.update(
        {
            'erp_pct': None,
            'percentile': None,
            'sample_points': len(series),
            'percentile_metric': 'ERP（1/PE − 10Y 国债）近 5 年月频分位',
            'caveats': list(_ERP_CAVEATS),
        }
    )
    if not pe_series:
        block['reason'] = '该指数暂无乐咕月频 PE 基线（基线仅覆盖 9 个宽基）'
        return block
    if not yield_series:
        block['reason'] = '暂缺 10 年期国债收益率序列'
        return block
    if len(series) < MIN_ERP_POINTS:
        block['reason'] = f'月频对齐样本不足（{len(series)} < {MIN_ERP_POINTS}），不出 ERP 分位'
        return block

    values = [v for _, v in series]
    current = values[-1]
    block.update(
        {
            'available': True,
            'reason': None,
            'as_of': series[-1][0].isoformat(),
            'erp_pct': round(current, 2),
            'percentile': compute_percentile(current, values, direction='asc'),
        }
    )
    return block


# ── 定投回测：估值分位档位倍数 vs 每月定额 ────────────────────────────────


def monthly_first_trading_days(price_series: Sequence[Tuple[date, float]]) -> List[Tuple[date, float]]:
    """每个自然月的首个交易日 ``[(date, close)]``（日线已升序）。"""
    seen = set()
    out: List[Tuple[date, float]] = []
    for d, close in sorted(price_series, key=lambda x: x[0]):
        key = (d.year, d.month)
        if key in seen:
            continue
        seen.add(key)
        out.append((d, float(close)))
    return out


def dca_multiplier(percentile: Optional[float]) -> Optional[float]:
    """估值分位 → 当期定投倍数；分位不可算（None）返回 None。"""
    if percentile is None:
        return None
    if percentile < DCA_LOW_PERCENTILE:
        return DCA_MULTIPLIER_LOW
    if percentile > DCA_HIGH_PERCENTILE:
        return DCA_MULTIPLIER_HIGH
    return DCA_MULTIPLIER_MID


def _month_rows(
    pe_series: Sequence[Tuple[date, float]], price_series: Sequence[Tuple[date, float]]
) -> List[Dict[str, Any]]:
    """每个月度定投日的分位（只用该日及之前的 PE 历史：扩展窗口，防未来函数）。"""
    pe = sorted(pe_series, key=lambda x: x[0])
    rows: List[Dict[str, Any]] = []
    for d, close in monthly_first_trading_days(price_series):
        hist = [float(v) for pd_, v in pe if pd_ <= d]
        pct = compute_percentile(hist[-1], hist, direction='asc') if len(hist) >= MIN_ERP_POINTS else None
        rows.append({'date': d, 'close': close, 'percentile': pct})
    return rows


def _simulate(rows: Sequence[Dict[str, Any]], tiered: bool) -> Dict[str, Any]:
    """按给定月份逐期买入：returns ``{invested, shares, final_value, return_pct}``。"""
    invested = 0.0
    shares = 0.0
    for row in rows:
        multiplier = dca_multiplier(row['percentile']) if tiered else 1.0
        amount = DCA_BASE_AMOUNT * (multiplier or 0.0)
        if amount <= 0 or row['close'] <= 0:
            continue
        invested += amount
        shares += amount / row['close']
    final_value = shares * rows[-1]['close'] if rows else 0.0
    return {
        'invested': round(invested, 2),
        'final_value': round(final_value, 2),
        'return_pct': round((final_value / invested - 1) * 100, 2) if invested > 0 else None,
    }


def dca_backtest(
    pe_series: Sequence[Tuple[date, Optional[float]]],
    price_series: Sequence[Tuple[date, float]],
) -> Dict[str, Any]:
    """估值分位档位定投 vs 每月等额定投（纯函数）。

    两组同起同止：起点 = 第一个「分位可算」（PE 历史 ≥ 12 点）的月份，
    终点 = 日线最新月。可算期数 < 12 则整块不可用（小样本不回测）。
    """
    block = _block(
        available=False,
        reason=None,
        source=SOURCE_DCA,
        as_of=None,
        age_note='定投日 = 每月首个交易日；收益按指数收盘点位（不含费用）',
    )
    block.update(
        {
            'months': 0,
            'start_date': None,
            'end_date': None,
            'flat': None,
            'tiered': None,
            'multiplier_rule': {
                'low_percentile': DCA_LOW_PERCENTILE,
                'high_percentile': DCA_HIGH_PERCENTILE,
                'low': DCA_MULTIPLIER_LOW,
                'mid': DCA_MULTIPLIER_MID,
                'high': DCA_MULTIPLIER_HIGH,
                'base_amount': DCA_BASE_AMOUNT,
            },
            'caveats': list(_DCA_CAVEATS),
        }
    )
    pe = [(d, float(v)) for d, v in (pe_series or []) if v is not None and float(v) > 0]
    px = [(d, float(v)) for d, v in (price_series or []) if v is not None and float(v) > 0]
    if not px:
        block['reason'] = '暂无该指数日线点位序列，无法模拟定投'
        return block
    if len(pe) < MIN_ERP_POINTS:
        block['reason'] = '估值历史不足（月频 PE < 12 点），分位不可算，无法分档'
        return block

    rows = _month_rows(pe, px)
    start = next((i for i, r in enumerate(rows) if r['percentile'] is not None), None)
    if start is None:
        block['reason'] = '没有可分档的定投月份（PE 历史与日线区间无重叠）'
        return block
    picked = rows[start:]
    if len(picked) < MIN_DCA_MONTHS:
        block['reason'] = f'可分档定投期数不足（{len(picked)} < {MIN_DCA_MONTHS} 个月）'
        return block

    block.update(
        {
            'available': True,
            'reason': None,
            'as_of': picked[-1]['date'].isoformat(),
            'months': len(picked),
            'start_date': picked[0]['date'].isoformat(),
            'end_date': picked[-1]['date'].isoformat(),
            'flat': _simulate(picked, tiered=False),
            'tiered': _simulate(picked, tiered=True),
        }
    )
    return block


__all__ = [
    'DISCLAIMER',
    'DCA_BASE_AMOUNT',
    'DCA_HIGH_PERCENTILE',
    'DCA_LOW_PERCENTILE',
    'DCA_MULTIPLIER_HIGH',
    'DCA_MULTIPLIER_LOW',
    'DCA_MULTIPLIER_MID',
    'MIN_DCA_MONTHS',
    'MIN_ERP_POINTS',
    'build_erp_series',
    'dca_backtest',
    'dca_multiplier',
    'erp_signal',
    'monthly_first_trading_days',
]
