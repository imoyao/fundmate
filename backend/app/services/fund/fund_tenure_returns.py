# -*- coding: utf-8 -*-
"""任期切分收益概览（#3733）：按 ``manager_tenures`` 的任期分段切分 ``daily_worth`` 区间收益。

## 回答什么问题

「这只基金历任经理的各段任期里，基金净值涨跌了多少」—— fund-guy 方法论「先做任期
切割」的只读落地。**不是**经理个人贡献归因：共管期段（多人同时在任）各自拿到同一段
区间收益，本模块在 ``basis`` 里原样声明该口径，不归因到个人。

## 口径（消费方须原样转述）

- **区间收益** = 区间末净值 / 区间首净值 - 1；优先 ``acc_nav``（全基金有 ≥2 个累计
  净值点时才用），否则回退 ``unit_nav``，响应里明示 ``nav_basis``。acc_nav 是
  「分红不再投」口径的近似复权序列（与 ``fund_performance`` 同口径，不是严格分红
  再投复权）；
- **覆盖期** = 实际取到的首末净值日期与点数；任期起点/终点与首末净值间隔 ≤
  ``TENURE_EDGE_TOLERANCE_DAYS``（14 天，覆盖春节等长假休市）记 ``full``，否则记
  ``partial``；区间内不足 2 个净值点记 ``missing``，收益为 ``None`` 并在 ``gaps``
  写「未获取」——**不补零、不用近似值顶替**（D115）；
- **只读**：不写库、不出网、不调上游；
- **缺口显式**：无任期 / 无净值 / 分段被截断都进 ``gaps``，不静默吞掉。
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from datetime import date
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.domains.funds.models import DailyWorth, Fund, Manager, ManagerTenure

#: 任期端点与首末净值间隔容忍天数：覆盖春节等长假休市，超过即标 partial
TENURE_EDGE_TOLERANCE_DAYS = 14

#: 单次返回的任期分段上限（出参投影 ≤ 2KB 纪律；正常基金 1–6 段）
MAX_SEGMENTS = 8

BASIS = (
    '按 manager_tenures 的任期分段切分，区间收益用 daily_worth 净值计算；'
    '共管期段各经理共享同一段基金整体收益，不归因到个人'
)

SOURCE = 'manager_tenures+daily_worth'


def _load_nav_series(db: Session, fund_code: str) -> Tuple[List[date], List[float], Optional[str]]:
    """取全量净值序列：优先 acc_nav，全基金不足 2 点才回退 unit_nav。"""
    rows = (
        db.query(DailyWorth.date, DailyWorth.acc_nav, DailyWorth.unit_nav)
        .filter(DailyWorth.fund_code == fund_code)
        .order_by(DailyWorth.date)
        .all()
    )
    acc = [(d, float(a)) for d, a, _ in rows if a is not None]
    if len(acc) >= 2:
        return [p[0] for p in acc], [p[1] for p in acc], 'acc_nav'
    unit = [(d, float(u)) for d, _, u in rows if u is not None]
    if len(unit) >= 2:
        return [p[0] for p in unit], [p[1] for p in unit], 'unit_nav'
    return [], [], None


def _segment_result(
    name: str,
    start: date,
    end: Optional[date],
    dates: List[date],
    navs: List[float],
) -> Dict[str, Any]:
    """单段任期的区间收益与覆盖度；净值不足时如实记 ``missing``，不补零。"""
    base: Dict[str, Any] = {
        'manager': name,
        'start_date': start.isoformat(),
        'end_date': end.isoformat() if end else None,
        'active': end is None,
        'return_pct': None,
        'nav_from': None,
        'nav_to': None,
        'nav_points': 0,
        'coverage': 'missing',
    }
    if len(dates) < 2:
        return base
    lo = bisect_left(dates, start)
    hi = (bisect_right(dates, end) - 1) if end is not None else len(dates) - 1
    if lo >= hi or lo >= len(dates):
        return base
    from_date, to_date = dates[lo], dates[hi]
    from_nav, to_nav = navs[lo], navs[hi]
    if from_nav <= 0:
        return base
    start_gap = (from_date - start).days
    end_gap = (end - to_date).days if end is not None else 0
    full = start_gap <= TENURE_EDGE_TOLERANCE_DAYS and end_gap <= TENURE_EDGE_TOLERANCE_DAYS
    base.update(
        {
            'return_pct': round((to_nav / from_nav - 1) * 100, 2),
            'nav_from': from_date.isoformat(),
            'nav_to': to_date.isoformat(),
            'nav_points': hi - lo + 1,
            'coverage': 'full' if full else 'partial',
        }
    )
    return base


def _gap_note(seg: Dict[str, Any]) -> Optional[str]:
    """把覆盖不足翻译成缺口声明（「未获取」）；覆盖完整返回 ``None``。"""
    if seg['coverage'] == 'missing':
        end_text = seg['end_date'] or '至今'
        return f'{seg["manager"]} {seg["start_date"]}~{end_text} 区间净值未获取'
    if seg['coverage'] == 'partial':
        end_text = seg['end_date'] or '至今'
        return (
            f'{seg["manager"]} {seg["start_date"]}~{end_text} 任期端点净值未获取'
            f'（实际覆盖 {seg["nav_from"]}~{seg["nav_to"]}）'
        )
    return None


def build_tenure_returns(
    db: Session,
    fund_code: str,
    manager_name: Optional[str] = None,
) -> Dict[str, Any]:
    """按基金经理任期分段计算区间收益（只读）。

    Args:
        db: market 域会话。
        fund_code: 6 位基金代码。
        manager_name: 可选，只看某位经理（姓名需与库内一致）。
    """
    code = (fund_code or '').strip()
    fund = db.query(Fund).filter(Fund.fund_code == code).first()
    if fund is None:
        return {'fund_code': code, 'found': False}

    dates, navs, nav_basis = _load_nav_series(db, code)
    nav_coverage = {
        'from': dates[0].isoformat() if dates else None,
        'to': dates[-1].isoformat() if dates else None,
        'points': len(dates),
    }
    gaps: List[str] = []
    if not dates:
        gaps.append('基金净值数据未获取')

    query = (
        db.query(ManagerTenure, Manager.name)
        .join(Manager, Manager.id == ManagerTenure.mgr_id)
        .filter(ManagerTenure.fund_id == fund.id)
    )
    name_filter = (manager_name or '').strip()
    if name_filter:
        query = query.filter(Manager.name == name_filter)
    rows = query.order_by(ManagerTenure.start_date).all()

    if not rows:
        gaps.append(
            f'{name_filter} 的任期数据未获取'
            if name_filter
            else '基金经理任期数据未获取（可对目标基金跑 manager_tenure 回补）'
        )
        return {
            'fund_code': code,
            'found': True,
            'has_data': False,
            'basis': BASIS,
            'nav_basis': nav_basis,
            'nav_coverage': nav_coverage,
            'segments': [],
            'truncated_segments': 0,
            'gaps': gaps,
            'source': SOURCE,
        }

    truncated = max(0, len(rows) - MAX_SEGMENTS)
    if truncated:
        rows = rows[-MAX_SEGMENTS:]  # 保留最近的 N 段
        gaps.append(f'更早的 {truncated} 段任期未展示')

    segments: List[Dict[str, Any]] = []
    for tenure, name in rows:
        seg = _segment_result(name, tenure.start_date, tenure.end_date, dates, navs)
        note = _gap_note(seg)
        if note:
            gaps.append(note)
        segments.append(seg)

    return {
        'fund_code': code,
        'found': True,
        'has_data': True,
        'basis': BASIS,
        'nav_basis': nav_basis,
        'nav_coverage': nav_coverage,
        'segments': segments,
        'truncated_segments': truncated,
        'gaps': gaps,
        'source': SOURCE,
    }


__all__ = [
    'BASIS',
    'MAX_SEGMENTS',
    'SOURCE',
    'TENURE_EDGE_TOLERANCE_DAYS',
    'build_tenure_returns',
]
