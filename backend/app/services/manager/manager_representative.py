# -*- coding: utf-8 -*-
"""经理「代表作」的取数装配（#1864 · owner 2026-12-21 拍板的四条口径）。

## 口径在哪儿

**挑选规则不在本模块**——只在 :func:`app.services.manager.representative_fund.select_representative`
一份。本模块只负责把库里的候选（在任任期 + 类型 + 是否共管 + 任期年化）凑齐成
选择函数的入参，返回给 ``manager-profile`` / ``manager-holdings`` 共用。

## 为什么任期年化「现算」而不是加一张定时表

owner 问过「按任期切片会不会计算量比较大、要不要定时存进经理表」。实测成本：

- 只在**经理详情页被打开时**算一位经理，不是全库 4309 位批量算；
- 每位经理候选 ≤ 42 只（实测极大值），只有「在任且满 365 天」的才去取净值；
- 每只候选只取**两个点**（任期起点后首个净值、任期终点/今日末个净值）——各一条
  走 `daily_worth(fund_code, date)` 唯一索引的 `order_by + limit 1`，不是把整条
  序列读出来再切片（与 `fund_tenure_returns` 的全序列读取刻意不同，那份要喂图）。

⇒ 一次请求的增量是「候选数 × 2」条点查询，量级在毫秒。等到真出现「要按代表作
排序 / 全量榜单」这类需要全库计算的场景，再加快照表也不迟——那时才有第二级需求。
"""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.services.manager.representative_fund import MIN_REPRESENTATIVE_DAYS, select_representative

#: 非权益类类型名（与 `services/advisor/advisor_comparison._EXCLUDED_FUND_TYPE_NAMES` 同口径）。
#: 「混合型」刻意不在列：库里无偏股/偏债二级分类，混合型统一归权益类。
_NON_EQUITY_PREFIXES = ('货币型', '债券型')


def is_equity_type(name: Optional[str]) -> Optional[bool]:
    """类型名 → 是否权益类；名称未知返回 ``None``（不猜，视作未知档参与）。"""
    text = (name or '').strip()
    if not text:
        return None
    return not any(text.startswith(prefix) for prefix in _NON_EQUITY_PREFIXES)


def _annualized(db: Session, fund_code: str, start: date, end: Optional[date], base: date) -> Optional[float]:
    """任期区间年化：``(末/首)^(365/覆盖天数) − 1``，只取首末两个净值点。

    优先累计净值（``acc_nav``），首末任一点缺失时回退单位净值；净值不足两点或
    覆盖天数为 0 返回 ``None``（不编数）。覆盖天数用**实际取到的首末净值日**之差，
    与「任期长度」是两个概念——任期首尾常落在非交易日。
    """
    from app.domains.funds.models import DailyWorth

    stop = end or base
    lo = (
        db.query(DailyWorth.date, DailyWorth.acc_nav, DailyWorth.unit_nav)
        .filter(DailyWorth.fund_code == fund_code, DailyWorth.date >= start)
        .order_by(DailyWorth.date.asc())
        .limit(1)
        .first()
    )
    hi = (
        db.query(DailyWorth.date, DailyWorth.acc_nav, DailyWorth.unit_nav)
        .filter(DailyWorth.fund_code == fund_code, DailyWorth.date <= stop)
        .order_by(DailyWorth.date.desc())
        .limit(1)
        .first()
    )
    if lo is None or hi is None or lo[0] >= hi[0]:
        return None
    # 首末任一点 acc_nav 缺失就整体退回 unit_nav——两端口径必须一致，混用会把
    # 「累计净值涨了」和「单位净值跌了」拼成一个不存在的年化。
    if lo[1] is not None and hi[1] is not None:
        from_nav, to_nav = lo[1], hi[1]
    else:
        from_nav, to_nav = lo[2], hi[2]
    if from_nav is None or to_nav is None or float(from_nav) <= 0:
        return None
    days = (hi[0] - lo[0]).days
    if days <= 0:
        return None
    value = (float(to_nav) / float(from_nav)) ** (365.0 / days) - 1.0
    return round(value, 6) if value == value and abs(value) != float('inf') else None


