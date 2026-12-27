# -*- coding: utf-8 -*-
"""三因子回归与风格象限（经理深度分析 · 纯函数，无 IO）。

回答两个问题，也是「值得跟踪 / 观察 / 暂不跟踪」这套结论的两条主判据：

1. **这笔超额靠什么赚的**（:func:`factor_regression`）：把基金日收益对
   「市场 + 小盘 + 成长价值」三条腿回归，截距（α）就是风格解释不掉的那部分。
2. **他什么时候会失灵**（:func:`quadrant_matrix`）：按月把市场切成四象限，
   看基金在每个象限里的月均超额与胜率——这是唯一能给出「可预期」答案的版面。

## 三条腿怎么构造（:func:`build_factor_legs`）

=================  ==================================  ==========================
腿                 构造                                默认指数
=================  ==================================  ==========================
市场 `market`      直接取基准日收益                     `885001` 偏股混合型基金指数
小盘 `size`        小盘指数 − 市场                     `8841431` 万得微盘股
成长价值 `style`    成长 − 价值 − **股息漂移校正**       `399372` 大盘成长 vs `399373` 大盘价值
=================  ==================================  ==========================

风格腿刻意用**大盘**成长/价值（`399372/399373`）而非全市场口径（`399370/399371`）：
全市场成长指数里混着小盘成长股，与 `size` 腿天然共线，回归时两个系数互相抢解释力，
拆出来的 α 就不干净。市值中性的一对才能把「风格」与「市值」分开。

## 股息漂移校正（`STYLE_DIV_DRIFT_ANNUAL`）

我们存的是**价格指数**（未计股息）。价值腿股息约 4~5%、成长腿约 0.5%，
故「价格成长 − 价格价值」长期**偏成长**约 4 个百分点/年。不校正的话风格腿的均值
带一个已知正偏，α 会被系统性压低（压低幅度 = β_style × 漂移）。

校正是**一个固定常数**，不建表：这是估算量级、不是逐日精确值（`data-strategy.md` §5
「不存是默认选项」）。**超过一年须复核**——股息率会变，且这个数直接进截距。
"""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from typing import Dict, List, Mapping, Optional, Tuple

import numpy as np

FACTOR_MARKET = 'market'
FACTOR_SIZE = 'size'
FACTOR_STYLE = 'style'
FACTOR_ORDER: Tuple[str, ...] = (FACTOR_MARKET, FACTOR_SIZE, FACTOR_STYLE)

#: 年化交易日数（与 `fund_risk_metrics` 的 252 口径不同：此处只做 α 年化，见 `alpha_annual`）
TRADING_DAYS_PER_YEAR = 244
#: 风格腿股息漂移（年化，正数表示「价格价差偏成长」）。2026-12-23 标定，超一年须复核。
STYLE_DIV_DRIFT_ANNUAL = 0.04
#: α 显著性判据（两参数 t 检验，双侧 5% 的常用近似）
ALPHA_T_SIGNIFICANT = 2.0
#: 回归样本不足此天数则标注（结论不可用，但数值照给）
MIN_REGRESSION_DAYS = 250

BASIS_REGRESSION = '按日收益拟合三类因素（比较基准涨跌、小盘风格、成长价值风格）'


@dataclass(frozen=True)
class FactorRegression:
    """三因子回归结果。`alpha_*` 为 `None` 表示样本不足或退化，不是 0。"""

    alpha_daily: Optional[float] = None
    alpha_annual: Optional[float] = None
    #: 截距的 t 值；>= 2 才说「显著」（判据见 `ALPHA_T_SIGNIFICANT`）
    alpha_t: Optional[float] = None
    betas: Dict[str, float] = field(default_factory=dict)
    t_stats: Dict[str, float] = field(default_factory=dict)
    r2: Optional[float] = None
    n: int = 0
    sample_short: bool = False
    basis: str = BASIS_REGRESSION

    @property
    def significant(self) -> bool:
        """α 是否显著为正。**「显著」与「为正」是两个条件，缺一不能说值得跟踪。**"""
        return self.alpha_t is not None and self.alpha_t >= ALPHA_T_SIGNIFICANT and (self.alpha_annual or 0) > 0


