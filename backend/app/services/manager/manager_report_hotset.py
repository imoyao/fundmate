# -*- coding: utf-8 -*-
"""经理深度报告热集动态表与离线预生成（#4150，设计稿 §6）。

## 热集定义（关注度 ∩ 数据完备，明确不按收益率排序）

三个可量化维度，全部来自本地库：
1. **稳定性代理**：在管规模 + 在管产品数 + 任职年限（不随短期业绩抖，冷启动锚）；
2. **数据完备度**：事实缓存 / 评分快照 / 说与做快照覆盖——决定报告能否写得出来；
3. **站内行为**：自选中的经理 symbol 频次（冷启动零行为时权重为 0，不因空表而空集）。

每周重算动态表 ``manager_report_hotset``，不硬编码名单；离线预生成消费热集，命中
``manager_narrative_cache`` 直接秒读，未命中才用系统 Key 补写缓存（有每日预算上限、
不扣任何用户配额、QC 不过不落缓存）。
"""

from __future__ import annotations

import math
from datetime import datetime
from typing import Any, Dict, List, Optional

from loguru import logger
from sqlalchemy import func

from app.core.time_utils import now_shanghai
from app.domains.funds.models import (
    FundManager,
    Manager,
    ManagerAnalysisCache,
    ManagerSayDoCache,
    ManagerScore,
)
from app.domains.watchlist.models import WatchlistItem
from app.models.manager_report_hotset import ManagerReportHotset
from app.services.ai_recognizer import llm
from app.services.manager import manager_deep_analysis, manager_narrative, manager_narrative_generate
from app.services.manager.manager_code import bare_manager_code

HOTSET_SIZE = 20
HOTSET_LLM_CAP = 10
HOTSET_LEGS = 'default'


def week_key(now: Optional[datetime] = None) -> str:
    """ISO 周标识 YYYY-Www（周重算的幂等键）。"""
    d = (now or now_shanghai()).date()
    year, week, _ = d.isocalendar()
    return f'{year}-W{week:02d}'


def _stability_inputs(db) -> Dict[str, Dict[str, float]]:
    """规模 / 在管产品数 / 任职年限（不含任何收益率字段）。"""
    today = now_shanghai().date()
    out: Dict[str, Dict[str, float]] = {}
    for code, scale, appointed in db.query(Manager.mgr_code, Manager.sum_scale, Manager.appointment_date).all():
        if not code:
            continue
        years = max(0.0, (today - appointed).days / 365.25) if appointed else 0.0
        out[code] = {'scale': float(scale or 0.0), 'funds': 0.0, 'years': years}
    for code, count in (
        db.query(Manager.mgr_code, func.count(FundManager.fund_id))
        .join(FundManager, FundManager.mgr_id == Manager.id)
        .group_by(Manager.mgr_code)
        .all()
    ):
        if code in out:
            out[code]['funds'] = float(count or 0)
    return out


def _completeness_inputs(db) -> Dict[str, float]:
    """事实缓存 / 评分快照 / 说与做快照三源覆盖度（0~1）。"""
    coverage: Dict[str, float] = {}
    for (code,) in db.query(ManagerAnalysisCache.mgr_code).distinct().all():
        coverage[code] = coverage.get(code, 0.0) + 0.5
    for (code,) in db.query(ManagerScore.mgr_code).distinct().all():
        coverage[code] = coverage.get(code, 0.0) + 0.25
    for (code,) in db.query(ManagerSayDoCache.mgr_code).distinct().all():
        coverage[code] = coverage.get(code, 0.0) + 0.25
    return coverage


def _behavior_inputs(db) -> Dict[str, int]:
    """自选池中的经理频次（站内行为代理；冷启动可为空）。

    按 `asset_type='manager'` 判经理、`bare_manager_code` 剥前缀归一——**不按 symbol 的
    `MGR_` 前缀筛**：前缀只是 symbol 写法，一旦自选里的经理 symbol 迁成裸码，前缀判据会让
    行为维度**永远为 0**（且不报错：权重悄悄退回冷启动的 60/40，看板上看不出异常）。
    口径与 `manager_fund_scope.watchlist_manager_codes` / `manager_cache_prune` 一致。
    """
    counts: Dict[str, int] = {}
    rows = db.query(WatchlistItem.symbol).filter(func.lower(WatchlistItem.asset_type) == 'manager').all()
    for (symbol,) in rows:
        code = bare_manager_code(symbol)
        if code:
            counts[code] = counts.get(code, 0) + 1
    return counts


