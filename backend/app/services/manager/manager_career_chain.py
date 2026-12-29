# -*- coding: utf-8 -*-
"""基金经理**职业生涯收益链**（#4197）：纯函数，无 DB / 无网络。

## 口径

1. **按公司任职段（``manager_stints``）切段**，每段选 **1 只代表作**：
   段内覆盖最久 → 权益优先 → 任期年化 → 基金码升序（判定完全确定、可复现）。
2. **A/C 份额先合并**：同一只基金的份额兄弟（``channel_links.share_class``）视为
   同一标的——代表作只取其中一个主码，净值序列按日期并集补齐（主码优先）。
3. **段内日收益几何连乘**（收益由累计净值差算出，口径同
   ``app.services.manager.manager_returns.to_return_series``）：段首归一 1.0。
4. **段间链接**：``chain_level *= (1 + 段收益)``。两段之间若日历有空档，系数按
   ``1.0`` 走水平线并标 ``gap``（灰带），**不插值、不补涨跌**。
5. **无公开净值段显式留空**：公转私 / 无净值覆盖 / 无代表作 ⇒
   ``available=false, reason='no_public_nav'``（或 ``no_fund_history``），该段不产出
   收益点，链条水平延续；断点输出 ``kind='no_public_nav'``。
6. **基准只认 ``885001.WI``**（万得偏股混合型基金指数），不做多基准切换。

## 输入形态

- ``stints``：公司段列表（``manager_stints`` 投影，键见 :func:`build_career_chain`）。
- ``fund_rows_by_stint``：``{stint_key: [历任基金行]}``（每行含 ``fund_code`` /
  ``fund_name`` / ``fund_type`` / ``start_date`` / ``end_date`` / ``is_current``）。
- ``nav_series``：``{fund_code: [(date, acc_nav|None), ...]}``（升序；调用方取
  ``daily_worth.acc_nav`` 优先）。
- ``benchmark_series``：``[(date, close|None), ...]``，即 ``index_daily`` 的 ``885001.WI``。

窗口切分 / 按段指标（近3年 / 近5年 / 全职业生涯）在 PR-2 消费本模块输出，
本模块**不**落库、不读库。
"""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from app.services.manager.manager_returns import to_return_series

#: 唯一业绩基准（万得偏股混合型基金指数）
BENCHMARK_CODE = '885001.WI'
#: 无公开净值段落的原因码（前端显式留空用）
REASON_NO_NAV = 'no_public_nav'
REASON_NO_FUND = 'no_fund_history'
#: 默认窗口口径（PR-2 用）
DEFAULT_WINDOW = '5y'

_BOND_MONEY_TOKENS = ('债券', '短债', '纯债', '货', '固收', '同业存单')


def _as_date(value: Any) -> Optional[date]:
    if isinstance(value, date):
        return value
    if isinstance(value, str) and value:
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            return None
    return None


