# -*- coding: utf-8 -*-
"""经理报告页的图表序列（#4056）。

## 为什么是独立模块而不是并进 `manager-analysis`

`manager_deep_analysis` 的返回值进 `manager_analysis_cache`（fingerprint 唯一键）。图表
序列是**纯派生数据**：净值/基准/回撤每天随数据变，但结论与判据不变。塞进缓存会把
「一条结论」膨胀成「几百 KB 序列」，还让缓存键从「结论口径」变成「画图需要多少天」。
故：结论走缓存端点，序列走本模块的**无缓存**端点（两次索引查询 + 纯循环，几十毫秒）。

## 口径来源

一律复用 `manager_deep_analysis` 的取数（`_load_nav_points` / `_load_index_points` /
`_pick_subject`）与 `manager_returns` 的纯函数，**不重写第二套**：

- 净值用**累计净值优先**（分红日不造假跌）；
- 基准用当前腿的**市场腿**（与归因、穿透同一份序列）；
- 异常点走 `build_return_series` 的护栏，并把剔除数原样带出去（静默剔除会让
  「某段序列为什么平了」永远查不出来）。

## 抽取频率

日频序列超过 :data:`MAX_POINTS` 时**等距抽稀**（保留首末点）。理由：报告页图表宽度约
1000px，像素点数远小于 1500 个交易日；全量返回只是把带宽花在看不见的地方。抽稀只影响
画线，不影响任何统计量——统计量在抽取**之前**算完。
"""

from __future__ import annotations

from bisect import bisect_right
from datetime import date
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sqlalchemy.orm import Session

from app.domains.funds.models import ManagerAnalysisCache
from app.services.manager import manager_deep_analysis as mda
from app.services.manager import manager_legs
from app.services.manager.manager_report_copy import build_report_copy
from app.services.manager.manager_returns import build_return_series, drawdown_series

#: 单条序列返回的点数上限（超过则等距抽稀）
MAX_POINTS = 1200

#: 滚动超额窗口（交易日）。252 ≈ 一年：给的是「过去一年他又跑赢了多少」
ROLLING_DAYS = 252

#: 序列起点上限（年）。再长读者也看不出形状，且早期数据常缺（成立未满）
MAX_YEARS = 10


def _cumulative(points: Sequence[Tuple[date, Any]]) -> List[Tuple[date, float]]:
    """净值/收盘价 → 以首点为 1.0 的累计指数（两者可同图比较）。"""
    clean = [(d, float(v)) for d, v in points if v is not None and float(v) > 0]
    if not clean:
        return []
    base = clean[0][1]
    return [(d, v / base) for d, v in clean]


def _thin(series: Sequence[Tuple[date, float]], limit: int = MAX_POINTS) -> List[Tuple[date, float]]:
    """等距抽稀，保留首末点。`step` 取整数，避免浮点索引越界。"""
    n = len(series)
    if n <= limit:
        return list(series)
    step = (n + limit - 1) // limit
    thinned = list(series[::step])
    if thinned[-1][0] != series[-1][0]:
        thinned.append(series[-1])
    return thinned


def _pair_index_series(
    nav_points: Sequence[Tuple[date, Any]],
    bench_points: Sequence[Tuple[date, Any]],
) -> Tuple[List[Tuple[date, float]], List[Tuple[date, float]]]:
    """净值与基准对齐到**同一日期轴**并以同一步长抽稀。

    ## 为什么不能「各自累计 + 各自抽稀、前端按日期精确匹配」

    基准序列常比基金净值点多（指数日频 vs 净值缺失/停牌），两边各自 `_thin` 时
    step 可能不同、起点差一个交易日就会让步长整体错位：实测同一经理的 nav 813 点、
    bench 810 点，日期交集只剩 124 个。前端按 `nav 日期` 找 bench 值全变 `null`，
    基准线直接从图上消失（2026-12-27 用户实测）。

    基准按「不超过该日期的最近一个基准日」取值（as-of 前向对齐）：基金有净值而指数
    未发布的日期沿用最近收盘，既不补 0、也不把基准挪到别的日期。抽稀只做一次、
    两边用同一组下标，保证输出严格等长同日期。
    """
    nav = [(d, float(v)) for d, v in nav_points if v is not None and float(v) > 0]
    bench = [(d, float(v)) for d, v in bench_points if v is not None and float(v) > 0]
    if len(nav) < 2:
        return [], []
    if not bench:
        nav_base = nav[0][1]
        nav_out = [(d, v / nav_base) for d, v in nav]
        return _thin_pair(nav_out, nav_out)[0], []
    bench_dates = [d for d, _ in bench]
    bench_values = [v for _, v in bench]
    aligned: List[Tuple[date, float, float]] = []
    for d, v in nav:
        pos = bisect_right(bench_dates, d) - 1
        if pos < 0:
            continue
        aligned.append((d, v, bench_values[pos]))
    if len(aligned) < 2:
        return [], []
    nav_base = aligned[0][1]
    bench_base = aligned[0][2]
    nav_out = [(d, v / nav_base) for d, v, _ in aligned]
    bench_out = [(d, b / bench_base) for d, _, b in aligned]
    return _thin_pair(nav_out, bench_out)


