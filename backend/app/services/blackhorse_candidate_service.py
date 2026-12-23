# -*- coding: utf-8 -*-
"""黑马基金经理候选池：筛选口径（纯函数）+ 只读缓存出口（#3718）。

## 数据准入四问（AGENTS.md 强制）

1. **谁在用**：探市「黑马候选」面板；后续经理详情页复用同一份代表作逻辑；
2. **什么场景**：免登录探市页想「反向发现」管着中小规模基金、任期年化却明显跑赢
   同行的经理；
3. **缺了会怎样**：honest 空态「暂无候选」，不影响记账与温度等核心功能；
4. **成本**：预计算 job 最多 ``MAX_LOCAL_POOL`` 位经理 × 一次 fundfof 请求，
   季度刷新；请求路径只读 ``blackhorse_candidates`` 一张表，零外部请求。

## 口径（不要换成 best_return）

主信号 = **任期年化回报中位数**：每段任期先按
``(1+RETURN_IN_OFFICE)^(365/DAYS_IN_OFFICE)-1`` 折年化，再取中位数。
``managers.best_return`` 是累计值、口径不可比（取决于哪只基金赶上好行情），
已被 owner 明确否决，仅作审计参考、不参与排序。

门槛（模块常量，便于调参且有测试钉住）：

- ``MIN_TENURE_DAYS=365``：不足一年的年化被短期波动放大；
- ``MIN_TENURE_COUNT=3``：至少 3 段可比任期，避免单只基金运气；
- ``MIN_MEDIAN_ANNUALIZED=0.08``：8% 下限。实测中位数于洋 ~11.3% 过关，
  张坤 ~4.1% 落选——「业绩确实要好一点」是硬门槛，不凑数；
- ``MAX_SUM_SCALE=50``（亿）：本地库中位数 23.5、p75 99.6，取中间档作中小规模上界；
- ``MIN_APPOINTMENT_YEARS=3``：入行不足 3 年不足以形成可比轨迹。

粗筛分层（2026-12-17 修正）：原来按规模升序只取 400 位，末位规模仅约 p9，
等于把中高价档整段截掉，是**样本截断偏差**而非幸存者偏差。现在把符合上述
基本条件的经理按规模三分位分成小/中/高三层，每层取相同名额、层内按
``appointment_date asc, id asc`` 稳定抽样；同时把上界放宽到 100 亿，避免把
杨宗昌（约 269 亿）这类高质量中大Managers误挡在门外。全档都无候选时仍诚实空态。
"""

from __future__ import annotations

import json
import statistics
from datetime import date, timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.time_utils import today_shanghai
from app.domains.funds.models import BlackhorseCandidate, FundCompany, Manager
from app.services.manager.representative_fund import pick_representative_fund

MIN_TENURE_DAYS = 365
MIN_TENURE_COUNT = 3
MIN_MEDIAN_ANNUALIZED = 0.08
MAX_SUM_SCALE = 100.0
MIN_APPOINTMENT_YEARS = 3
MAX_LOCAL_POOL = 400
POOL_TIERS = 3
MAX_DISPLAY = 300
#: 季度刷新 + 一周缓冲；超过即标 stale，但旧快照仍展示（不误删、不造数）。
STALE_DAYS = 100

EMPTY_MESSAGE = '暂无候选'