def _current_segments(db: Session, mgr_id: int, fund_ids: List[int]) -> Dict[int, Any]:
    """按基金取「当前在任段」：`current=True` 优先，其次 `end_date IS NULL`，再取最晚起点。"""
    from app.domains.funds.models import ManagerTenure

    rows = db.query(ManagerTenure).filter(ManagerTenure.mgr_id == mgr_id, ManagerTenure.fund_id.in_(fund_ids)).all()
    best: Dict[int, Any] = {}
    for t in rows:
        if t.start_date is None:
            continue
        if t.end_date is not None and not t.current:
            continue
        prev = best.get(t.fund_id)
        if prev is None or (t.current, t.start_date) > (prev.current, prev.start_date):
            best[t.fund_id] = t
    return best


def _co_managed(db: Session, fund_ids: List[int], base: date) -> Dict[int, bool]:
    """每只基金在基准日是否有 >1 位经理在任（共管）。"""
    from app.domains.funds.models import ManagerTenure

    if not fund_ids:
        return {}
    rows = (
        db.query(ManagerTenure.fund_id, ManagerTenure.mgr_id)
        .filter(ManagerTenure.fund_id.in_(fund_ids), ManagerTenure.end_date.is_(None))
        .distinct()
        .all()
    )
    counts: Dict[int, int] = {}
    for fund_id, mgr_id in rows:
        counts[fund_id] = counts.get(fund_id, 0) + 1
    return {fid: counts.get(fid, 0) > 1 for fid in fund_ids}


def _candidates(db: Session, mgr_id: int, base: date) -> List[Dict[str, Any]]:
    """一位经理的在任候选行（带类型 / 年化 / 共管标记）。"""
    from app.domains.funds.models import Fund, FundManager, FundType, FundVariety

    rels = (
        db.query(Fund.id, Fund.fund_code, Fund.name, FundManager.is_classic, FundType.name, FundVariety.name)
        .join(FundManager, FundManager.fund_id == Fund.id)
        .outerjoin(FundType, Fund.fund_type_id == FundType.id)
        .outerjoin(FundVariety, Fund.fund_variety_id == FundVariety.id)
        .filter(FundManager.mgr_id == mgr_id)
        .order_by(Fund.fund_code)
        .all()
    )
    segments = _current_segments(db, mgr_id, [r[0] for r in rels])
    co = _co_managed(db, list(segments), base)

    rows: List[Dict[str, Any]] = []
    for fund_id, fund_code, name, is_classic, type_name, variety_name in rels:
        tenure = segments.get(fund_id)
        if tenure is None:
            # 人工手标不受「任期未回填」影响——库里任期只对目标池回填（稀疏），
            # 手标是人给的答案，不能因为机械判据拿不到输入就丢掉它。
            if not is_classic:
                continue
            rows.append(
                {
                    'fund_id': fund_id,
                    'fund_code': fund_code,
                    'fund_name': name or '',
                    'fund_type': variety_name or type_name or None,
                    'is_classic': True,
                    'is_equity': is_equity_type(variety_name or type_name),
                    'is_co_managed': False,
                    'start_date': None,
                    'days_in_office': 0,
                    'is_current': True,
                    'annualized_return': None,
                }
            )
            continue
        days = ((tenure.end_date or base) - tenure.start_date).days
        if days < MIN_REPRESENTATIVE_DAYS and not is_classic:
            continue
        rows.append(
            {
                'fund_id': fund_id,
                'fund_code': fund_code,
                'fund_name': name or '',
                'fund_type': variety_name or type_name or None,
                'is_classic': bool(is_classic),
                'is_equity': is_equity_type(variety_name or type_name),
                'is_co_managed': co.get(fund_id, False),
                'start_date': tenure.start_date.isoformat(),
                'days_in_office': days,
                'is_current': True,
                'annualized_return': _annualized(db, fund_code, tenure.start_date, tenure.end_date, base),
            }
        )
    return rows


def select_representative_candidate(db: Session, mgr_id: int, as_of: Optional[date] = None) -> Optional[Dict[str, Any]]:
    """选中的候选行（含内部 ``fund_id``）；无合格在任段返回 ``None``。

    ``fund_id`` 是给 ``manager-holdings`` 用的内部键（它要按 id 取重仓），
    不出现在 ``manager-profile`` 的公开出参里（见 :func:`build_manager_representative`）。
    """
    base = as_of or date.today()
    return select_representative(_candidates(db, mgr_id, base))