def _number(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if out == out else None


def is_equity_fund(fund_type: Optional[str]) -> bool:
    """基金类型 → 是否权益类（债券/货币/固收判非权益；未知按权益档，同代表作口径）。"""
    text = (fund_type or '').strip()
    if not text:
        return True
    return not any(token in text for token in _BOND_MONEY_TOKENS)


def merge_share_class_nav(
    primary_code: str,
    sibling_codes: Sequence[str],
    nav_series: Mapping[str, Sequence[Tuple[date, Optional[float]]]],
) -> List[Tuple[date, Optional[float]]]:
    """合并同一基金各份额的**日收益**并还原为归一化净值序列（主码优先，缺日由兄弟补）。

    A/C 份额累计净值绝对水平不同（销售服务费差异），直接按日期并集拼净值会把
    份额间水平差当成当日涨跌。故各份额先独立算日收益，再按日期并集合并收益，
    最后从 1.0 累乘回等价净值序列；下游 ``to_return_series`` 口径不变。
    """
    returns: Dict[date, float] = {}
    first_days: List[date] = []
    for code in [primary_code, *sibling_codes]:
        clean = [(day, _number(nav)) for day, nav in nav_series.get(code) or []]
        valid = [day for day, nav in clean if _as_date(day) is not None and nav is not None and nav > 0]
        if valid:
            first_days.append(min(_as_date(d) for d in valid))  # type: ignore[type-var]
        for day, ret in to_return_series(clean).items():
            if code == primary_code or day not in returns:
                returns[day] = ret
    level = 1.0
    out: List[Tuple[date, Optional[float]]] = []
    start = min(first_days) if first_days else None
    if start is not None:
        out.append((start, level))
    for day in sorted(returns):
        level *= 1.0 + returns[day]
        out.append((day, level))
    return out


def _coverage_days(
    fund_start: Optional[date],
    fund_end: Optional[date],
    stint_start: Optional[date],
    stint_end: Optional[date],
    today: date,
) -> int:
    f_start = fund_start or stint_start
    s_start = stint_start or fund_start
    if f_start is None or s_start is None:
        return 0
    f_end = fund_end or today
    s_end = stint_end or today
    begin = max(f_start, s_start)
    finish = min(f_end, s_end)
    if finish < begin:
        return 0
    return (finish - begin).days + 1


def _candidate_rank(row: Mapping[str, Any], stint: Mapping[str, Any], today: date) -> tuple:
    coverage = _coverage_days(
        _as_date(row.get('start_date')),
        _as_date(row.get('end_date')),
        _as_date(stint.get('start_date')),
        _as_date(stint.get('end_date')),
        today,
    )
    equity = 1 if is_equity_fund(row.get('fund_type')) else 0
    ann = _number(row.get('annualized_return'))
    return (
        -coverage,
        -equity,
        0 if ann is not None else 1,
        -(ann or 0.0),
        str(row.get('fund_code') or ''),
    )


def _share_root(code: str, share_groups: Optional[Mapping[str, Sequence[str]]]) -> str:
    if not share_groups:
        return code
    siblings = share_groups.get(code)
    if not siblings:
        return code
    return min([code, *[str(s) for s in siblings if s]])


def _collapse_share_classes(
    candidates: Sequence[Mapping[str, Any]],
    stint: Mapping[str, Any],
    share_groups: Optional[Mapping[str, Sequence[str]]],
    today: date,
) -> List[Dict[str, Any]]:
    """把同一基金的 A/C 份额候选并成一个（组内排名最优者为主码，其余记进 sibling_codes）。"""
    if not share_groups:
        return [dict(row) for row in candidates if row.get('fund_code')]
    buckets: Dict[str, List[Mapping[str, Any]]] = {}
    for row in candidates:
        code = str(row.get('fund_code') or '')
        if not code:
            continue
        buckets.setdefault(_share_root(code, share_groups), []).append(row)
    out: List[Dict[str, Any]] = []
    for group in buckets.values():
        ordered = sorted(group, key=lambda row: _candidate_rank(row, stint, today))
        kept = dict(ordered[0])
        primary = str(kept.get('fund_code'))
        kept['sibling_codes'] = sorted(
            {str(r.get('fund_code')) for r in ordered if r.get('fund_code') and str(r.get('fund_code')) != primary}
        )
        out.append(kept)
    return out


def select_stint_representative(
    candidates: Sequence[Mapping[str, Any]],
    stint: Mapping[str, Any],
    *,
    share_groups: Optional[Mapping[str, Sequence[str]]] = None,
    today: Optional[date] = None,
) -> Optional[Dict[str, Any]]:
    """从某段候选基金里挑唯一代表作；无候选返回 ``None``。

    排序：段内覆盖最久 → 权益优先 → 任期年化降序 → 基金码升序。
    ``share_groups`` 非空时，先按份额兄弟折叠（同一基金只出一个候选）。
    """
    if not candidates:
        return None
    ref_day = today or date.today()
    collapsed = _collapse_share_classes(candidates, stint, share_groups, ref_day)
    collapsed = [row for row in collapsed if row.get('fund_code')]
    if not collapsed:
        return None
    return min(collapsed, key=lambda row: _candidate_rank(row, stint, ref_day))


def _clip_navs(
    merged: Sequence[Tuple[date, float]],
    start: Optional[date],
    end: Optional[date],
) -> List[Tuple[date, float]]:
    """先把净值序列裁到段的时间窗内，再算收益。

    顺序不能反：先对全序列差分再裁剪，段首那天的收益会带着**段前一日**的净值
    （不属于本段），且首个点会被丢掉——段首日期因而错位到第二个净值日，
    段间 gap 的终点也跟着漂移。
    """
    clipped: List[Tuple[date, float]] = []
    for day, nav in merged:
        if start is not None and day < start:
            continue
        if end is not None and day > end:
            continue
        clipped.append((day, nav))
    return clipped


def _segment_points(base_day: date, returns: Mapping[date, float]) -> List[Dict[str, Any]]:
    """段内收益 → 相对曲线（首个净值日归一 1.0）。"""
    level = 1.0
    out: List[Dict[str, Any]] = [{'date': base_day, 'value': level}]
    for day in sorted(returns):
        level *= 1.0 + returns[day]
        out.append({'date': day, 'value': level})
    return out


def _iso(day: Optional[date]) -> Optional[str]:
    return day.isoformat() if day else None


def _build_segment(
    stint: Mapping[str, Any],
    rows: Sequence[Mapping[str, Any]],
    nav_series: Mapping[str, Sequence[Tuple[date, Optional[float]]]],
    share_groups: Optional[Mapping[str, Sequence[str]]],
    today: date,
) -> Dict[str, Any]:
    start = _as_date(stint.get('start_date'))
    end = _as_date(stint.get('end_date'))
    rep = select_stint_representative(rows, stint, share_groups=share_groups, today=today)
    base = {
        'stint_key': stint.get('stint_key'),
        'company_id': stint.get('company_id'),
        'company_name': stint.get('company_name') or '未知机构',
        'org_type': stint.get('org_type') or 'public_fund',
        'start_date': _iso(start),
        'end_date': _iso(end),
        'is_current': bool(stint.get('is_current')),
        'representative': None,
        'return_pct': None,
        'points': [],
    }
    if rep is None:
        return {**base, 'available': False, 'reason': REASON_NO_FUND}
    primary = str(rep.get('fund_code'))
    siblings = list(rep.get('sibling_codes') or [])
    base['representative'] = {
        'fund_code': primary,
        'fund_name': rep.get('fund_name'),
        'fund_type': rep.get('fund_type'),
        'sibling_codes': siblings,
    }
    merged = merge_share_class_nav(primary, siblings, nav_series)
    effective_end = end
    if effective_end is None and not stint.get('is_current') and merged:
        effective_end = merged[-1][0]
    window = _clip_navs(merged, start, effective_end)
    if len(window) < 2:
        # 0 或 1 个净值点都算不出段内收益：显式留空（不造 0% 的假曲线）
        return {**base, 'available': False, 'reason': REASON_NO_NAV}
    returns = to_return_series(window)
    points = _segment_points(window[0][0], returns)
    total = points[-1]['value'] - 1.0
    return {**base, 'available': True, 'reason': None, 'return_pct': round(total, 6), 'points': points}


def _stint_order(stint: Mapping[str, Any]) -> tuple:
    start = _as_date(stint.get('start_date'))
    return (start is None, start or date.min, str(stint.get('stint_key') or ''))


def _overlap_base_value(points: Sequence[Dict[str, Any]], last_date: Optional[date]) -> float:
    """重叠段在 last_date 处的段内水平，用作增量起点。"""
    base = 1.0
    for point in points:
        day = _as_date(point.get('date'))
        if day is not None and last_date is not None and day <= last_date:
            base = float(point.get('value') or 1.0)
    return base


def _append_incremental_points(
    chain: List[Dict[str, Any]],
    points: Sequence[Dict[str, Any]],
    last_date: Optional[date],
    level: float,
    base_value: float,
    append_point,
) -> None:
    for point in points:
        day = _as_date(point.get('date'))
        if day is None or last_date is not None and day <= last_date:
            continue
        append_point(day, level * (float(point.get('value') or 1.0) / base_value))


def _link_segments(segments: Sequence[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], float]:
    """把已算好的段曲线几何链接成职业生涯链；返回 (chain 点, gaps, 终值)。"""
    chain: List[Dict[str, Any]] = []
    gaps: List[Dict[str, Any]] = []
    level = 1.0
    last_date: Optional[date] = None

    def _append_point(day: date, value: float) -> None:
        if chain and chain[-1]['date'] == day:
            chain[-1]['value'] = value
        else:
            chain.append({'date': day, 'value': value})

    for seg in segments:
        seg['start_level'] = level
        if seg['available'] and seg['points']:
            first = seg['points'][0]['date']
            if last_date is not None and first > last_date:
                gaps.append(
                    {'kind': 'gap', 'start': _iso(last_date), 'end': _iso(first), 'reason': None, 'level': level}
                )
                _append_point(first, level)
            # 任职段可能重叠（跳槽交接期）：只取 last_date 之后的增量，
            # 既避免日期倒退，也避免把重叠期收益重复计入。
            base_value = _overlap_base_value(seg['points'], last_date)
            _append_incremental_points(chain, seg['points'], last_date, level, base_value, _append_point)
            last = seg['points'][-1]
            level = level * (float(last['value']) / base_value)
            last_date = _as_date(last['date']) or last_date
            seg['end_level'] = level
            continue

        band_start = _as_date(seg['start_date']) or last_date
        band_end = _as_date(seg['end_date']) or band_start
        gaps.append(
            {
                'kind': 'unavailable',
                'start': _iso(band_start),
                'end': _iso(band_end),
                'reason': seg['reason'],
                'level': level,
            }
        )
        # 无净值段**不产任何收益点**（不插值、不造水平点）：留空由 gaps / company_bands 表达。
        # 链条停在上一段末点即可——只有全部段都无净值时 chain 才是空列表。
        if band_end is not None:
            last_date = max(last_date, band_end) if last_date else band_end
        seg['end_level'] = level
    return chain, gaps, level


def _company_bands(segments: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [
        {
            'stint_key': seg['stint_key'],
            'company_id': seg['company_id'],
            'company_name': seg['company_name'],
            'org_type': seg['org_type'],
            'start': seg['start_date'],
            'end': seg['end_date'],
            'is_current': seg['is_current'],
            'available': seg['available'],
            'reason': seg['reason'],
        }
        for seg in segments
    ]


def _breakpoints(segments: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    prev_company: Optional[str] = None
    for seg in segments:
        day = seg['start_date']
        if day is None and seg['points']:
            day = seg['points'][0]['date']
        if day is None:
            continue
        if not seg['available']:
            out.append(
                {
                    'date': day,
                    'kind': REASON_NO_NAV if seg['reason'] == REASON_NO_NAV else seg['reason'],
                    'company_name': seg['company_name'],
                }
            )
        elif prev_company is not None and seg['company_name'] != prev_company:
            out.append({'date': day, 'kind': 'company_boundary', 'company_name': seg['company_name']})
        prev_company = seg['company_name']
    return out


def _benchmark_curve(
    benchmark_series: Sequence[Tuple[date, Optional[float]]],
    start: Optional[date],
    end: Optional[date],
) -> Dict[str, Any]:
    base: Dict[str, Any] = {'code': BENCHMARK_CODE, 'available': False, 'points': []}
    if not benchmark_series:
        return base
    points = [
        (d, float(v))
        for d, v in ((_as_date(raw), _number(val)) for raw, val in benchmark_series)
        if d is not None and v is not None and v > 0
    ]
    points.sort(key=lambda item: item[0])
    if start is not None:
        points = [p for p in points if p[0] >= start]
    if end is not None:
        points = [p for p in points if p[0] <= end]
    if not points:
        return base
    anchor = points[0][1]
    curve = [{'date': day, 'value': round(value / anchor, 6)} for day, value in points]
    return {'code': BENCHMARK_CODE, 'available': True, 'points': curve}


def build_career_chain(
    stints: Sequence[Mapping[str, Any]],
    fund_rows_by_stint: Mapping[str, Sequence[Mapping[str, Any]]],
    nav_series: Mapping[str, Sequence[Tuple[date, Optional[float]]]],
    benchmark_series: Sequence[Tuple[date, Optional[float]]],
    *,
    share_groups: Optional[Mapping[str, Sequence[str]]] = None,
    today: Optional[date] = None,
) -> Dict[str, Any]:
    """组装职业生涯收益链（纯函数；输入/输出口径见模块 docstring）。"""
    ref_day = today or date.today()
    ordered = sorted(stints, key=_stint_order)
    segments = [
        _build_segment(
            stint, fund_rows_by_stint.get(str(stint.get('stint_key')), []), nav_series, share_groups, ref_day
        )
        for stint in ordered
    ]
    chain, gaps, _ending_level = _link_segments(segments)
    breakpoints = _breakpoints(segments)
    for seg in segments:
        seg['points'] = [{'date': _iso(p['date']), 'value': round(p['value'], 6)} for p in seg['points']]
    start = chain[0]['date'] if chain else None
    end = chain[-1]['date'] if chain else None
    benchmark = _benchmark_curve(benchmark_series, start, end)
    benchmark['points'] = [{'date': _iso(p['date']), 'value': p['value']} for p in benchmark['points']]
    return {
        'benchmark_code': BENCHMARK_CODE,
        'segments': segments,
        'gaps': gaps,
        'breakpoints': breakpoints,
        'company_bands': _company_bands(segments),
        'benchmark': benchmark,
        'chain': [{'date': _iso(p['date']), 'value': round(p['value'], 6)} for p in chain],
        'start': _iso(start),
        'end': _iso(end),
    }


def slice_chain_window(
    chain: Sequence[Mapping[str, Any]],
    *,
    window: str = DEFAULT_WINDOW,
    today: Optional[date] = None,
) -> List[Dict[str, Any]]:
    """按三档窗口裁剪曲线（近3年 / 近5年 / 全职业生涯），基期归一 1.0。

    PR-1 先提供纯函数（T5 的链输出形态即为此准备），页面接线与按段指标见 PR-2。
    """
    if window not in ('3y', '5y', 'all'):
        raise ValueError(f'未知窗口: {window}')
    if window == 'all' or not chain:
        return [dict(p) for p in chain]
    years = 3 if window == '3y' else 5
    ref = today or date.today()
    try:
        cutoff = ref.replace(year=ref.year - years)
    except ValueError:  # 2/29
        cutoff = ref.replace(year=ref.year - years, day=28)
    kept = [(p['date'], p['value']) for p in chain if _as_date(p['date']) and _as_date(p['date']) >= cutoff]
    if not kept:
        return []
    base = kept[0][1] or 1.0
    return [{'date': day, 'value': round(value / base, 6)} for day, value in kept]


__all__ = [
    'BENCHMARK_CODE',
    'DEFAULT_WINDOW',
    'REASON_NO_FUND',
    'REASON_NO_NAV',
    'build_career_chain',
    'is_equity_fund',
    'merge_share_class_nav',
    'select_stint_representative',
    'slice_chain_window',
]
