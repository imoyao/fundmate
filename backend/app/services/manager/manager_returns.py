# -*- coding: utf-8 -*-
"""收益序列 / 相关矩阵 / 回撤锚点（经理深度分析 · 纯函数，无 IO）。

## 收益一律由累计净值差分

输入序列必须来自 `app.services.fund.fund_metrics.load_nav_points`
（**`acc_nav` 优先、缺失才回退 `unit_nav`**）。

**不得用 `unit_nav` 算收益**：分红除权日单位净值会跳一个等于分红幅度的台阶，
差分会造出一个假的负收益。两只基金分红日不同，就会凭空生成一段负相关——
这不是精度问题，是方向错了（同族教训见 `services/price/adj_close_lookup.py` 的 docstring：
「把分红算成亏损，方向都错了，这条没有例外」）。

## 相关矩阵用**两两配对**，不是全池交集

一个经理管 20 只基金、成立日可能相差 8 年。取「全池共同交易日交集」，会被最新那只
砍到只剩几个月，20 只全部标成样本不足——图做出来是一整片空白。两两配对则是：
老基金之间用 1 年，新老之间用共同成立以来的天数，每格各自带 n。

## `n < 250` 仍返回数值

这条线管的是「能不能下结论」，不是「能不能算」。算出来不显示是浪费；
显示了不标注是误导。故 `sample_short=True` 但 `corr` 照给。
"""

import math
from bisect import bisect_right
from dataclasses import dataclass, field
from datetime import date
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

#: 判「能下结论」的最低共同交易日数（约一年交易日）
MIN_SAMPLE_DAYS = 250
#: 一年交易日数（与 `fund_risk_metrics` 的 252/244 口径不同：这里只用于「取哪一天的净值」，不参与年化）
_YEAR_DAYS = 365


def _as_date(value) -> Optional[date]:
    """把 `date` / `'YYYY-MM-DD'` / `'YYYY-MM-DD HH:MM:SS'` 归一到 `date`。

    **必须归一**：`daily_worth.date` 出来是 `date`，而行情适配器（如
    `fetch_daily_tencent`）回的是**字符串**日期。两条腿一边用 `date` 做 key、一边用 `str`，
    交集是空集——回归会静默得到 `n=0`、α 为 `None`，而**不会报错**。这是最难查的一类错。
    """
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            return None
    return None


def _to_float(value) -> Optional[float]:
    """数值归一：`Decimal` / `int` / `float` / 数字字符串 → `float`；不可用返回 `None`。

    **不能按 `isinstance(x, (int, float))` 判**：`daily_worth` 的净值列走 `SafeNumeric`，
    取出来是 `Decimal`；按类型白名单过滤会把**全部**净值判成无效，序列变空、回归 `n=0`、
    α 直接 `None`——同样不报错，只是结果全是空。这类「类型不合预期 ⇒ 静默空」的坑
    比抛异常难查得多。
    """
    if value is None or isinstance(value, bool):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    if out != out or out in (float('inf'), float('-inf')):  # NaN / inf
        return None
    return out


def to_return_series(points: Iterable[Tuple[date, Optional[float]]]) -> Dict[date, float]:
    """`[(date|'YYYY-MM-DD', nav)]`（升序，`acc_nav` 优先）→ `{date: 日收益率}`。

    首个点没有前值故不产生收益；`None` 与前值缺失都会**跳过该点并清空前值**
    （断档不能跨过去直接连乘，否则会把缺失期的一整段涨跌压进一天）。
    日期形态统一归一到 `date`、净值统一 `float`，见 :func:`_as_date` / :func:`_to_float`。
    """
    series: Dict[date, float] = {}
    prev: Optional[float] = None
    for raw_d, raw_nav in points:
        d = _as_date(raw_d)
        nav = _to_float(raw_nav)
        if d is None or nav is None or nav <= 0:
            prev = None
            continue
        if prev is not None:
            series[d] = nav / prev - 1.0
        prev = nav
    return series


@dataclass(frozen=True)
class SanitizeReport:
    """带护栏的收益序列：`series` 是清洗后的结果，`dropped` 是被剔掉的点。

    `dropped` **必须能拿到**：静默剔除会让「某个指数序列有脏点」这件事永远查不出来，
    而脏点正是 α/β 失真的头号来源（实测 `885001.WI` 有一条 2025-09-29 单日 −91.56%，
    一条就足以把 `beta_market` 从 0.8 压到 0.04）。
    """

    series: Dict[date, float] = field(default_factory=dict)
    #: 被剔除的 `(日期, 收益率)`，供页面口径行展示「已剔除 N 个异常点」
    dropped: List[Tuple[date, float]] = field(default_factory=list)


