# -*- coding: utf-8 -*-
"""经理评分批量预取（华泰评分，系统 Key，月度滚动，默认无每日上限）。

设计见 ``docs/working-notes/manager-score-batch-prefetch-2026-12-27.md``。

## 为什么需要它

已落库的华泰经理评分约 1%（46 / 4,452）——都是用户点开详情页时按需懒加载的。
要把评分做成可分析的数据底座，就得**全量铺库**：华泰上游**已确认无每日调用配额**
（2026-12-30 用户确认；旧的「500/日」「每日 ≤300 次」口径作废），故默认
``BATCH_DAILY_CAP=None``（无每日上限，一轮可把全部到期候选铺满），仍受
:mod:`usage_ledger` 的调用计数观测与 ``etf_connectors/base.py`` 的 ≥3 秒调用间隔约束。

- ``daily_cap`` 显式传 int 时行为与旧版一致（本地预算兜底 + 未知内码需 2 次预算）；
- 每人刷新间隔 ``REFRESH_DAYS=30`` 天（月度滚动）：上次成功 30 天内不再到期
  ⇒「第一天跑过的第二天不跑」由状态表自然保证；
- 失败/空结果也有状态与冷却（写入 ``manager_score_fetch_state``），不反复重试：
  空结果（已离任/暂无评分）与 resolve 歧义冷却 7 天、临时失败 1 天（次日重试），
  **公司变更（``company_sig`` 不同）立即解除冷却**（经理换公司后可重试）。

## 候选排序

从未抓优先（组 0），其次到期刷新/重试（组 1）；组内按 ``managers.sum_scale`` 降序
（规模缺失/离任者 NULL 排最后）。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from loguru import logger

from app.core.time_utils import as_shanghai, now_shanghai
from app.services.manager import manager_score as score
from app.services.manager import manager_score_sources as sources
from app.services.manager.manager_code import bare_manager_code

PROVIDER = 'htbr'
#: 每日批量预取上限（次调用）；``None`` = 无每日上限（2026-12-30 确认上游无每日配额）。
#: 常量名保留，避免外部引用断掉；显式传 int 时旧行为不变。
BATCH_DAILY_CAP: Optional[int] = None
#: 每人刷新间隔（天）：上次成功满 30 天后才再次到期（月度滚动）
REFRESH_DAYS = 30
#: 冷却（天）：空结果（已离任/暂无评分）与 resolve 歧义 7 天；临时失败 1 天（次日重试）
COOLDOWN_EMPTY_DAYS = 7
COOLDOWN_AMBIGUOUS_DAYS = 7
COOLDOWN_ERROR_DAYS = 1
_COOLDOWN_DAYS = {
    'empty': COOLDOWN_EMPTY_DAYS,
    'ambiguous': COOLDOWN_AMBIGUOUS_DAYS,
    'error': COOLDOWN_ERROR_DAYS,
}
_MESSAGE_LIMIT = 120


@dataclass
class _Candidate:
    mgr_code: str
    name: str
    company: str
    group: int
    scale: Optional[float]
    state: Any


@dataclass
class _Outcome:
    status: str  # ok / empty / ambiguous / error
    message: Optional[str] = None
    personal_code: Optional[str] = None
    calls: int = 0  # 本次尝试消耗的上游调用次数（本地预算兜底，与台账取较小值）


def _company_names(db: Any) -> Dict[int, str]:
    from app.domains.funds.models import FundCompany

    rows = db.query(FundCompany.id, FundCompany.name).all()
    return {r[0]: (r[1] or '').strip() for r in rows if r[0] is not None}


def _states(db: Any, provider: str) -> Dict[str, Any]:
    from app.domains.funds.models import ManagerScoreFetchState

    return {r.mgr_code: r for r in db.query(ManagerScoreFetchState).filter_by(provider=provider).all()}


def _is_due(state: Any, now: datetime, company: str) -> Optional[int]:
    """到期返回分组（0 从未抓 / 1 到期刷新或重试），未到期返回 None。"""
    if state is None:
        return 0
    retry_at = as_shanghai(state.next_retry_at)
    if retry_at is not None and retry_at > now:
        # 冷却中：仅「上次非 ok 且公司已变更」可提前解除（经理换公司后再试）
        if state.last_status != 'ok' and (state.company_sig or '') != (company or ''):
            return 1
        return None
    last_ok = as_shanghai(state.last_success_at)
    if last_ok is None or (now - last_ok) >= timedelta(days=REFRESH_DAYS):
        return 1
    return None


def _pick_candidates(db: Any, provider: str, now: datetime) -> List[_Candidate]:
    from app.domains.funds.models import Manager

    companies = _company_names(db)
    states = _states(db, provider)
    out: List[_Candidate] = []
    for mgr in db.query(Manager.mgr_code, Manager.name, Manager.company_id, Manager.sum_scale).all():
        code = bare_manager_code(mgr.mgr_code)
        if not code:
            continue
        company = companies.get(mgr.company_id, '') if mgr.company_id is not None else ''
        state = states.get(code)
        group = _is_due(state, now, company)
        if group is None:
            continue
        out.append(
            _Candidate(
                mgr_code=code,
                name=(mgr.name or '').strip(),
                company=company,
                group=group,
                scale=mgr.sum_scale,
                state=state,
            )
        )
    # 从未抓优先 → 规模大优先（NULL 排最后）→ 同规模按 code 稳定排序
    out.sort(key=lambda c: (c.group, 0 if c.scale is not None else 1, -(c.scale or 0.0), c.mgr_code))
    return out


def _known_personal_code(db: Any, state: Any, mgr_code: str) -> Optional[str]:
    """已解析的华泰内码：状态行优先，其次当前快照 payload（省一次 resolve）。"""
    if state is not None and state.last_personal_code:
        return str(state.last_personal_code)
    cached = score._load_row(db, mgr_code, PROVIDER)
    payload = cached.payload_json if cached is not None and isinstance(cached.payload_json, dict) else {}
    code = payload.get('personal_code')
    return str(code) if code else None


def _resolve_code(cand: _Candidate, db: Any) -> Dict[str, Any]:
    """姓名(+公司) → 华泰 personalCode（系统 Key；缓存优先，唯一命中才返回）。"""
    from app.services.etf_connectors import external_id

    try:
        return external_id.resolve_manager(db, cand.name, cand.company or None, user_id=None)
    except Exception as exc:  # noqa: BLE001 - 上游/网络异常统一成 error 状态
        return {'_error': f'华泰经理解析失败：{type(exc).__name__}'}


def _attempt(db: Any, cand: _Candidate) -> _Outcome:
    """对单个候选做一次抓取（resolve + image）并落库。"""
    code = _known_personal_code(db, cand.state, cand.mgr_code)
    calls = 0
    if not code:
        result = _resolve_code(cand, db)
        if '_error' in result:
            return _Outcome('error', result['_error'], calls=1)
        resolve_calls = 0 if result.get('fromCache') else 1
        raw_code = result.get('personalCode')
        if not raw_code:
            return _Outcome('ambiguous', '华泰未匹配到该经理（重名或未收录）', calls=resolve_calls)
        code = str(raw_code)
        calls = resolve_calls
    calls += 1  # image 调用（尝试即计次）
    try:
        payload = sources.fetch_htbr(None, personal_code=code)
    except sources.ManagerScoreSourceError as exc:
        kind = 'empty' if exc.kind == 'empty' else 'error'
        return _Outcome(kind, str(exc), code, calls)
    except Exception as exc:  # noqa: BLE001 - 其它异常按临时失败（1 天冷却）
        return _Outcome('error', f'华泰经理评分获取失败：{type(exc).__name__}', code, calls)
    score._persist(db, cand.mgr_code, PROVIDER, payload)
    return _Outcome('ok', None, code, calls)


def _save_state(db: Any, cand: _Candidate, outcome: _Outcome, now: datetime) -> None:
    from app.domains.funds.models import ManagerScoreFetchState

    row = cand.state
    if row is None:
        row = ManagerScoreFetchState(mgr_code=cand.mgr_code, provider=PROVIDER, fail_count=0)
        db.add(row)
    row.last_attempt_at = now
    row.last_status = outcome.status
    row.last_message = (outcome.message or '')[:_MESSAGE_LIMIT] or None
    row.company_sig = cand.company or None
    if outcome.personal_code:
        row.last_personal_code = outcome.personal_code
    if outcome.status == 'ok':
        row.last_success_at = now
        row.fail_count = 0
        row.next_retry_at = None
    else:
        row.fail_count = int(row.fail_count or 0) + 1
        row.next_retry_at = now + timedelta(days=_COOLDOWN_DAYS.get(outcome.status, COOLDOWN_ERROR_DAYS))
    db.commit()


def _budget(db: Any, provider: str, daily_cap: Optional[int]) -> Optional[int]:
    from app.services.etf_connectors import usage_ledger

    return usage_ledger.remaining_budget(db, provider, daily_cap=daily_cap)


def run_prefetch(
    db: Any,
    *,
    provider: str = PROVIDER,
    daily_cap: Optional[int] = BATCH_DAILY_CAP,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    """跑一轮批量预取（``daily_cap=None`` = 无每日上限；显式 int 则最多那么多次调用）。"""
    stamp = now or now_shanghai()
    stats: Dict[str, Any] = {
        'budget': 0,
        'attempted': 0,
        'ok': 0,
        'empty': 0,
        'ambiguous': 0,
        'error': 0,
    }
    candidates = _pick_candidates(db, provider, stamp)
    # 结束只读事务：之后读 calls_today 要看到其它会话刚落账的 provider_daily_usage
    db.commit()
    if not candidates:
        logger.info('[manager_score_prefetch] 无到期候选（全员 30 天内已刷新 / 冷却中）')
        return stats

    spent = 0

    def _effective_budget() -> Optional[int]:
        # 无每日上限时直接 None；有限额时取台账剩余与本地已花的较小值
        if daily_cap is None:
            return None
        return max(0, min(_budget(db, provider, daily_cap), daily_cap - spent))

    budget = _effective_budget()
    stats['budget'] = budget
    logger.info(f'[manager_score_prefetch] 到期候选 {len(candidates)} 人，本轮调用预算 {budget}')
    for cand in candidates:
        if budget is not None and budget <= 0:
            break
        if budget is not None and _known_personal_code(db, cand.state, cand.mgr_code) is None and budget < 2:
            # 未知内码需 resolve + image 两次；只剩 1 次预算时不发起半个候选
            break
        outcome = _attempt(db, cand)
        _save_state(db, cand, outcome, stamp)
        spent += outcome.calls
        stats['attempted'] += 1
        stats[outcome.status] = stats.get(outcome.status, 0) + 1
        budget = _effective_budget()
        stats['budget'] = budget
    logger.info(f'[manager_score_prefetch] 完成：{stats}')
    return stats


__all__ = [
    'PROVIDER',
    'BATCH_DAILY_CAP',
    'REFRESH_DAYS',
    'COOLDOWN_EMPTY_DAYS',
    'COOLDOWN_AMBIGUOUS_DAYS',
    'COOLDOWN_ERROR_DAYS',
    'run_prefetch',
]