def _thin_pair(
    primary: Sequence[Tuple[date, float]],
    secondary: Sequence[Tuple[date, float]],
    limit: int = MAX_POINTS,
) -> Tuple[List[Tuple[date, float]], List[Tuple[date, float]]]:
    """按同一组下标等距抽稀两条等长序列，保留首末点（步长取整，避免越界）。"""
    n = len(primary)
    if n <= limit:
        return list(primary), list(secondary)
    step = (n + limit - 1) // limit
    idx = list(range(0, n, step))
    if idx[-1] != n - 1:
        idx.append(n - 1)
    return [primary[i] for i in idx], [secondary[i] for i in idx]


def _aligned_returns(
    fund_points: Sequence[Tuple[date, Any]],
    bench_points: Sequence[Tuple[date, Any]],
) -> Tuple[List[date], Dict[date, float], Dict[date, float]]:
    """按**共同交易日**对齐两边日收益。

    不各自算完再按日期对齐：基金与指数的节假日不同，各算各的会在停牌日造出
    「基金 0%、指数 −1%」的假超额（同类问题见 `manager_holdings_penetration`）。
    """
    fund_nav = {d: float(v) for d, v in fund_points if v is not None and float(v) > 0}
    bench_nav = {d: float(v) for d, v in bench_points if v is not None and float(v) > 0}
    common = sorted(set(fund_nav) & set(bench_nav))
    if len(common) < 3:
        return [], {}, {}

    fund_series = [(d, fund_nav[d]) for d in common]
    bench_series = [(d, bench_nav[d]) for d in common]
    fund_ret = build_return_series(fund_series).series
    bench_ret = build_return_series(bench_series).series
    return [d for d in common if d in fund_ret and d in bench_ret], fund_ret, bench_ret


def _rolling_excess(
    dates: Sequence[date],
    fund_ret: Dict[date, float],
    bench_ret: Dict[date, float],
    window: int = ROLLING_DAYS,
) -> List[Tuple[date, float]]:
    """滚动 `window` 个交易日的**累计超额**（复利后相减，不是日均超额 × 天数）。"""
    if len(dates) < window:
        return []
    out: List[Tuple[date, float]] = []
    for end in range(window - 1, len(dates)):
        seg = dates[end - window + 1 : end + 1]
        fund_cum = 1.0
        bench_cum = 1.0
        for d in seg:
            fund_cum *= 1.0 + fund_ret[d]
            bench_cum *= 1.0 + bench_ret[d]
        out.append((dates[end], fund_cum / bench_cum - 1.0))
    return out


def _annual_table(
    dates: Sequence[date],
    fund_ret: Dict[date, float],
    bench_ret: Dict[date, float],
) -> List[Dict[str, Any]]:
    """按自然年聚合成「基金 / 基准 / 超额」（首末年为不完整年度，标注 `partial`）。"""
    buckets: Dict[int, List[date]] = {}
    for d in dates:
        buckets.setdefault(d.year, []).append(d)

    first_year = dates[0].year if dates else None
    last_year = dates[-1].year if dates else None
    rows: List[Dict[str, Any]] = []
    for year in sorted(buckets):
        fund_cum = 1.0
        bench_cum = 1.0
        for d in buckets[year]:
            fund_cum *= 1.0 + fund_ret[d]
            bench_cum *= 1.0 + bench_ret[d]
        rows.append(
            {
                'year': year,
                'fund': round((fund_cum - 1.0) * 100, 2),
                'bench': round((bench_cum - 1.0) * 100, 2),
                'excess': round((fund_cum / bench_cum - 1.0) * 100, 2),
                # 首末年在窗口边界被截断，不能与完整年度并列比较
                'partial': year in (first_year, last_year),
                'days': len(buckets[year]),
            }
        )
    return rows


