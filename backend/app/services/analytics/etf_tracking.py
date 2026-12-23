# -*- coding: utf-8 -*-
"""ETF 跟踪偏离三层拆解（#1944 第 2 项）：费率拖累 / 残差 / 折溢价扰动。

回答一句话：**ETF 与它跟踪的指数差多少，这差在哪一层**。

三层是**可加**的（改动前先读，别把口径弄散）：

    场内价偏离 = 净值偏离 + 折溢价扰动
    净值偏离   = 费率拖累 + 残差

- **场内价偏离** = ETF 场内价区间收益 − 指数区间收益；
- **净值偏离** = ETF 净值区间收益 − 指数区间收益（净值已扣管理费/托管费）；
- **费率拖累** = −年化运作费率 × 区间年数（负号：费率是收益的减项）；
- **残差** = 净值偏离 − 费率拖累（现金留存、调仓摩擦、分红税、**成分股股息**都在这里：
  指数是价格指数不含分红，ETF 净值含分红再投 ⇒ 这一层通常为正，量级 ≈ 股息率）；
- **折溢价扰动** = 场内价偏离 − 净值偏离（场内价相对净值的噪声，不是跟踪误差）。

口径纪律：
1. **共同交易日**：三条序列取日期交集后计算（不外推、不插值、不拿月度点凑）；
2. **同期同窗**：三组收益都在同一个 ``[start, end]`` 上算，禁止各算各的窗口；
3. **样本门槛 60 个共同交易日**：低于它不出数（三个月样本的「年化费率拖累」是伪精度）；
4. **费率缺项 → 费率拖累 null 且残差 null**（不补 0；「残差 = 偏离」会把费率混进残差）；
5. **不预测、不给买卖建议**：只给三层数字与 caveats。
"""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Optional, Sequence, Tuple

DISCLAIMER = '客观参考，非投资建议'

SOURCE_TRACKING = 'ETF 净值（日增长率复利）/ 指数日线 / ETF 场内收盘价 / etf_fee_rates'

#: 共同交易日下限（约一季度）：低于它不出三层拆解。
MIN_COMMON_DAYS = 60

#: 一年自然日（把年化费率折算到区间）。
DAYS_PER_YEAR = 365.0

_CAVEATS = [
    '三层可加：场内价偏离 = 费率拖累 + 残差 + 折溢价扰动；残差含现金留存、调仓摩擦、分红税与口径差',
    '指数是价格指数（不含分红）、ETF 净值含分红再投 ⇒ 残差里含成分股股息（实测 510300 近 1 年残差 +2.7pp  ≈ 沪深300 股息率）',
    '场内价用含分红再投的前复权价，净值用日增长率复利；两者口径不同只影响「折溢价扰动」这一层',
    '费率拖累 = −年化运作费率 × 区间年数；费率每年可能调整，用的是快照值',
    '折溢价扰动不是跟踪误差：它含场内价格波动与折溢价摆动',
]


def _common_dates(*series: Sequence[Tuple[date, float]]) -> List[date]:
    """多条序列的日期交集（升序）。"""
    if not series:
        return []
    sets = [{d for d, v in s if v is not None} for s in series]
    if any(not s for s in sets):
        return []
    common = set.intersection(*sets)
    return sorted(common)


def _value_on(points: Sequence[Tuple[date, float]]) -> Dict[date, float]:
    return {d: float(v) for d, v in points if v is not None}


def _period_return(points: Sequence[Tuple[date, float]], start: date, end: date) -> Optional[float]:
    """区间收益（%）：``end / start − 1``；起点非正或缺失返回 None。"""
    m = _value_on(points)
    if start not in m or end not in m or m[start] <= 0:
        return None
    return round((m[end] / m[start] - 1) * 100, 4)