def _ols(y: np.ndarray, x: np.ndarray) -> Tuple[np.ndarray, np.ndarray, Optional[float]]:
    """最小二乘：返回 `(系数, 系数标准误, R²)`。`x` 已含常数列。

    用 `lstsq` 而不是正规方程求逆：因子之间可能近似共线（小盘与成长价值在极端行情里
    相关性会飙高），正规方程会放大病态；`lstsq` 走 SVD，退化时给最小范数解而不是崩。
    """
    coef, *_ = np.linalg.lstsq(x, y, rcond=None)
    resid = y - x @ coef
    n, k = x.shape
    dof = n - k
    if dof <= 0:
        return coef, np.full(k, np.nan), None
    sigma2 = float(resid @ resid) / dof
    xtx_inv = np.linalg.pinv(x.T @ x)
    se = np.sqrt(np.maximum(np.diag(xtx_inv) * sigma2, 0.0))
    ss_tot = float(((y - y.mean()) ** 2).sum())
    r2 = None if ss_tot <= 0 else 1.0 - float(resid @ resid) / ss_tot
    return coef, se, r2


def factor_regression(
    fund_returns: Mapping[date, float],
    factors: Mapping[str, Mapping[date, float]],
    min_days: int = MIN_REGRESSION_DAYS,
) -> FactorRegression:
    """对基金日收益做三因子回归，α 即「风格解释不掉的超额」。

    取**四者共同交易日**（基金 + 全部因子）做内连接：缺任何一条腿的日期都不能进样本，
    否则各行的解释变量含义不一致。
    """
    keys = [k for k in FACTOR_ORDER if k in factors]
    if not keys:
        return FactorRegression()

    dates = sorted(set(fund_returns).intersection(*(set(factors[k]) for k in keys)))
    n = len(dates)
    if n < len(keys) + 3:  # 自由度不够，回归无意义
        return FactorRegression(n=n, sample_short=True)

    y = np.array([fund_returns[d] for d in dates], dtype=float)
    cols = [np.ones(n, dtype=float)]  # 截距
    cols += [np.array([factors[k][d] for d in dates], dtype=float) for k in keys]
    x = np.column_stack(cols)

    coef, se, r2 = _ols(y, x)
    alpha_daily = float(coef[0])
    alpha_t = None
    if se[0] > 0 and np.isfinite(se[0]):
        alpha_t = float(alpha_daily / se[0])

    betas: Dict[str, float] = {}
    t_stats: Dict[str, float] = {}
    for i, k in enumerate(keys, start=1):
        betas[k] = float(coef[i])
        if se[i] > 0 and np.isfinite(se[i]):
            t_stats[k] = float(coef[i] / se[i])

    return FactorRegression(
        alpha_daily=alpha_daily,
        # 日 α 年化用单利（(1+a)^244−1 在 |a|<1% 时与 a×244 差不到 1 个基点，
        # 但复利在极端值上会放大——这里要的是量级，不是精确值）
        alpha_annual=alpha_daily * TRADING_DAYS_PER_YEAR,
        alpha_t=alpha_t,
        betas=betas,
        t_stats=t_stats,
        r2=r2,
        n=n,
        sample_short=n < min_days,
    )


def build_factor_legs(
    market: Mapping[date, float],
    growth: Mapping[date, float],
    value: Mapping[date, float],
    small: Mapping[date, float],
    style_div_drift_annual: float = STYLE_DIV_DRIFT_ANNUAL,
) -> Dict[str, Dict[date, float]]:
    """由四条指数日收益构造三条因子腿。

    `size` 与 `style` 都是**价差腿**（相对市场/相对价值），这样回归截距的含义才是
    「扣除市场 β 与风格暴露后的超额」，而不是「相对某指数的超额」。
    """
    drift_daily = style_div_drift_annual / TRADING_DAYS_PER_YEAR

    size_leg: Dict[date, float] = {}
    for d, r in small.items():
        base = market.get(d)
        if base is None:
            continue
        size_leg[d] = r - base

    style_leg: Dict[date, float] = {}
    for d, g in growth.items():
        v = value.get(d)
        if v is None:
            continue
        style_leg[d] = g - v - drift_daily

    market_leg = {d: r for d, r in market.items() if d in size_leg or d in style_leg}
    return {
        FACTOR_MARKET: market_leg,
        FACTOR_SIZE: size_leg,
        FACTOR_STYLE: style_leg,
    }


# ── 风格象限 ──