#: 单日涨跌幅超过此值视为数据错误（A 股指数有涨跌停与分散效应，单日 ±30% 不可能；
#: 基金净值同理）。阈值刻意高：2024-02 微盘单日 −13.7% 是**真实**行情，不能剔。
DEFAULT_MAX_ABS_RETURN = 0.30


def build_return_series(
    points: Iterable[Tuple[date, Optional[float]]],
    max_abs_return: Optional[float] = DEFAULT_MAX_ABS_RETURN,
) -> SanitizeReport:
    """带异常值护栏的 :func:`to_return_series`。

    剔除「单日 |收益| > `max_abs_return`」的点，并**保留剔除记录**。
    被剔除日之后的前值同时清空：沿用脏点做分母会把下一日的收益也污染一次。

    为什么不直接把护栏做进 `to_return_series`：那条是纯口径函数，「算出来的收益率」
    与「要不要相信它」是两件事。合并后调用方无法区分「没有异常」与「已静默剔除」。
    """
    raw = list(points)
    if max_abs_return is None:
        return SanitizeReport(series=to_return_series(raw))

    report = SanitizeReport()
    prev: Optional[float] = None
    for raw_d, raw_nav in raw:
        d = _as_date(raw_d)
        nav = _to_float(raw_nav)
        if d is None or nav is None or nav <= 0:
            prev = None
            continue
        if prev is not None:
            r = nav / prev - 1.0
            if abs(r) > max_abs_return:
                report.dropped.append((d, r))
                prev = None  # 脏点不能作为下一日的分母
                continue
            report.series[d] = r
        prev = nav
    return report


def _pearson(xs: Sequence[float], ys: Sequence[float]) -> Optional[float]:
    """皮尔逊相关系数；任一侧方差为 0 时返回 `None`（无定义，不是 0）。"""
    n = len(xs)
    if n < 2:
        return None
    mx = sum(xs) / n
    my = sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    if sxx <= 0 or syy <= 0:
        return None
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    return sxy / math.sqrt(sxx * syy)


@dataclass(frozen=True)
class CorrelationPair:
    """一对基金的相关系数。`days` 是这对基金**自己的**共同交易日数。"""

    a: str
    b: str
    corr: Optional[float]
    days: int
    #: 共同交易日不足 `MIN_SAMPLE_DAYS`：数值照给，但界面必须标注
    sample_short: bool


@dataclass(frozen=True)
class CorrelationResult:
    codes: List[str] = field(default_factory=list)
    #: 仅上三角（不含自身），顺序固定为 codes 的两两组合
    pairs: List[CorrelationPair] = field(default_factory=list)
    #: 数据不足 2 个交易日而无法计算的基金（不是接口错误）
    insufficient: List[str] = field(default_factory=list)
    min_sample_days: int = MIN_SAMPLE_DAYS
    basis: str = '日收益（累计净值差分）两两配对'

    def get(self, a: str, b: str) -> Optional[CorrelationPair]:
        key = {a, b}
        for pair in self.pairs:
            if {pair.a, pair.b} == key:
                return pair
        return None


def correlation_matrix(
    series: Mapping[str, Mapping[date, float]],
    min_sample_days: int = MIN_SAMPLE_DAYS,
) -> CorrelationResult:
    """多只基金日收益的两两相关矩阵（上三角）。

    `series` 是 `{code: {date: 日收益}}`，由 :func:`to_return_series` 产出。
    输出顺序固定为入参顺序的两两组合——上游调序不影响结果，便于前端稳定渲染。
    """
    codes = list(series.keys())
    usable = [c for c in codes if len(series[c]) >= 2]
    insufficient = [c for c in codes if c not in usable]

    pairs: List[CorrelationPair] = []
    for i, a in enumerate(usable):
        for b in usable[i + 1 :]:
            sa, sb = series[a], series[b]
            # 两两配对：只在两者都有收益的日期上算，不要求全池共同
            common = sorted(set(sa) & set(sb))
            xs = [sa[d] for d in common]
            ys = [sb[d] for d in common]
            pairs.append(
                CorrelationPair(
                    a=a,
                    b=b,
                    corr=_pearson(xs, ys),
                    days=len(common),
                    sample_short=len(common) < min_sample_days,
                )
            )
    return CorrelationResult(codes=usable, pairs=pairs, insufficient=insufficient, min_sample_days=min_sample_days)