def build_report_series(
    db: Session,
    mgr_code: str,
    legs: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """报告页图表序列。经理不存在返回 `None`（视图转 404）。

    返回结构与前端契约见 `docs/spec/manager-report-series.md`。
    """
    manager = mda._resolve_manager(db, mgr_code)  # noqa: SLF001 - 同一 package 内复用取数口径
    if manager is None:
        return None

    fund_codes = mda._manager_fund_codes(db, manager)  # noqa: SLF001
    # 起点取「任职日」与「最多 10 年」两者的较晚者：报告讲的是「他这一任」，但任期
    # 超过 10 年的经理再往前拉，早期数据常缺、图形也看不出形状。
    tenure_start = manager.appointment_date or date(2000, 1, 1)
    floor = date.today().replace(year=max(1990, date.today().year - MAX_YEARS))
    since = max(tenure_start, floor)

    subject = mda._pick_subject(db, manager.id, fund_codes, since)  # noqa: SLF001
    if not subject:
        return {
            'available': False,
            'reason': '在管基金没有足够的任职期净值',
            'manager': {'mgr_code': manager.mgr_code, 'name': manager.name},
        }

    preset = manager_legs.resolve(legs)
    market_code = manager_legs.index_codes(preset)[0]
    nav_points = mda._load_nav_points(db, subject, since)  # noqa: SLF001
    bench_points = mda._load_index_points(db, market_code, since)  # noqa: SLF001

    if len(nav_points) < 2:
        return {'available': False, 'reason': '标的基金任职期净值点不足', 'subject_fund': subject}

    dates, fund_ret, bench_ret = _aligned_returns(nav_points, bench_points)
    drop_report = build_return_series(nav_points)

    # 展示序列必须与统计序列分开处理：展示按净值日期对齐基准 + 共同抽稀（见
    # `_pair_index_series` 的说明），否则长净值期两边步长错位会让基准线整段变成 null。
    nav_series, bench_series = _pair_index_series(nav_points, bench_points)
    drawdowns = [(d, round(v * 100, 2)) for d, v in drawdown_series(nav_points)]
    rolling = [(d, round(v * 100, 2)) for d, v in _rolling_excess(dates, fund_ret, bench_ret)]

    if not nav_series:
        return {'available': False, 'reason': '净值与基准无重叠交易日，暂无法画图', 'subject_fund': subject}

    return {
        'available': True,
        'mgr_code': manager.mgr_code,
        'name': manager.name,
        'subject_fund': subject,
        'legs': manager_legs.describe(preset),
        'window': {'start': nav_series[0][0].isoformat(), 'end': nav_series[-1][0].isoformat()},
        'benchmark': {'code': market_code, 'label': manager_legs.describe(preset).get('market_label')},
        'nav': [[d.isoformat(), round(v, 6)] for d, v in nav_series],
        'bench': [[d.isoformat(), round(v, 6)] for d, v in bench_series],
        'drawdown': [[d.isoformat(), v] for d, v in _thin(drawdowns)],
        # 滚动超额需要完整窗口才有意义，抽稀到 400 点足够画出形状
        'rolling_excess': [[d.isoformat(), v] for d, v in _thin(rolling, 400)],
        'annual': _annual_table(dates, fund_ret, bench_ret),
        'points': {
            'nav': len(nav_series),
            'aligned': len(dates),
            'annual_years': len({d.year for d in dates}),
            # 异常点剔除数必须外显：序列莫名变平的原因就在这里
            'dropped': len(drop_report.dropped),
        },
        'basis': '累计净值（分红不制造假跌幅）；比较基准取当前方案的市场基准；超额按共同交易日对齐后复利相减',
    }


def attach_report_copy(db: Session, series: Optional[Dict[str, Any]], mgr_code: str) -> Optional[Dict[str, Any]]:
    """把与单文件 HTML 共享的页面文案挂到 `manager-series` 响应（不写库）。

    读最近一次事实缓存只是为了拼文案，缺缓存时降级为不含事实的兜底句；
    不触发重算、不扣额，也不改变序列口径。
    """
    if series is None:
        return None
    row = (
        db.query(ManagerAnalysisCache)
        .filter(ManagerAnalysisCache.mgr_code == mgr_code)
        .order_by(ManagerAnalysisCache.id.desc())
        .first()
    )
    return dict(series, report_copy=build_report_copy(row.payload_json if row else {}, series))


__all__ = ['attach_report_copy', 'build_report_series', 'MAX_POINTS', 'ROLLING_DAYS']