QUADRANT_GROWTH_SMALL = 'growth_small'
QUADRANT_GROWTH_LARGE = 'growth_large'
QUADRANT_VALUE_SMALL = 'value_small'
QUADRANT_VALUE_LARGE = 'value_large'
QUADRANT_ORDER: Tuple[str, ...] = (
    QUADRANT_GROWTH_SMALL,
    QUADRANT_GROWTH_LARGE,
    QUADRANT_VALUE_SMALL,
    QUADRANT_VALUE_LARGE,
)
QUADRANT_LABELS: Mapping[str, str] = {
    QUADRANT_GROWTH_SMALL: '成长 + 小盘',
    QUADRANT_GROWTH_LARGE: '成长 + 大盘',
    QUADRANT_VALUE_SMALL: '价值 + 小盘',
    QUADRANT_VALUE_LARGE: '价值 + 大盘',
}


# ── 贝叶斯收缩：α 的敏感性区间（#4042）──
#
# 为什么**只给区间、不给单点**：先验（「主动基金的年化 α 大概在 0 附近，标准差 5%」）
# 是人为设定，不是数据。把收缩后的单点写进结论，等于让这个拍脑袋的 5% 直接决定档位，
# 违反「每条结论都能回溯到判据」（#4011 的结论层口径）。区间的作用是回答另一个问题：
# **「这点 α 有多少可能是运气」**——它不进结论的 `satisfied` 计数。
ALPHA_PRIOR_MEAN_ANNUAL = 0.0
#: 先验标准差（年化 5%）：主动权益基金 α 的经验离散度量级。2026-12-24 标定，超一年须复核。
ALPHA_PRIOR_SD_ANNUAL = 0.05
#: 区间宽度：95%（正态近似）
SHRINKAGE_Z = 1.96
BASIS_SHRINKAGE = (
    '按保守假设（长期平均超额接近 0）折算后的 95% 超额参考区间，用来看超额里有多少可能是运气；不参与结论档位'
)


@dataclass(frozen=True)
class ShrinkageInterval:
    """收缩后的 α 后验均值与 95% 区间（年化，小数）。"""

    available: bool
    prior_mean_annual: float = ALPHA_PRIOR_MEAN_ANNUAL
    prior_sd_annual: float = ALPHA_PRIOR_SD_ANNUAL
    posterior_mean_annual: Optional[float] = None
    low_annual: Optional[float] = None
    high_annual: Optional[float] = None
    #: 回归估计的年化标准误（= |α| / t）。t 缺失或为 0 时整块不可用。
    se_annual: Optional[float] = None
    reason: Optional[str] = None
    basis: str = BASIS_SHRINKAGE


def shrink_alpha(
    alpha_annual: Optional[float],
    alpha_t: Optional[float],
    *,
    prior_mean: float = ALPHA_PRIOR_MEAN_ANNUAL,
    prior_sd: float = ALPHA_PRIOR_SD_ANNUAL,
    z: float = SHRINKAGE_Z,
) -> ShrinkageInterval:
    """把回归 α 与一个人为先验做精度加权，给出后验区间。

    为什么用 `|α| / t` 反推标准误而不是重跑回归：`factor_regression` 已把 t 值算好，
    而标准误就是「估计值 / t」，不需要第二套实现（两套实现 = 迟早对不上）。

    区间包含 0 ⇒ 「这点 α 可能与运气无法区分」，这正是要让用户看到的判断依据；
    但**它有意识地不写进 `satisfied`**——那是结论层的事，收缩是敏感性检验。
    """
    if alpha_annual is None:
        return ShrinkageInterval(available=False, reason='回归结果不可用（样本不足或退化）')
    if alpha_t is None or alpha_t == 0:
        return ShrinkageInterval(
            available=False,
            prior_mean_annual=prior_mean,
            prior_sd_annual=prior_sd,
            reason='t 值缺失或为 0，无法反推标准误',
        )
    se = abs(alpha_annual / alpha_t)
    if se == 0 or not np.isfinite(se):
        return ShrinkageInterval(
            available=False,
            prior_mean_annual=prior_mean,
            prior_sd_annual=prior_sd,
            reason='标准误退化（se=0），不做收缩',
        )
    prior_precision = 1.0 / (prior_sd**2)
    data_precision = 1.0 / (se**2)
    posterior_mean = (prior_precision * prior_mean + data_precision * alpha_annual) / (prior_precision + data_precision)
    posterior_sd = (1.0 / (prior_precision + data_precision)) ** 0.5
    return ShrinkageInterval(
        available=True,
        prior_mean_annual=prior_mean,
        prior_sd_annual=prior_sd,
        posterior_mean_annual=posterior_mean,
        low_annual=posterior_mean - z * posterior_sd,
        high_annual=posterior_mean + z * posterior_sd,
        se_annual=se,
    )