def tracking_decomposition(
    etf_nav_points: Sequence[Tuple[date, float]],
    index_points: Sequence[Tuple[date, float]],
    etf_price_points: Optional[Sequence[Tuple[date, float]]] = None,
    annual_fee_pct: Optional[float] = None,
) -> Dict[str, Any]:
    """ETF 跟踪偏离三层拆解（纯函数）。

    Args:
        etf_nav_points: ETF 净值点位（日增长率复利构造，升序）。
        index_points: 指数收盘点位（升序）。
        etf_price_points: ETF 场内收盘价（前复权，升序）；``None`` 时折溢价扰动为 null。
        annual_fee_pct: 年化运作费率（管理费 + 托管费，%）; ``None`` 时费率拖累与残差为 null。

    Returns:
        信封 + ``total_deviation_pp / nav_deviation_pp / fee_drag_pp / residual_pp /
        premium_noise_pp / days / start_date / end_date / caveats``。
    """
    envelope: Dict[str, Any] = {
        'available': False,
        'reason': None,
        'source': SOURCE_TRACKING,
        'as_of': None,
        'age_note': '共同交易日区间收益；费率取最近一次同步快照',
        'total_deviation_pp': None,
        'nav_deviation_pp': None,
        'fee_drag_pp': None,
        'residual_pp': None,
        'premium_noise_pp': None,
        'days': 0,
        'start_date': None,
        'end_date': None,
        'caveats': list(_CAVEATS),
    }
    core = _common_dates(etf_nav_points, index_points)
    if len(core) < MIN_COMMON_DAYS:
        envelope['reason'] = f'ETF 净值与指数日线的共同交易日不足（{len(core)} < {MIN_COMMON_DAYS}）'
        return envelope

    start, end = core[0], core[-1]
    span_days = max((end - start).days, 1)
    nav_ret = _period_return(etf_nav_points, start, end)
    idx_ret = _period_return(index_points, start, end)
    if nav_ret is None or idx_ret is None:
        envelope['reason'] = '序列端点缺值，无法计算区间收益'
        return envelope
    nav_deviation = nav_ret - idx_ret

    fee_drag: Optional[float] = None
    residual: Optional[float] = None
    if annual_fee_pct is not None and annual_fee_pct >= 0:
        fee_drag = round(-annual_fee_pct * span_days / DAYS_PER_YEAR, 2)
        residual = round(nav_deviation - fee_drag, 2)

    premium_noise: Optional[float] = None
    total_dev: Optional[float] = None
    if etf_price_points:
        price_ret = _period_return(etf_price_points, start, end)
        if price_ret is not None:
            # 折溢价扰动 = 场内价偏离 − 净值偏离；场内价偏离 = 净值偏离 + 折溢价扰动
            premium_noise = round(price_ret - nav_ret, 2)
            total_dev = round(price_ret - idx_ret, 2)

    envelope.update(
        {
            'available': True,
            'as_of': end.isoformat(),
            'total_deviation_pp': total_dev,
            'nav_deviation_pp': round(nav_deviation, 2),
            'fee_drag_pp': fee_drag,
            'residual_pp': residual,
            'premium_noise_pp': premium_noise,
            'days': span_days,
            'start_date': start.isoformat(),
            'end_date': end.isoformat(),
        }
    )
    if fee_drag is None:
        envelope['reason'] = '管理费/托管费缺项，费率拖累与残差无法拆解（不给近似）'
    return envelope


def premium_rate(price: Optional[float], nav: Optional[float]) -> Optional[float]:
    """折溢价率（%）：``场内价 / 净值 − 1``；任一缺失或非正返回 None。"""
    if price is None or nav is None:
        return None
    if price <= 0 or nav <= 0:
        return None
    return round((price / nav - 1) * 100, 2)


def nav_points_from_growth(rows: Sequence[Tuple[date, Optional[float]]]) -> List[Tuple[date, float]]:
    """``[(date, 日增长率%)]`` → 净值点位序列（复利累乘，起点 1.0）。

    为什么用日增长率而不是单位净值：单位净值遇分红除息跳空（把分红算成亏损），
    日增长率已含分红再投口径（``fund_etf_fund_info_em`` 实测单位净值与累计净值
    彼此对不上，只有日增长率自洽）。缺失 / 非数值的行跳过。
    """
    out: List[Tuple[date, float]] = []
    value = 1.0
    for d, growth in sorted(rows, key=lambda x: x[0]):
        if growth is None:
            continue
        value *= 1.0 + float(growth) / 100.0
        if value <= 0:
            continue
        out.append((d, round(value, 6)))
    return out


def feeder_cost_gap(feeder_annual_fee_pct: Optional[float], etf_annual_fee_pct: Optional[float]) -> Dict[str, Any]:
    """联接基金 vs 场内 ETF 的**年化费率差**（pp）。

    只出费率差这一项事实：联接基金多出的销售服务费 / 管理费差要用户自己看得见。
    现金留存（联接基金须留 5% 备付）造成的拖累**不做估算**，写进 caveats——
    那要拿指数收益去乘，属近似，不是事实。
    """
    envelope: Dict[str, Any] = {
        'available': False,
        'reason': None,
        'source': 'fee_ratios（联接）/ etf_fee_rates（ETF）',
        'as_of': None,
        'age_note': '年化费率快照；联接基金含销售服务费，ETF 只含管理费+托管费',
        'feeder_annual_fee_pct': feeder_annual_fee_pct,
        'etf_annual_fee_pct': etf_annual_fee_pct,
        'fee_gap_pp': None,
        'caveats': [
            '只比年化费率：联接基金须留不低于 5% 的现金/债券备付，这部分拖累未估算（要拿指数收益乘，属近似）',
            'A/C 份额的销售服务费不同：C 类多销售服务费、A 类有申购费，此处取快照里的年化费率',
        ],
    }
    if feeder_annual_fee_pct is None or etf_annual_fee_pct is None:
        envelope['reason'] = '联接基金或 ETF 的年化费率缺项，无法比较'
        return envelope
    envelope.update(
        {
            'available': True,
            'fee_gap_pp': round(feeder_annual_fee_pct - etf_annual_fee_pct, 4),
        }
    )
    return envelope


__all__ = [
    'DISCLAIMER',
    'MIN_COMMON_DAYS',
    'feeder_cost_gap',
    'nav_points_from_growth',
    'premium_rate',
    'tracking_decomposition',
]
