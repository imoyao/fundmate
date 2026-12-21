# -*- coding: utf-8 -*-
"""「经理 → 代表性基金」的唯一选择逻辑（#3718，一次实现两处复用）。

## 为什么单独成模块

探市「黑马候选」要展示每位经理的代表作，经理详情页往后也要用同一份口径。
两处各写一份「挑哪只」必然漂移（一处按任期最长、一处按收益最高，界面上就是
两个互相矛盾的「代表作」）。故选择规则只在本模块的 :func:`pick_representative_fund`
里定义，消费方只传任期行、不重写排序。

## 口径

- 候选必须是**在任**段（``is_current=True``，即源端 ``END_DATE IS NULL``）：
  已经卸任的基金再风光也不是「现在的代表作」；
- 任期需满 ``MIN_REPRESENTATIVE_DAYS`` 天：不足一年的年化被短期波动放大，
  「代表作」会变成最近一阵最猛的那只（与真实长期业绩口径不符）；
- 按**任期年化回报**降序取第一，同值按任期更长者优先、再按基金码升序兜底，
  保证同一批输入永远得到同一只基金（可复现）。
  这里用的是任期年化回报，不是累计回报——累计值受任职时长影响，不可比。
- 年化回报必须 **> 0**：黑马榜的代表作要拿得出手，负收益的在管基金不能当门面；
- 没有满足条件的在任段就返回 ``None``，不硬凑一只：诚实降级。
"""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Optional

#: 代表作所需最短任期（天）。一年以上的年化才有参考价值。
MIN_REPRESENTATIVE_DAYS = 365