def _stability_score(item: Dict[str, float]) -> float:
    scale = math.log1p(max(0.0, item['scale'])) / math.log1p(1000.0)
    funds = math.log1p(max(0.0, item['funds'])) / math.log1p(50.0)
    years = min(1.0, max(0.0, item['years']) / 15.0)
    return round(min(1.0, 0.45 * scale + 0.35 * funds + 0.20 * years), 6)


def compute_hotset(db, *, limit: int = HOTSET_SIZE, now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    """重算本周热集并落库；返回结果按综合分降序，**不含收益率排序项**。"""
    stability = _stability_inputs(db)
    completeness = _completeness_inputs(db)
    behavior = _behavior_inputs(db)
    max_behavior = max(behavior.values(), default=0)
    wk = week_key(now)

    scored: List[Dict[str, Any]] = []
    for code, s_item in stability.items():
        s_score = _stability_score(s_item)
        c_score = min(1.0, completeness.get(code, 0.0))
        b_score = round(behavior.get(code, 0) / max_behavior, 6) if max_behavior else 0.0
        # 冷启动用 2+3；有行为数据后叠加行为维度（比例 45/35/20）
        if max_behavior:
            total = 0.45 * s_score + 0.35 * c_score + 0.20 * b_score
        else:
            total = 0.60 * s_score + 0.40 * c_score
        scored.append(
            {
                'mgr_code': code,
                'week_key': wk,
                'score': round(total, 6),
                'stability_score': s_score,
                'completeness_score': c_score,
                'behavior_score': b_score,
                'reasons_json': {
                    'scale': round(s_item['scale'], 2),
                    'fund_count': int(s_item['funds']),
                    'tenure_years': round(s_item['years'], 1),
                    'has_facts': c_score >= 0.5,
                    'behavior_hits': behavior.get(code, 0),
                },
            }
        )
    scored.sort(key=lambda row: (-row['score'], row['mgr_code']))
    picked = scored[: max(1, limit)]

    db.query(ManagerReportHotset).delete(synchronize_session=False)
    for row in picked:
        db.add(ManagerReportHotset(**row))
    db.commit()
    logger.info(f'[manager_report_hotset] 重算完成 week={wk} 候选={len(scored)} 热集={len(picked)}')
    return picked


def pregenerate_hotset(db, *, cap: int = HOTSET_LLM_CAP, call_llm_fn=None) -> Dict[str, int]:
    """离线预生成热集叙事缓存（系统 Key、不扣用户配额、QC 不过不落缓存）。"""
    stats = {'hotset': 0, 'cached': 0, 'generated': 0, 'degraded': 0, 'error': 0}
    rows = db.query(ManagerReportHotset).order_by(ManagerReportHotset.score.desc()).all()
    stats['hotset'] = len(rows)
    prompt_version = manager_narrative.PROMPT_VERSION
    for row in rows:
        if stats['generated'] >= cap:
            break
        try:
            fact_bundle = manager_deep_analysis.build_manager_deep_analysis(db, row.mgr_code, legs=HOTSET_LEGS)
            if not fact_bundle:
                stats['error'] += 1
                continue
            fingerprint = fact_bundle.get('fact_fingerprint')
            if not fingerprint:
                stats['error'] += 1
                continue
            cached = manager_narrative_generate.get_cached_narrative(
                db, row.mgr_code, HOTSET_LEGS, fingerprint, prompt_version
            )
            if cached is not None:
                stats['cached'] += 1
                continue
            payload = manager_narrative_generate.invoke_and_parse(
                fact_bundle,
                fact_fingerprint=fingerprint,
                legs=HOTSET_LEGS,
                prompt_version=prompt_version,
                invoke=call_llm_fn or llm.call_llm,
            )
            manager_narrative_generate.save_narrative_cache(
                db, row.mgr_code, HOTSET_LEGS, fingerprint, prompt_version, payload
            )
            stats['generated'] += 1
        except manager_narrative.NarrativeQCError:
            stats['degraded'] += 1
        except Exception as exc:  # noqa: BLE001 - 单只失败不影响热集其余经理
            stats['error'] += 1
            logger.warning(f'[manager_report_hotset] {row.mgr_code} 预生成失败：{exc}')
    return stats