@dataclass(frozen=True)
class DrawdownStat:
    """一段净值的回撤统计。回撤一律为**负数或 0**（与源端口径一致，展示取绝对值）。"""

    max_drawdown: float
    peak_date: Optional[date]
    trough_date: Optional[date]
    #: 收复前高的日期；尚未收复为 `None`（空值语义，不写成「至今」）
    recovery_date: Optional[date]
    recover_days: Optional[int]
    #: 当前时点距历史高点的回撤（负数或 0）
    current_drawdown: float


def _clean_navs(points: Iterable[Tuple[date, Optional[float]]]) -> List[Tuple[date, float]]:
    """剔掉空值与非正值（净值 ≤ 0 是源端异常，参与回撤会把回撤算成 100%）。

    数值与日期都走同一套归一（`:func:`_to_float` / :func:`_as_date`）——`Decimal` 直接
    比较大小不会报错，但 `Decimal > float` 在部分实现下会抛 `TypeError`，
    而这里混进来的恰恰都是 `Decimal`。
    """
    out: List[Tuple[date, float]] = []
    for raw_d, raw_nav in points:
        d = _as_date(raw_d)
        nav = _to_float(raw_nav)
        if d is None or nav is None or nav <= 0:
            continue
        out.append((d, nav))
    return out


def drawdown_series(points: Sequence[Tuple[date, Optional[float]]]) -> List[Tuple[date, float]]:
    """回撤**曲线**（`[(date, 回撤比例)]`，回撤为 0 或负），供报告页画面积图。

    与 :func:`drawdown_stat` 同一套清洗与「复权净值优先」口径——两条路径各算一遍必然
    出现「曲线最低点 ≠ 标注的最大回撤」这种读者一眼就能发现的矛盾，故这里只暴露序列，
    极值与日期仍由 `drawdown_stat` 给。

    峰值用**运行最高**（不是全局最高）：回撤的定义是「距此前高点的距离」，
    用全局最高会把前半段画成一片空白。
    """
    clean = _clean_navs(points)
    out: List[Tuple[date, float]] = []
    peak = 0.0
    for d, nav in clean:
        if nav > peak:
            peak = nav
        out.append((d, (nav / peak - 1.0) if peak > 0 else 0.0))
    return out


def _max_dd_scan(clean: Sequence[Tuple[date, float]]) -> Tuple[float, Optional[date], Optional[date], float]:
    """扫描最大回撤，返回 `(max_dd, peak_date, trough_date, peak_nav)`。"""
    peak_nav = 0.0
    peak_date: Optional[date] = None
    max_dd, dd_peak_date, dd_trough_date, dd_peak_nav = 0.0, None, None, 0.0
    for d, nav in clean:
        if nav > peak_nav or peak_date is None:
            peak_nav, peak_date = nav, d
            continue
        dd = nav / peak_nav - 1.0
        if dd < max_dd:
            max_dd, dd_peak_date, dd_trough_date, dd_peak_nav = dd, peak_date, d, peak_nav
    return max_dd, dd_peak_date, dd_trough_date, dd_peak_nav


def _find_recovery(clean: Sequence[Tuple[date, float]], after: Optional[date], target_nav: float) -> Optional[date]:
    """找 `after` 之后首个重新站上 `target_nav` 的日期；未收复返回 None。"""
    if after is None or target_nav <= 0:
        return None
    for d, nav in clean:
        if d > after and nav >= target_nav:
            return d
    return None