def pick_representative_fund(rows: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """从规范化任期行里挑代表作，返回原行的浅拷贝 + ``representative_*`` 字段。

    Args:
        rows: :func:`app.services.fundfof_manager_tenure.parse_tenure_payload` 的输出。
            每行需含 ``is_current`` / ``days_in_office`` / ``annualized_return``。

    Returns:
        ``{'fund_code', 'fund_name', 'annualized_return', 'days_in_office'}``；
        没有任何合格在任段时返回 ``None``。
    """
    eligible = [
        row
        for row in rows
        if isinstance(row, dict)
        and row.get('is_current') is True
        and (row.get('days_in_office') or 0) >= MIN_REPRESENTATIVE_DAYS
        and isinstance(row.get('annualized_return'), (int, float))
        and not isinstance(row.get('annualized_return'), bool)
        and float(row['annualized_return']) > 0
    ]
    if not eligible:
        return None
    # min + 取负：年化高者优先、同值任期长者优先、再同值基金码升序（确定性兜底）。
    best = min(
        eligible,
        key=lambda r: (
            -float(r['annualized_return']),
            -(r.get('days_in_office') or 0),
            str(r.get('fund_code') or ''),
        ),
    )
    return {
        'fund_code': str(best.get('fund_code') or ''),
        'fund_name': str(best.get('fund_name') or ''),
        'annualized_return': float(best['annualized_return']),
        'days_in_office': int(best.get('days_in_office') or 0),
    }


# ════════════════════════════════════════════════════════════════════════
# DB 路径（#1864）：经理详情页 / 自选速览抽屉的「代表作」一格
# ════════════════════════════════════════════════════════════════════════
#
# 上面那个 `pick_representative_fund` 吃的是 **fundfof 任期行**（黑马候选预计算用），
# 这里的 `pick_manager_representative` 吃的是**本地库**（在任段 + 类型 + 净值）——
# 两条数据源不同，「哪只算代表作」的**口径必须同一份**，故仍住在同一模块：
#
#   - 只取**权益类**（股票型 / 混合型 / 指数型）——债基/货基当权益经理的门面会被
#     读成「他最好的就是这只」；
#   - **在任且满 1 年**（`MIN_REPRESENTATIVE_DAYS` 与上面同源，不另立常量）；
#   - 排序用**任期区间净值年化**（`(末/首) ** (365/天数) - 1`，取本地 `daily_worth`，
#     优先 `acc_nav`），**零外部请求**；点不足 / 首值非正 → 该候选不参与（不补 0）；
#   - **年化差 ≤ 3pp 时独管优先**：又管共管又管独管时，「差不多好」就选自己独立
#     管的那只（共管期看不出他贡献多少）；超过 3pp 仍按年化排。
#
# ## 为什么按需算、不落表、不做定时任务（owner 2026-12-21 问的「服务器负担」）
#
# - 计算只发生在**有人打开这位经理的详情页 / 速览抽屉**时：1 条在任段查询 +
#   1 条基金/类型查询 + 每只候选最多 2 次索引点查（`(fund_code, date)` 唯一索引
#   + `ORDER BY date LIMIT 1`），候选上限 `MAX_CANDIDATES=20`；
# - 全库 4000+ 位经理**不会同时算**（长尾没人访问），按需读天然只覆盖被看的那几位；
# - 反之若落列 + 定时全量：每轮全库扫一遍，而净值每日变化 ⇒ 算了还得重算，且结论
#   在没人看的经理身上过期。用「谁看谁才算」换掉「算了没人看」；
# - 真出现慢查询再加 `CacheService` 缓存（按 mgr_code + 基准日），这一版不预设。

#: 权益类基金大类（`fund_varieties.name`）—— 口径 1
EQUITY_VARIETIES = ('股票型', '混合型', '指数型')

#: 年化差 ≤ 3pp 时独管优先 —— 口径 4（小数单位，与 `annualized_return` 一致）
CO_MANAGED_GAP = 0.03

#: 参与评选的候选基金上限（与 `manager-profile` 的 `fund_limit` 同量级）
MAX_CANDIDATES = 20

#: 出参 `basis`：口径原文，必须能被前端原样展示（hover 提示）
MANAGER_BASIS = '在任满 1 年 · 只取权益类 · 年化为任期区间净值年化；年化差 ≤3pp 时独管优先'


def _empty_manager_pick() -> Dict[str, Any]:
    """固定出参契约：key 齐全、值空（前端据 `fund_code is None` 整格不渲染）。"""
    return {
        'fund_code': None,
        'fund_name': None,
        'fund_variety': None,
        'start_date': None,
        'tenure_days': None,
        'annualized_return': None,
        'is_co_managed': None,
        'basis': MANAGER_BASIS,
    }


def _nav_annualized(db: Any, fund_code: str, start: 'date', end: 'date') -> Optional[float]:
    """任期区间净值年化；点不足 / 首值非正 / 跨度为 0 → None（不补 0）。

    优先 `acc_nav`（与 `fund_tenure_returns` 同口径），该列不足 2 点才回退
    `unit_nav`。**只取区间两端各一次点查**（走 `(fund_code, date)` 唯一索引，
    `ORDER BY date LIMIT 1`），不物化序列；天数用两端净值点的实际日期算
    （最后一天没有净值时不能把空天算进年化）。
    """
    from app.domains.funds.models import DailyWorth

    for column in (DailyWorth.acc_nav, DailyWorth.unit_nav):
        window = db.query(DailyWorth.date, column).filter(
            DailyWorth.fund_code == fund_code,
            DailyWorth.date >= start,
            DailyWorth.date <= end,
            column.isnot(None),
        )
        head = window.order_by(DailyWorth.date.asc()).first()
        tail = window.order_by(DailyWorth.date.desc()).first()
        if not head or not tail or head[0] == tail[0]:
            continue
        days = (tail[0] - head[0]).days
        if head[1] <= 0 or days <= 0:
            continue
        try:
            return (float(tail[1]) / float(head[1])) ** (365.0 / days) - 1.0
        except (OverflowError, ValueError, ZeroDivisionError):
            return None
    return None


def _my_open_tenures(db: Any, mgr_id: int, base: 'date') -> Dict[int, Any]:
    """该经理**在任**段按基金分桶：`{fund_id: (当前这段起始日, [段...])}`。

    在任判据 = `start_date <= 基准日` 且 `end_date IS NULL`（或未到期）。
    同一基金多段在任时取**最晚**那段起始日（最近这次上任才是「当前任期」）。
    """
    from app.domains.funds.models import ManagerTenure

    rows = (
        db.query(ManagerTenure)
        .filter(
            ManagerTenure.mgr_id == mgr_id,
            ManagerTenure.start_date <= base,
            ManagerTenure.end_date.is_(None) | (ManagerTenure.end_date >= base),
        )
        .all()
    )
    out: Dict[int, Any] = {}
    for row in rows:
        prev = out.get(row.fund_id)
        if prev is None or row.start_date > prev[0]:
            out[row.fund_id] = (row.start_date, [row])
        else:
            prev[1].append(row)
    return out


def _co_managed_funds(db: Any, fund_ids: List[int], base: 'date') -> set:
    """这批基金在基准日**有几位经理同时在任**（>1 即共管）；一次查询批完（不做 N+1）。"""
    from app.domains.funds.models import ManagerTenure

    if not fund_ids:
        return set()
    rows = (
        db.query(ManagerTenure.fund_id, ManagerTenure.mgr_id)
        .filter(
            ManagerTenure.fund_id.in_(fund_ids),
            ManagerTenure.start_date <= base,
            ManagerTenure.end_date.is_(None) | (ManagerTenure.end_date >= base),
        )
        .distinct()
        .all()
    )
    counts: Dict[int, int] = {}
    for fund_id, _mgr_id in rows:
        counts[fund_id] = counts.get(fund_id, 0) + 1
    return {fund_id for fund_id, n in counts.items() if n > 1}


def pick_manager_representative(db: Any, mgr_id: int, as_of: Any = None) -> Optional[Dict[str, Any]]:
    """按四条口径挑代表作；无合格候选返回 None（调用方转空态）。

    排序：先按年化取最高者；若存在**年化落后不超过 `CO_MANAGED_GAP`** 的独管候选，
    改取这些独管候选里年化最高者。同值按任期更长、再按基金码升序兜底（可复现——
    候选池会被 `MAX_CANDIDATES` 截断，截断前必须有定序）。
    """
    from datetime import date as _date

    from app.domains.funds.models import Fund, FundVariety

    base = as_of or _date.today()
    open_tenures = _my_open_tenures(db, mgr_id, base)
    if not open_tenures:
        return None

    rows = (
        db.query(Fund.id, Fund.fund_code, Fund.name, FundVariety.name)
        .outerjoin(FundVariety, FundVariety.id == Fund.fund_variety_id)
        .filter(Fund.id.in_(list(open_tenures)))
        .order_by(Fund.fund_code.asc())
        .all()
    )

    pool: List[Dict[str, Any]] = []
    for fund_id, fund_code, fund_name, variety in rows:
        if variety not in EQUITY_VARIETIES:
            continue
        start = open_tenures[fund_id][0]
        days = (base - start).days
        if days < MIN_REPRESENTATIVE_DAYS:
            continue
        pool.append(
            {
                'fund_id': fund_id,
                'fund_code': fund_code,
                'fund_name': fund_name,
                'fund_variety': variety,
                'start_date': start.isoformat(),
                'tenure_days': days,
                'start': start,
            }
        )
        if len(pool) >= MAX_CANDIDATES:
            break
    if not pool:
        return None

    co_managed = _co_managed_funds(db, [c['fund_id'] for c in pool], base)
    candidates: List[Dict[str, Any]] = []
    for item in pool:
        annualized = _nav_annualized(db, item['fund_code'], item['start'], base)
        if annualized is None:
            continue
        candidates.append(
            {
                'fund_code': item['fund_code'],
                'fund_name': item['fund_name'],
                'fund_variety': item['fund_variety'],
                'start_date': item['start_date'],
                'tenure_days': item['tenure_days'],
                'annualized_return': round(annualized, 6),
                'is_co_managed': item['fund_id'] in co_managed,
                'basis': MANAGER_BASIS,
            }
        )
    if not candidates:
        return None

    def rank(item: Dict[str, Any]) -> Any:
        return (item['annualized_return'], -item['tenure_days'], item['fund_code'])

    best = max(candidates, key=rank)
    solo = [
        c
        for c in candidates
        if not c['is_co_managed'] and best['annualized_return'] - c['annualized_return'] <= CO_MANAGED_GAP
    ]
    return max(solo, key=rank) if solo else best


def build_manager_representative(db: Any, mgr_id: int, as_of: Any = None) -> Dict[str, Any]:
    """出参装配：拿不到 / 算失败 → 固定契约空态（代表作失败不拖垮经理资料主响应）。"""
    try:
        picked = pick_manager_representative(db, mgr_id, as_of=as_of)
    except Exception:  # noqa: BLE001 - 单一字段失败不得让整份经理资料 500
        return _empty_manager_pick()
    return picked or _empty_manager_pick()


__all__ = [
    'CO_MANAGED_GAP',
    'EQUITY_VARIETIES',
    'MANAGER_BASIS',
    'MAX_CANDIDATES',
    'MIN_REPRESENTATIVE_DAYS',
    'build_manager_representative',
    'pick_manager_representative',
    'pick_representative_fund',
]