def build_manager_representative(db: Session, mgr_id: int, as_of: Optional[date] = None) -> Optional[Dict[str, Any]]:
    """一位经理的代表作（``None`` = 没有任何合格在任段，诚实空缺、不硬凑）。"""
    picked = select_representative_candidate(db, mgr_id, as_of=as_of)
    if picked is None:
        return None
    return {
        'fund_code': picked['fund_code'],
        'fund_name': picked['fund_name'],
        'fund_type': picked.get('fund_type'),
        'start_date': picked.get('start_date'),
        'tenure_days': int(picked.get('days_in_office') or 0),
        'annualized_return': picked.get('annualized_return'),
        'is_co_managed': bool(picked.get('is_co_managed')),
        'is_classic': bool(picked.get('is_classic')),
        # 口径原文随值下发：前端只放进问号悬停提示，不铺在页面上（owner 2026-12-21）
        'basis': picked['basis'],
    }


def _representative_picks(db: Session, mgr_ids: List[int], as_of: Optional[date] = None) -> Dict[int, Dict[str, Any]]:
    """`{mgr_id: 选中行}`（带 ``fund_code`` / ``basis``）；无合格候选不出键。"""
    picks: Dict[int, Dict[str, Any]] = {}
    for mgr_id in sorted(set(mgr_ids)):
        picked = select_representative_candidate(db, mgr_id, as_of=as_of)
        if picked and picked.get('fund_code'):
            picks[mgr_id] = picked
    return picks


def representative_fund_codes(db: Session, mgr_ids: List[int], as_of: Optional[date] = None) -> Dict[int, str]:
    """`{mgr_id: 代表作基金码}`（基金详情页用：判断「这一只是不是该经理的代表作」）。

    逐位经理现算——一只基金的在任经理通常 1~3 位，比给全库建快照便宜得多。
    某位经理无合格候选（缺任期 / 全是新任期）就不出键，调用方按 False 处理。
    """
    return {mgr_id: picked['fund_code'] for mgr_id, picked in _representative_picks(db, mgr_ids, as_of=as_of).items()}


def mark_representatives(
    db: Session, managers: List[Dict[str, Any]], as_of: Optional[date] = None
) -> List[Dict[str, Any]]:
    """给基金详情页的经理条目补 ``is_representative`` 与 ``representative_basis``。

    判据仍用同一份 :func:`select_representative_candidate`（在任满 1 年 + 权益优先 +
    任期年化），**不在基金页另立一套「最简单的那条」**——否则同一经理在两张页面上
    会指向两只不同的代表作。``mgr_code`` → ``managers.id`` 的查表只此一次。

    ``representative_basis`` 是**该经理**的代表作口径原文（有代表作才给，否则 None）：
    基金页那枚「代表作」小标的悬停文案读它，**不在前端另抄一份口径**——口径原文只在
    ``BASIS`` 一处，否则后端改口径时经理页会变、基金页不变（PR #1869 评审 P3）。
    """
    from app.domains.funds.models import Manager

    codes = [m.get('mgr_code') for m in managers if m.get('mgr_code')]
    if not codes:
        return managers
    id_by_code = dict(db.query(Manager.mgr_code, Manager.id).filter(Manager.mgr_code.in_(codes)).all())
    picks = _representative_picks(db, list(id_by_code.values()), as_of=as_of)
    for item in managers:
        mgr_id = id_by_code.get(item.get('mgr_code'))
        picked = picks.get(mgr_id) if mgr_id else None
        # 该经理无合格候选时 picks 里没有键 ⇒ 一律 False（不猜）
        item['is_representative'] = bool(picked and picked.get('fund_code') == item.get('fund_code'))
        # 口径文案归**经理**不归这一只基金：该经理有代表作就带出来（本页是不是那只看
        # `is_representative`），没有代表作给 None
        item['representative_basis'] = picked['basis'] if picked else None
    return managers


__all__ = [
    'build_manager_representative',
    'is_equity_type',
    'mark_representatives',
    'representative_fund_codes',
    'select_representative_candidate',
]