def drawdown_stat(points: Sequence[Tuple[date, Optional[float]]]) -> DrawdownStat:
    """最大回撤 + 当前回撤 + 修复天数。

    用**复权净值**（`acc_nav` 优先）计算——否则分红日会被算成一次回撤，最大回撤被系统性放大。
    修复天数按**自然日**计（净值日期不连续，用交易日会依赖节假日表）。
    """
    clean = _clean_navs(points)
    if not clean:
        return DrawdownStat(
            max_drawdown=0.0,
            peak_date=None,
            trough_date=None,
            recovery_date=None,
            recover_days=None,
            current_drawdown=0.0,
        )

    max_dd, peak_date, trough_date, peak_nav = _max_dd_scan(clean)
    recovery_date = _find_recovery(clean, trough_date, peak_nav)
    recover_days = (recovery_date - trough_date).days if recovery_date and trough_date else None

    highest = max(nav for _d, nav in clean)
    current_dd = clean[-1][1] / highest - 1.0 if highest > 0 else 0.0

    return DrawdownStat(
        max_drawdown=max_dd,
        peak_date=peak_date,
        trough_date=trough_date,
        recovery_date=recovery_date,
        recover_days=recover_days,
        current_drawdown=current_dd,
    )


@dataclass(frozen=True)
class DeepDrawdownAnchor:
    """「首次跌到距高点 X%」的那一刻，及之后的再跌与后续收益。

    这是「历史锚点」那张图的数据：回答「上次深跌到这个位置之后，还跌了多少、多久回来」。
    **样本量天然极小**（一个经理一生可能只有 2~3 次），故 `occurrences` 必须原样展示——
    拿 n=1 的外推当统计是叙事，不是分析。
    """

    threshold: float
    first_date: Optional[date]
    #: 该日之后到最低点之间的**进一步**跌幅（负数或 0）
    further_drawdown: float
    #: 从该日算起，1 年 / 2 年的净值收益（缺失为 None，不补 0）
    return_1y: Optional[float]
    return_2y: Optional[float]
    #: 该日之后收复「该日净值」所需自然日；未收复为 None
    days_to_recover: Optional[int]
    occurrences: int


def _nav_on_or_before(dates: Sequence[date], navs: Sequence[float], target: date) -> Optional[float]:
    """取 `target` 当日或之前最近一条净值（不跨到未来）。"""
    idx = bisect_right(dates, target) - 1
    if idx < 0:
        return None
    return navs[idx]


def deep_drawdown_anchor(
    points: Sequence[Tuple[date, Optional[float]]],
    threshold: float = -0.35,
) -> DeepDrawdownAnchor:
    """定位「首次跌到距高点 `threshold`」的日期，并给出之后的再跌与 1/2 年收益。

    `occurrences` 统计**全序列**里首次触及该阈值的次数（每次回撤算一次，用「回到高点」
    重置）——它决定这条结论能不能被当作规律，必须展示。
    """
    clean = _clean_navs(points)
    if not clean:
        return DeepDrawdownAnchor(threshold, None, 0.0, None, None, None, 0)

    dates = [d for d, _ in clean]
    navs = [n for _, n in clean]

    peak = clean[0][1]
    in_dd = False
    first_date: Optional[date] = None
    occurrences = 0
    for d, nav in clean:
        if nav >= peak:
            peak = nav
            in_dd = False
            continue
        if nav / peak - 1.0 <= threshold and not in_dd:
            in_dd = True
            occurrences += 1
            if first_date is None:
                first_date = d

    if first_date is None:
        return DeepDrawdownAnchor(threshold, None, 0.0, None, None, None, 0)

    start_idx = dates.index(first_date)
    start_nav = navs[start_idx]
    after = navs[start_idx:]
    trough = min(after)
    further = trough / start_nav - 1.0

    def _ret(days: int) -> Optional[float]:
        later = _nav_on_or_before(dates, navs, date.fromordinal(first_date.toordinal() + days))
        if later is None or later <= 0:
            return None
        return later / start_nav - 1.0

    days_to_recover: Optional[int] = None
    for d, nav in clean[start_idx + 1 :]:
        if nav >= start_nav:
            days_to_recover = (d - first_date).days
            break

    return DeepDrawdownAnchor(
        threshold=threshold,
        first_date=first_date,
        further_drawdown=further,
        return_1y=_ret(_YEAR_DAYS),
        return_2y=_ret(_YEAR_DAYS * 2),
        days_to_recover=days_to_recover,
        occurrences=occurrences,
    )


__all__ = [
    'MIN_SAMPLE_DAYS',
    'DEFAULT_MAX_ABS_RETURN',
    'CorrelationPair',
    'CorrelationResult',
    'DrawdownStat',
    'DeepDrawdownAnchor',
    'SanitizeReport',
    'to_return_series',
    'build_return_series',
    'correlation_matrix',
    'drawdown_stat',
    'deep_drawdown_anchor',
]