@dataclass(frozen=True)
class QuadrantCell:
    key: str
    label: str
    months: int
    #: 月均超额（基金 − 市场，算术平均；月数少时会被单月极端值主导）
    mean_excess: Optional[float] = None
    #: 胜率 = 超额为正的月份 / 该象限月数
    win_rate: Optional[float] = None


@dataclass(frozen=True)
class QuadrantResult:
    cells: List[QuadrantCell] = field(default_factory=list)
    total_months: int = 0
    #: 未归入任何象限的月数（因子缺数据），不为 0 时必须展示
    unclassified_months: int = 0
    #: **最近一个可归类月份**所属象限。结论层要问「当下是什么环境」，
    #: 而 `cells` 是聚合结果、看不出"现在在哪一格"——由这里显式给出，
    #: 免得调用方自己去拼（拼法一多就会出现两套口径）。
    current_key: Optional[str] = None
    basis: str = '按自然月划分：成长价值参照指数的强弱定成长/价值，小盘参照指数相对比较基准的强弱定大/小盘'


def _monthly_compound(returns: Mapping[date, float]) -> Dict[str, float]:
    """日收益 → 自然月复合收益（key `YYYY-MM`）。

    用**复合**而不是累加：单月内日收益累加会把波动率高估，且与「这个月涨了多少」
    的直觉不符。缺日期的月份不出现在结果里（不补 0）。
    """
    buckets: Dict[str, List[float]] = defaultdict(list)
    for d, r in returns.items():
        buckets[f'{d.year:04d}-{d.month:02d}'].append(r)
    out: Dict[str, float] = {}
    for key, rs in buckets.items():
        acc = 1.0
        for r in rs:
            acc *= 1.0 + r
        out[key] = acc - 1.0
    return out


def _classify(style_month: float, size_month: float) -> str:
    growth = style_month > 0
    small = size_month > 0
    if growth and small:
        return QUADRANT_GROWTH_SMALL
    if growth:
        return QUADRANT_GROWTH_LARGE
    if small:
        return QUADRANT_VALUE_SMALL
    return QUADRANT_VALUE_LARGE


def quadrant_matrix(
    fund_returns: Mapping[date, float],
    market_returns: Mapping[date, float],
    style_leg: Mapping[date, float],
    size_leg: Mapping[date, float],
) -> QuadrantResult:
    """把每个自然月归入「成长/价值 × 大/小盘」四象限，统计月均超额与胜率。

    只统计四条序列（基金、市场、风格腿、小盘腿）**都有**的月份：缺一条腿就无法归类，
    而归错象限比缺一格更糟。
    """
    fund_m = _monthly_compound(fund_returns)
    mkt_m = _monthly_compound(market_returns)
    style_m = _monthly_compound(style_leg)
    size_m = _monthly_compound(size_leg)

    buckets: Dict[str, List[float]] = {k: [] for k in QUADRANT_ORDER}
    unclassified = 0
    total = 0
    current_key: Optional[str] = None
    for month in sorted(fund_m):
        f = fund_m[month]
        m_ret, s_ret, z_ret = mkt_m.get(month), style_m.get(month), size_m.get(month)
        if m_ret is None or s_ret is None or z_ret is None:
            unclassified += 1
            continue
        total += 1
        current_key = _classify(s_ret, z_ret)
        buckets[current_key].append(f - m_ret)

    cells: List[QuadrantCell] = []
    for key in QUADRANT_ORDER:
        excess = buckets[key]
        if not excess:
            cells.append(QuadrantCell(key=key, label=QUADRANT_LABELS[key], months=0))
            continue
        mean = sum(excess) / len(excess)
        win = sum(1 for e in excess if e > 0) / len(excess)
        cells.append(
            QuadrantCell(
                key=key,
                label=QUADRANT_LABELS[key],
                months=len(excess),
                mean_excess=mean,
                win_rate=win,
            )
        )

    return QuadrantResult(
        cells=cells,
        total_months=total,
        unclassified_months=unclassified,
        current_key=current_key,
    )


__all__ = [
    'FACTOR_MARKET',
    'FACTOR_SIZE',
    'FACTOR_STYLE',
    'FACTOR_ORDER',
    'TRADING_DAYS_PER_YEAR',
    'STYLE_DIV_DRIFT_ANNUAL',
    'ALPHA_T_SIGNIFICANT',
    'MIN_REGRESSION_DAYS',
    'FactorRegression',
    'QuadrantCell',
    'QuadrantResult',
    'QUADRANT_ORDER',
    'QUADRANT_LABELS',
    'factor_regression',
    'build_factor_legs',
    'quadrant_matrix',
]