def _comparable_rows(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """满一年、年化可比（排除 bool）的任期行；中位数与占比共用同一口径。"""
    return [
        row
        for row in rows
        if isinstance(row, dict)
        and (row.get('days_in_office') or 0) >= MIN_TENURE_DAYS
        and isinstance(row.get('annualized_return'), (int, float))
        and not isinstance(row.get('annualized_return'), bool)
    ]


def median_annualized(rows: List[Dict[str, Any]]) -> Optional[float]:
    """从规范化任期行取「满一年且有回报」的年化中位数；样本不足返回 None。"""
    values = [float(row['annualized_return']) for row in _comparable_rows(rows)]
    if len(values) < MIN_TENURE_COUNT:
        return None
    return statistics.median(values)


def build_candidate(manager: Dict[str, Any], rows: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """把一位经理的任期行过门槛 → 候选快照行；任何一项不过关都返回 None。

    ``manager`` 需含 ``mgr_id / manager_name / company_name / sum_scale``。
    代表作由共享函数 :func:`pick_representative_fund` 给出——它必须是「在管且满一年」
    的那只，否则宁可不展示代表作也不拿历史基金顶替。
    """
    median = median_annualized(rows)
    if median is None or median < MIN_MEDIAN_ANNUALIZED:
        return None
    representative = pick_representative_fund(rows)
    if representative is None:
        return None
    return {
        'mgr_id': manager['mgr_id'],
        'manager_name': manager.get('manager_name') or '',
        'company_name': manager.get('company_name') or '',
        'sum_scale': manager.get('sum_scale'),
        'median_annualized_return': median,
        'tenure_count': len(_comparable_rows(rows)),
        'passed_tenure_ratio': sum(
            1 for row in _comparable_rows(rows) if float(row['annualized_return']) >= MIN_MEDIAN_ANNUALIZED
        )
        / len(_comparable_rows(rows)),
        'representative_fund_code': representative['fund_code'],
        'representative_fund_name': representative['fund_name'],
        'representative_annualized_return': representative['annualized_return'],
        'representative_days': representative['days_in_office'],
    }


def select_local_pool(db: Session, today: Optional[date] = None, limit: int = MAX_LOCAL_POOL) -> List[Dict[str, Any]]:
    """本地粗筛：按管理规模分层抽样，避免过度偏向超小规模样本。

    符合「入行满 3 年 + 有规模数据」的经理按规模分成 ``POOL_TIERS`` 层，
    每层各取 ``limit // POOL_TIERS`` 位（余数给高层），层内按入行日期、
    id 排序保证稳定可复现。绝不按规模升序取满 400——那会让第 400 位只有
    约 p9 规模，中高价档整段消失。空池语义仍是「跳过」，不取全库。
    """
    base = today or today_shanghai()
    cutoff = base - timedelta(days=MIN_APPOINTMENT_YEARS * 365)
    rows = (
        db.query(Manager.id, Manager.name, Manager.sum_scale, FundCompany.name)
        .outerjoin(FundCompany, Manager.company_id == FundCompany.id)
        .filter(
            Manager.sum_scale.isnot(None),
            Manager.sum_scale > 0,
            Manager.sum_scale <= MAX_SUM_SCALE,
            Manager.appointment_date.isnot(None),
            Manager.appointment_date <= cutoff,
        )
        .order_by(Manager.sum_scale.asc(), Manager.appointment_date.asc(), Manager.id.asc())
        .all()
    )
    if not rows:
        return []
    per_tier, remainder = divmod(limit, POOL_TIERS)
    picked: List[Dict[str, Any]] = []
    for tier in range(POOL_TIERS):
        start = len(rows) * tier // POOL_TIERS
        end = len(rows) * (tier + 1) // POOL_TIERS
        quota = per_tier + (1 if tier == POOL_TIERS - 1 else 0) + (1 if tier < remainder else 0)
        for mgr_id, name, sum_scale, company in rows[start:end][:quota]:
            picked.append(
                {
                    'mgr_id': mgr_id,
                    'manager_name': name,
                    'sum_scale': sum_scale,
                    'company_name': company or '',
                    'scale_tier': tier + 1,
                }
            )
    return picked


def _parse_health_flags(raw: object) -> List[str]:
    """快照中的 JSON 数组字符串 → 前端直接可用的标签数组；坏数据降级为空。"""
    if not raw:
        return []
    try:
        value = json.loads(raw) if isinstance(raw, str) else raw
    except (TypeError, ValueError):
        return []
    return [str(item) for item in value] if isinstance(value, list) else []


def _score_badges(db: Session, mgr_ids: List[int]) -> Dict[int, Dict[str, Any]]:
    """读本地已持久化的华泰经理评分（只读，零外部请求）；没有评分不造数。

    黑马候选池是**季度**刷新，与经理评分「持久化、不过期」的节奏匹配，故可接入；
    而基金池优选 13 榜是**每日**快照，不接评分（每天重拉会烧用户额度，见
    docs/working-notes/manager-score-2026-12-22.md）。
    评分只在用户连接华泰且访问过该经理详情页时才会落库，故大多数候选没有评分 → 缺席。
    """
    from app.domains.funds.models import Manager, ManagerScore

    if not mgr_ids:
        return {}
    code_by_id = dict(db.query(Manager.id, Manager.mgr_code).filter(Manager.id.in_(mgr_ids)).all())
    codes = [code for code in code_by_id.values() if code]
    if not codes:
        return {}
    rows = db.query(ManagerScore).filter(ManagerScore.provider == 'htbr', ManagerScore.mgr_code.in_(codes)).all()
    badge_by_code: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        payload = row.payload_json if isinstance(row.payload_json, dict) else {}
        dims = payload.get('dimensions') if isinstance(payload.get('dimensions'), list) else []
        overall = next((d for d in dims if isinstance(d, dict) and d.get('key') == 'overall'), None)
        if not overall or overall.get('percent') is None:
            continue
        badge_by_code[row.mgr_code] = {
            'provider': 'htbr',
            'overall_percent': overall['percent'],
            'as_of': row.as_of,
        }
    return {mgr_id: badge_by_code[code] for mgr_id, code in code_by_id.items() if code in badge_by_code}


def resolve_blackhorse_candidates(db: Session, today: Optional[date] = None) -> Dict[str, Any]:
    """只读 ``MAX(as_of)`` 那批候选快照；无数据返回「暂无候选」语义，不造 0。

    契约：``{'as_of': str|None, 'stale': bool, 'empty_message': str,
    'candidates': [...]}``。``candidates`` 每项含经理维度 + ``representative`` 子对象，
    字段名与前端 API 类型严格一致。
    """
    latest = db.query(func.max(BlackhorseCandidate.as_of)).scalar()
    if latest is None:
        return {'as_of': None, 'stale': True, 'empty_message': EMPTY_MESSAGE, 'candidates': []}

    rows = (
        db.query(BlackhorseCandidate)
        .filter(BlackhorseCandidate.as_of == latest)
        .order_by(
            BlackhorseCandidate.median_annualized_return.desc(),
            BlackhorseCandidate.mgr_id.asc(),
        )
        .limit(MAX_DISPLAY)
        .all()
    )
    # 前端经理名跳详情页要用 MGR_<mgr_code>；快照只存 mgr_id，读时按主键补一次
    # （一次 in 查询，零外部请求）。
    mgr_ids = [row.mgr_id for row in rows]
    mgr_codes = dict(db.query(Manager.id, Manager.mgr_code).filter(Manager.id.in_(mgr_ids)).all()) if mgr_ids else {}
    badges = _score_badges(db, mgr_ids)
    candidates = [
        {
            'manager_name': row.manager_name,
            'mgr_code': mgr_codes.get(row.mgr_id),
            'company_name': row.company_name,
            'sum_scale': row.sum_scale,
            'median_annualized_return': row.median_annualized_return,
            'tenure_count': row.tenure_count,
            'passed_tenure_ratio': getattr(row, 'passed_tenure_ratio', None),
            # 华泰经理评分（本地持久化快照，只读；无评分时为 None，前端显示「—」）
            'score': badges.get(row.mgr_id),
            'representative': {
                'fund_code': row.representative_fund_code,
                'fund_name': row.representative_fund_name,
                'annualized_return': row.representative_annualized_return,
                'days_in_office': row.representative_days,
                'max_drawdown_1y': getattr(row, 'representative_max_drawdown_1y', None),
                'latest_scale': getattr(row, 'representative_latest_scale', None),
                'scale_change_ratio': getattr(row, 'representative_scale_change', None),
                'health_flags': _parse_health_flags(getattr(row, 'representative_health_flags', None)),
            },
        }
        for row in rows
        if row.median_annualized_return is not None
    ]
    base = today or today_shanghai()
    stale_days = (base - latest).days if isinstance(latest, date) else 0
    return {
        'as_of': str(latest),
        'stale': stale_days > STALE_DAYS,
        'empty_message': EMPTY_MESSAGE if not candidates else '',
        'candidates': candidates,
    }


__all__ = [
    'EMPTY_MESSAGE',
    'MAX_LOCAL_POOL',
    'MAX_SUM_SCALE',
    'POOL_TIERS',
    'STALE_DAYS',
    'build_candidate',
    'median_annualized',
    'resolve_blackhorse_candidates',
    'select_local_pool',
]
