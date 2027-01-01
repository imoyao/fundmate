# -*- coding: utf-8 -*-
"""基金经理横向对比（2–4 位并排）+ 经理级风格漂移（#1945 · #1941 P1）。

## 回答什么问题

「这几位经理放在一起长什么样」——风格 DNA、代表作业绩与风险、代表作重仓重叠度、
管理规模与从业资历并排，以及**经经理级**（按代表作基金）的风格序列看主导风格有没有漂移。
此前只有 1:1 的**基金**对比（``services/fund/fund_compare.py``），经理之间没有对照出口。

## 口径（全部复用既有真相源，不新造第二份）

| 块 | 来源 | 说明 |
|---|---|---|
| 代表作 | ``manager_representative.select_representative_candidate`` | 与经理详情页、重仓、黑马榜同一份选择判据（#1864） |
| 风格 DNA | ``manager_holdings.build_manager_holdings`` 的 ``style_labels`` | 与详情页同一端点、同一批持仓、同一阈值 |
| 业绩与风险 | ``fund_compare._risk_snapshot`` | 与基金对比抽屉读同一张 ``fund_risk_metrics`` 快照、同一口径版本 |
| 同类分位 | ``fund_risk_ranking.peer_percentiles_for`` | 同类样本 < 5 的指标缺席（不猜） |
| 重仓重叠 | ``holding_overlap._load_fund_details`` + ``_pair_detail`` | 同一套 ``full`` 优先口径与 ``basis`` 不混算规则 |
| 风格漂移 | ``fund_style_service.get_fund_style_history`` | 月度风格箱序列，主导风格按上游暴露值最大项 |

**经理级风格漂移只看代表作基金**：把在管基金加权聚合需要「每只基金在总规模里的权重」，
那份权重未落库；拿等权平均凑一个「经理级风格箱」等于造数字。代表作是唯一能被复核的单点
（与 ``style_labels`` 同源同期），故漂移序列直接取它的月度风格箱。

## 合规边界（D112）

只给**事实与数值**，不排序、不计「胜出项数」、不出「谁更好 / 该换谁」这类方向性结论；
``metric_directions`` 只说明「这个指标数值大是更好还是更差」（来自
``fund_risk_ranking.SORTABLE_METRICS`` 那一份权威表），是**指标含义**而不是**评价结论**。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.services.fund.fund_style_service import _dominant_of, _order_styles, get_fund_style_history
from app.services.holding.holding_overlap import _Fund, _load_fund_details, _pair_detail
from app.services.manager.manager_code import bare_manager_code
from app.services.manager.manager_holdings import build_manager_holdings
from app.services.manager.manager_representative import build_manager_representative
from app.services.manager.tenure_display import build_return_display, build_scale_display, build_tenure_display

#: 参与对比的经理人数区间（1:1 已有基金对比，经理间隔 ≤4 才排得进一屏）
MIN_MANAGERS = 2
MAX_MANAGERS = 4

#: 漂移序列下发的时点数上限（月度 → 约 1 年；全序列只用来算切换次数）
DRIFT_POINT_CAP = 12
#: 取历史时点数（与 `get_fund_style_history` 默认 60 一致，约 5 年）
DRIFT_HISTORY_LIMIT = 60

#: 两两重叠里展示的共同重仓条数上限
OVERLAP_TOP_HOLDINGS = 5

SOURCE = 'managers / fund_managers / fund_holdings / fund_risk_metrics / fund_style_exposures'
DISCLAIMER = '客观参考，非投资建议'

CAVEATS = (
    '同一只基金的多位共管经理共享同一份代表作业绩与持仓，对比结果会重合。',
    '重仓重叠度只在两边的披露口径相同时计算（季报前十大 / 半年报全量不混算）。',
    '「—」表示该项缺数据或算不出，不是 0，也不代表该项更差。',
    '华泰综合评分是上游（恒生聚源）同类基金池的百分位记录，非自算分数，时点以 as_of 为准。',
)


def normalize_codes(raw: Any) -> List[str]:
    """入参归一：逗号分隔（或序列）→ 裸 ``mgr_code`` 列表（去重、保序）。

    两种写法都吃：``a,b`` 与 ``['a', 'b']``；``MGR_`` 前缀与大写由
    :func:`bare_manager_code` 收口（与 ``manager-profile`` 同一份归一）。
    人数不在 ``[2, 4]`` 时抛 ``ValueError``（由视图转 400）。
    """
    if isinstance(raw, str):
        items: Sequence[str] = raw.split(',')
    elif isinstance(raw, (list, tuple)):
        items = list(raw)
    else:
        items = []

    codes: List[str] = []
    for item in items:
        code = bare_manager_code(item if isinstance(item, str) else '')
        if code and code not in codes:
            codes.append(code)

    if len(codes) < MIN_MANAGERS:
        raise ValueError(f'至少需要 {MIN_MANAGERS} 位经理（mgr_codes 用逗号分隔）')
    if len(codes) > MAX_MANAGERS:
        raise ValueError(f'最多对比 {MAX_MANAGERS} 位经理，收到 {len(codes)} 位')
    return codes


def _style_drift(db: Session, fund_code: Optional[str]) -> Dict[str, Any]:
    """代表作基金的风格箱月度序列 → 主导风格切换事实（无序列即 unavailable）。"""
    empty: Dict[str, Any] = {
        'available': False,
        'reason': None,
        'fund_code': fund_code,
        'point_count': 0,
        'first_period': None,
        'latest_period': None,
        'first_dominant': None,
        'latest_dominant': None,
        'switch_count': 0,
        'switched': False,
        'series': [],
    }
    if not fund_code:
        empty['reason'] = '该经理无代表作基金，无法读取风格序列'
        return empty

    history = get_fund_style_history(db, fund_code, limit=DRIFT_HISTORY_LIMIT)
    points = history.get('points') or []
    # 序列按时间升序算「相邻时点是否换过主导风格」
    ordered: List[Tuple[str, Optional[str]]] = []
    for point in sorted(points, key=lambda p: p.get('stat_date') or ''):
        styles = point.get('styles') or {}
        dominant = _dominant_of(_order_styles(list(styles.items())))
        ordered.append((point.get('stat_date'), dominant))

    if not ordered:
        empty['reason'] = '该基金暂无风格箱序列（未同步或上游无值）'
        return empty

    dominants = [d for _, d in ordered if d]
    switches = sum(1 for prev, cur in zip(dominants, dominants[1:]) if prev != cur)
    series = [{'stat_date': d, 'dominant': dom} for d, dom in ordered[-DRIFT_POINT_CAP:]]
    return {
        'available': True,
        'reason': None,
        'fund_code': fund_code,
        'point_count': len(ordered),
        'first_period': ordered[0][0],
        'latest_period': ordered[-1][0],
        'first_dominant': dominants[0] if dominants else None,
        'latest_dominant': dominants[-1] if dominants else None,
        'switch_count': switches,
        'switched': bool(dominants and dominants[0] != dominants[-1]),
        'series': series,
    }


def _risk_snapshot(db: Session, fund_code: Optional[str]) -> Optional[Dict[str, Any]]:
    """代表作的风险快照——**直接调** ``fund_compare._risk_snapshot``。

    口径只有一份：同口径版本、同 ``basis='acc_nav'`` 过滤、同窗口。这里不重写一遍
    查询，否则「基金对比抽屉」与「经理对比」会拿两张表说两套话。
    """
    if not fund_code:
        return None
    from app.services.fund.fund_compare import _risk_snapshot as risk_snapshot

    return risk_snapshot(db, fund_code)


def _htbr_overall(db: Session, mgr_code: str) -> Optional[Dict[str, Any]]:
    """华泰综合评分（``ManagerScore`` htbr 的 ``overall`` 维度，上游独立记录非加权总分）。

    与 watchlist 卡片（``watchlist_display/category_fields._overall_dimension``）同一真相源
    同一提取口径；库里没快照返回 ``None``（展示「—」），**不在请求里等上游**。
    """
    from app.domains.funds.models import ManagerScore

    row = db.query(ManagerScore).filter(ManagerScore.mgr_code == mgr_code, ManagerScore.provider == 'htbr').first()
    payload = row.payload_json if row is not None else None
    if not isinstance(payload, dict):
        return None
    dimensions = payload.get('dimensions')
    if not isinstance(dimensions, list):
        return None
    overall = next((d for d in dimensions if isinstance(d, dict) and d.get('key') == 'overall'), None)
    if not overall:
        return None
    return {
        'percent': overall.get('percent'),
        'rank': overall.get('rank'),
        'peer_count': overall.get('peer_count'),
        'as_of': row.as_of or payload.get('as_of'),
    }


def _ensure_htbr_score(db: Session, mgr_code: str) -> bool:
    """缺快照时经既有懒加载闸门丢后台线程（系统 Key，``usage_ledger`` 管额度）。

    Returns:
        True = 已在取数（前端可按 ``score_pending`` 轮询）；False = 近期失败/派发异常，
        短期内不重试。评分是加分项：任何异常都不让对比页 500。
    """
    try:
        from app.services.manager.manager_score import ensure_background_fetch

        return ensure_background_fetch(db.get_bind(), mgr_code, 'htbr')
    except Exception:  # noqa: BLE001 — 按需回填是加分项，不让对比页 500
        return False


def _attach_htbr_scores(db: Session, columns: List[Dict[str, Any]]) -> List[str]:
    """给每列挂 ``htbr_score``，返回本轮派发后台回填的 ``mgr_code`` 列表。"""
    pending: List[str] = []
    for col in columns:
        code = col.get('mgr_code') or ''
        score = _htbr_overall(db, code) if code else None
        col['htbr_score'] = score
        if score is None and code and _ensure_htbr_score(db, code):
            pending.append(code)
    return pending


def _company_name(db: Session, company_id: Optional[int]) -> Optional[str]:
    if not company_id:
        return None
    from app.domains.funds.models import FundCompany

    row = db.query(FundCompany.name).filter(FundCompany.id == company_id).first()
    return row[0] if row else None


def _fund_count(db: Session, mgr_id: int) -> int:
    """任职基金**总数**（与 ``manager-profile`` 的 ``fund_count`` 同口径：按 fund_id 去重）。"""
    from app.domains.funds.models import FundManager

    return db.query(func.count(func.distinct(FundManager.fund_id))).filter(FundManager.mgr_id == mgr_id).scalar() or 0


def _manager_column(db: Session, manager: Any) -> Dict[str, Any]:
    """一位经理的一列：身份 + 代表作 + 风格 + 业绩风险快照 + 风格漂移。"""
    holdings = build_manager_holdings(db, manager.mgr_code)
    representative = build_manager_representative(db, manager.id)
    fund_code = (holdings or {}).get('fund_code') or (representative or {}).get('fund_code')

    sum_scale = float(manager.sum_scale) if manager.sum_scale is not None else None
    best_return = float(manager.best_return) if manager.best_return is not None else None
    return {
        'mgr_code': manager.mgr_code,
        'name': manager.name,
        #: 代表作基金代码（holdings 优先、representative 兜底）——与下方 risk 同一值，
        #: 也供信封 metrics_pending 判定使用，避免两处各猜一遍。
        'fund_code': fund_code,
        'company': _company_name(db, manager.company_id),
        'mgr_type': manager.mgr_type,
        'fund_count': _fund_count(db, manager.id),
        'sum_scale': sum_scale,
        'scale_display': build_scale_display(sum_scale),
        'best_return': best_return,
        'best_return_display': build_return_display(best_return),
        'tenure_display': build_tenure_display(manager.appointment_date, 'em_days_derived'),
        'representative': representative,
        # 风格 DNA 与重仓时点口径（来自 manager-holdings 端点同一份实现）
        'holding_basis': (holdings or {}).get('basis'),
        'holding_basis_label': (holdings or {}).get('basis_label'),
        'report_period': (holdings or {}).get('report_period'),
        'total_ratio': (holdings or {}).get('total_ratio'),
        'style_labels': (holdings or {}).get('style_labels') or [],
        'style_drift': _style_drift(db, fund_code),
        'risk': _risk_snapshot(db, fund_code),
        'empty_reason': (holdings or {}).get('empty_reason'),
    }


def _overlap_fund(fund_code: str, fund_name: Optional[str]) -> _Fund:
    """把代表作包装成 ``holding_overlap._Fund``（市值 0：经理对比没有「你的持仓」）。"""
    return _Fund(
        fund_code=fund_code,
        symbol=fund_code,
        name=fund_name or fund_code,
        market_value_cents=0,
    )


def _overlap_reason(a: _Fund, b: _Fund) -> Optional[str]:
    """不能比较时给一句人话原因；可比较返回 ``None``。"""
    if a.basis is None:
        return f'{a.name} 暂无重仓披露'
    if b.basis is None:
        return f'{b.name} 暂无重仓披露'
    if a.basis != b.basis:
        return f'披露口径不同（{a.basis} / {b.basis}），季报前十大与半年报全量不混算'
    return None


def _pair_overlap_row(a: _Fund, b: _Fund) -> Dict[str, Any]:
    """两位经理的代表作重仓重叠（口径 4/5 与「不混算」口径沿用 holding_overlap）。"""
    reason = _overlap_reason(a, b)
    base: Dict[str, Any] = {
        'fund_code_a': a.fund_code,
        'fund_name_a': a.name,
        'report_period_a': a.report_period,
        'fund_code_b': b.fund_code,
        'fund_name_b': b.name,
        'report_period_b': b.report_period,
        'available': reason is None,
        'reason': reason,
        'holding_basis': a.basis if a.basis == b.basis else None,
        'jaccard': None,
        'weighted_overlap': None,
        'common_count': 0,
        'common_holdings': [],
        'identical_holdings': False,
    }
    if reason is not None:
        return base

    detail = _pair_detail(a, b)
    common = detail['common_holdings']
    base.update(
        {
            'jaccard': detail['jaccard'],
            'weighted_overlap': detail['weighted_overlap'],
            'common_count': len(common),
            'common_holdings': [
                {
                    'stock_code': h['stock_code'],
                    'stock_name': h['stock_name'],
                    'ratio_a': h['ratio_a'],
                    'ratio_b': h['ratio_b'],
                    'min_ratio': h['min_ratio'],
                }
                for h in common[:OVERLAP_TOP_HOLDINGS]
            ],
            'identical_holdings': detail['identical_holdings'],
        }
    )
    return base


def _overlaps(db: Session, columns: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """两两代表作重仓重叠：一次装载全部代表作持仓，再逐对算（口径复用 holding_overlap）。"""
    from app.services.fund.fund_risk_ranking import peer_percentiles_for

    funds: List[_Fund] = []
    for col in columns:
        rep = col.get('representative') or {}
        fund_code = rep.get('fund_code')
        if not fund_code:
            continue
        if any(existing.fund_code == fund_code for existing in funds):
            continue  # 共管同一只代表作：只装载一次，重叠对由调用方按 mgr_code 组
        funds.append(_overlap_fund(fund_code, rep.get('fund_name')))
    if funds:
        _load_fund_details(db, funds)

    by_code = {fund.fund_code: fund for fund in funds}
    rows: List[Dict[str, Any]] = []
    for i, left in enumerate(columns):
        for right in columns[i + 1 :]:
            code_a = (left.get('representative') or {}).get('fund_code')
            code_b = (right.get('representative') or {}).get('fund_code')
            if not code_a or not code_b:
                rows.append(
                    {
                        'mgr_code_a': left['mgr_code'],
                        'mgr_code_b': right['mgr_code'],
                        'available': False,
                        'reason': '至少一方没有代表作基金，无法比较重仓',
                    }
                )
                continue
            row = _pair_overlap_row(by_code[code_a], by_code[code_b])
            row.update({'mgr_code_a': left['mgr_code'], 'mgr_code_b': right['mgr_code']})
            rows.append(row)

    # 同类分位：代表作的同类内分位（样本不足的指标缺席）——一次批量取
    codes = sorted({f.fund_code for f in funds})
    pcts = {}
    if codes:
        try:
            pcts = peer_percentiles_for(db, codes)
        except Exception:  # noqa: BLE001 — 分位是加分项，失败不该让整块对比 500
            pcts = {}
    for col in columns:
        rep = col.get('representative') or {}
        code = rep.get('fund_code')
        col['peer_percentiles'] = pcts.get(code) or {}
    return rows


def _metric_directions(metrics: Sequence[str]) -> Dict[str, bool]:
    """指标方向（数值越大是否越好）——读 ``fund_risk_ranking.SORTABLE_METRICS`` 权威表。"""
    from app.services.fund.fund_risk_ranking import SORTABLE_METRICS

    return {m: SORTABLE_METRICS.get(m, True) for m in metrics}


def build_manager_compare(db: Session, raw_codes: Any) -> Dict[str, Any]:
    """2–4 位经理横向对比（Family 无关的只读聚合）。

    Args:
        db: market 域会话。
        raw_codes: ``mgr_codes`` 原始入参（逗号分隔字符串或序列）。

    Returns:
        出参见模块 docstring；**经理不存在时抛 ``LookupError``**（由视图转 404），
        参数人数不对抛 ``ValueError``（转 400）。
    """
    from app.domains.funds.models import Manager

    codes = normalize_codes(raw_codes)
    # 一次 IN 查齐再按入参顺序回填（旧实现逐个 query → N 条 SQL；错误信息仍逐码给出）
    by_code = {
        (m.mgr_code or '').lower(): m for m in db.query(Manager).filter(func.lower(Manager.mgr_code).in_(codes)).all()
    }
    managers: List[Any] = []
    for code in codes:
        manager = by_code.get(code)
        if manager is None:
            raise LookupError(f'基金经理不存在：{code}')
        managers.append(manager)

    columns = [_manager_column(db, manager) for manager in managers]
    overlaps = _overlaps(db, columns)
    score_pending = _attach_htbr_scores(db, columns)

    type_ids = [((col.get('risk') or {}).get('fund_type_id')) for col in columns]
    known_types = [t for t in type_ids if t is not None]
    same_type = len(known_types) == len(type_ids) and len(set(known_types)) == 1

    from app.services.fund.fund_compare import COMPARE_METRICS, _metrics_pending

    # 代表作风险快照缺失时按需后台回填（#4303，与基金对比同一机制同一信封语义）
    rep_codes = [col.get('fund_code') for col in columns]

    return {
        'managers': columns,
        'overlaps': overlaps,
        'same_type': same_type,
        'comparison_basis': 'absolute' if same_type else 'percentile',
        'metric_directions': _metric_directions(COMPARE_METRICS),
        #: 本次派发了后台回填的代表作基金代码（非空 = 部分指标「准备中」）
        'metrics_pending': _metrics_pending(db, rep_codes),
        # 华泰综合评分缺快照的经理：本轮已派发后台回填，前端可局部轮询（语义同 metrics_pending）
        'score_pending': score_pending,
        'caveats': list(CAVEATS),
        'source': SOURCE,
        'disclaimer': DISCLAIMER,
    }


__all__ = ['build_manager_compare', 'normalize_codes', 'MIN_MANAGERS', 'MAX_MANAGERS']
