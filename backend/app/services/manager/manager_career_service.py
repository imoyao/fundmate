# -*- coding: utf-8 -*-
"""基金经理职业生涯收益链 DB 组装与按段指标（#4197 PR-2，T6–T9）。

消费 PR-1 的纯函数 :func:`manager_career_chain.build_career_chain` 与
:func:`slice_chain_window`，本模块只负责「从 market 域读事实 → 喂给纯函数 →
按段算指标 / 汇总跨公司稳定性」，**不另写第二套链接算法**。

口径要点：
- 身份由 ``managers.person_id`` 决定；未确认的同名行绝不跨 ``mgr_code`` 串联。
- 「包含历史任职」开关关闭时不读 ``person_id`` 的其他 ``mgr_code``。
- 三档窗口：``3y`` / ``5y``（默认） / ``all``；窗口只裁剪展示曲线与可见段，
  段内任期指标按该段完整区间计算，不把不同公司净值拼成一条虚构曲线。
- 唯一可比基准 ``885001.WI``；公转私 / 无公开净值段显式留空，不插值不填 0。
- 结论层「跨公司稳定性」只陈述可核验事实，不是投资评分或建议。
"""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.services.manager.manager_career_chain import (
    BENCHMARK_CODE,
    DEFAULT_WINDOW,
    build_career_chain,
    slice_chain_window,
)
from app.services.manager.manager_fund_scope import share_class_sibling_codes

WINDOW_YEARS: Dict[str, Optional[int]] = {'3y': 3, '5y': 5, 'all': None}
REASON_NO_IDENTITY = 'identity_unconfirmed'
REASON_NO_STINT = 'no_stint_record'
REASON_NO_MANAGER = 'manager_not_found'
REASON_NO_STYLE = '本地无该代表基金的风格箱暴露'
REASON_NO_DRAWDOWN = '无足够净值点计算段内最大回撤'
REASON_NO_ANNUAL = '任职不足 30 天或段内无公开净值，不计算年化'
_DISCLAIMER = '跨公司稳定性仅为可核验任职事实汇总，不是投资评分或建议'


def _iso(value: Any) -> Optional[str]:
    if value is None:
        return None
    return value.isoformat() if hasattr(value, 'isoformat') else str(value)[:10]


def _as_date(value: Any) -> Optional[date]:
    if isinstance(value, date):
        return value
    if isinstance(value, str) and value:
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            return None
    return None


def _window_cutoff(window: str, today: date) -> Optional[date]:
    if window not in WINDOW_YEARS:
        raise ValueError(f'未知窗口: {window}')
    years = WINDOW_YEARS[window]
    if years is None:
        return None
    try:
        return today.replace(year=today.year - years)
    except ValueError:  # 2/29
        return today.replace(year=today.year - years, day=28)


def resolve_subject(db: Session, mgr_code: str, include_history: bool = True) -> Dict[str, Any]:
    """解析当前经理行与（可选）已确认自然人身份下的全部经理行。"""
    from app.domains.funds.models import Manager  # noqa: PLC0415

    mgr = db.query(Manager).filter(Manager.mgr_code == mgr_code).first()
    if mgr is None:
        return {
            'found': False,
            'mgr_id': None,
            'person_id': None,
            'scope_person_id': None,
            'mgr_ids': [],
            'identity_status': 'unconfirmed',
            'reason': REASON_NO_MANAGER,
        }
    person_id = mgr.person_id if include_history else None
    mgr_ids = [mgr.id]
    if person_id is not None:
        mgr_ids = [r[0] for r in db.query(Manager.id).filter(Manager.person_id == person_id).all()]
    return {
        'found': True,
        'mgr_id': mgr.id,
        'person_id': mgr.person_id,
        'scope_person_id': person_id,
        'mgr_ids': mgr_ids,
        'identity_status': 'confirmed' if mgr.person_id else 'unconfirmed',
        'reason': None if mgr.person_id else REASON_NO_IDENTITY,
    }


def _load_stints(db: Session, subject: Mapping[str, Any]) -> List[Dict[str, Any]]:
    from app.domains.funds.models import ManagerStint  # noqa: PLC0415

    query = db.query(ManagerStint)
    if subject['scope_person_id'] is not None:
        query = query.filter(
            or_(
                ManagerStint.person_id == subject['person_id'],
                ManagerStint.mgr_id.in_(subject['mgr_ids']),
            )
        )
    else:
        query = query.filter(ManagerStint.mgr_id == subject['mgr_id'])
    return [
        {
            'stint_key': r.stint_key,
            'mgr_id': r.mgr_id,
            'person_id': r.person_id,
            'company_id': r.company_id,
            'company_name': r.company_name,
            'org_type': r.org_type,
            'start_date': r.start_date,
            'end_date': r.end_date,
            'is_current': bool(r.is_current),
        }
        for r in query.order_by(ManagerStint.start_date.asc(), ManagerStint.id.asc()).all()
    ]


def _load_history(db: Session, mgr_ids: Sequence[int]) -> List[Dict[str, Any]]:
    from app.domains.funds.models import ManagerFundHistory  # noqa: PLC0415

    if not mgr_ids:
        return []
    rows = (
        db.query(ManagerFundHistory)
        .filter(ManagerFundHistory.mgr_id.in_(list(mgr_ids)))
        .order_by(ManagerFundHistory.start_date.asc(), ManagerFundHistory.id.asc())
        .all()
    )
    return [
        {
            'mgr_id': r.mgr_id,
            'fund_company_id': r.fund_company_id,
            'source_company_id': r.source_company_id,
            'fund_code': r.fund_code,
            'fund_name': r.fund_name,
            'fund_type': r.fund_type,
            'start_date': r.start_date,
            'end_date': r.end_date,
            'is_current': r.end_date is None,
            'annualized_return': None,
        }
        for r in rows
    ]


def _rows_for_stint(stint: Mapping[str, Any], history: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    company_id = stint.get('company_id')
    out: List[Dict[str, Any]] = []
    for row in history:
        if stint.get('mgr_id') is not None and row.get('mgr_id') == stint['mgr_id']:
            out.append({k: v for k, v in row.items() if k not in ('mgr_id', 'fund_company_id', 'source_company_id')})
        elif company_id is not None and company_id in (row.get('fund_company_id'), row.get('source_company_id')):
            out.append({k: v for k, v in row.items() if k not in ('mgr_id', 'fund_company_id', 'source_company_id')})
    return out


def _load_navs(db: Session, codes: Sequence[str]) -> Dict[str, List[Tuple[date, Optional[float]]]]:
    """历任基金的完整累计净值序列 `{code: [(date, acc_nav), ...]}`（升序）。

    走裸 SQL + `expanding` IN：一次可取几十只基金 × 全历史（实测 3.7 万行），
    而 ORM 路径每行都要过 `TolerantDate` 类型装饰器（37k 次 coerce + 行包装，
    实测 ~1.4 秒）。裸 SQL 在 Python 侧解析 ISO 日期，同数据量约 0.1 秒；
    口径不变（acc_nav 原值、缺失 None、按日期升序、按 code 分组）。
    """
    from sqlalchemy import bindparam, text  # noqa: PLC0415

    if not codes:
        return {}
    stmt = text(
        'SELECT fund_code, daily_worth.date AS nav_date, acc_nav FROM daily_worth '
        'WHERE fund_code IN :codes ORDER BY daily_worth.date ASC'
    ).bindparams(bindparam('codes', expanding=True))
    out: Dict[str, List[Tuple[date, Optional[float]]]] = {}
    for code, day, nav in db.execute(stmt, {'codes': list(codes)}):
        if day is None:
            continue
        if isinstance(day, str):
            try:
                day = date.fromisoformat(day[:10])
            except ValueError:
                continue
        out.setdefault(code, []).append((day, float(nav) if nav is not None else None))
    return out


def _load_benchmark(db: Session) -> List[Tuple[date, Optional[float]]]:
    from app.domains.indices.models import IndexDaily  # noqa: PLC0415

    rows = (
        db.query(IndexDaily.trade_date, IndexDaily.close)
        .filter(IndexDaily.index_code == BENCHMARK_CODE)
        .order_by(IndexDaily.trade_date.asc())
        .all()
    )
    return [(day, float(close) if close is not None else None) for day, close in rows if day is not None]


def _share_groups(db: Session, codes: Sequence[str]) -> Dict[str, List[str]]:
    """A/C 份额兄弟分组（``channel_links.share_class``，双向），供纯函数折叠代表作。"""
    from app.domains.funds.models import ChannelLink  # noqa: PLC0415

    if not codes:
        return {}
    rows = (
        db.query(ChannelLink.from_symbol, ChannelLink.to_symbol)
        .filter(
            ChannelLink.link_type == 'share_class',
            or_(ChannelLink.from_symbol.in_(list(codes)), ChannelLink.to_symbol.in_(list(codes))),
        )
        .all()
    )
    siblings = share_class_sibling_codes(db, codes)
    groups: Dict[str, List[str]] = {}
    for from_s, to_s in rows:
        if from_s and to_s:
            groups.setdefault(from_s, []).append(to_s)
            groups.setdefault(to_s, []).append(from_s)
    for code in siblings:
        groups.setdefault(code, [])
    return groups


def _segment_drawdown(points: Sequence[Mapping[str, Any]]) -> Tuple[Optional[float], Optional[str]]:
    if len(points) < 2:
        return None, REASON_NO_DRAWDOWN
    peak = 0.0
    max_dd = 0.0
    for point in points:
        value = float(point.get('value') or 0.0)
        peak = max(peak, value)
        if peak > 0:
            max_dd = min(max_dd, value / peak - 1.0)
    return round(max_dd * 100, 2), None


def _segment_annualized(points: Sequence[Mapping[str, Any]]) -> Tuple[Optional[float], Optional[str]]:
    if len(points) < 2:
        return None, REASON_NO_ANNUAL
    first = _as_date(points[0].get('date'))
    last = _as_date(points[-1].get('date'))
    if first is None or last is None or (last - first).days < 30:
        return None, REASON_NO_ANNUAL
    total = float(points[-1].get('value') or 1.0)
    if total <= 0:
        return None, REASON_NO_ANNUAL
    years = (last - first).days / 365.0
    return round((total ** (1.0 / years) - 1.0) * 100, 2), None


def _segment_metrics(
    seg: Mapping[str, Any],
    style: Mapping[str, Optional[str]],
    style_period: Optional[str],
) -> Dict[str, Any]:
    points = seg.get('points') or []
    annual, annual_reason = _segment_annualized(points)
    drawdown, drawdown_reason = _segment_drawdown(points)
    if not seg.get('available'):
        return {
            'annualized_return_pct': None,
            'max_drawdown_pct': None,
            'style_exposure': None,
            'style_period': None,
            'reason': seg.get('reason'),
        }
    rep = (seg.get('representative') or {}).get('fund_code')
    style_name = style.get(rep) if rep else None
    return {
        'annualized_return_pct': annual,
        'annualized_reason': annual_reason,
        'max_drawdown_pct': drawdown,
        'drawdown_reason': drawdown_reason,
        'style_exposure': style_name,
        'style_period': style_period if style_name else None,
        'style_reason': None if style_name else REASON_NO_STYLE,
        'reason': None,
    }


def _load_styles(db: Session, codes: Sequence[str]) -> Tuple[Dict[str, Optional[str]], Optional[str]]:
    from app.domains.funds.models import Fund  # noqa: PLC0415

    if not codes:
        return {}, None
    rows = (
        db.query(Fund.fund_code, Fund.dominant_style, Fund.style_period).filter(Fund.fund_code.in_(list(codes))).all()
    )
    period = max((r[2] for r in rows if r[2]), default=None)
    return {r[0]: r[1] for r in rows}, period


def _visible_segments(
    segments: Sequence[Mapping[str, Any]],
    metrics: Sequence[Mapping[str, Any]],
    cutoff: Optional[date],
) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for seg, met in zip(segments, metrics):
        end = _as_date(seg.get('end_date')) or (_as_date(seg['points'][-1]['date']) if seg.get('points') else None)
        if cutoff is not None and end is not None and end < cutoff:
            continue
        out.append({**seg, 'metrics': dict(met)})
    return out


def _chain_stats(chain: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    if len(chain) < 2:
        return {'return_pct': None, 'reason': '窗口内无足够净值点'}
    first = _as_date(chain[0].get('date'))
    last = _as_date(chain[-1].get('date'))
    total = float(chain[-1].get('value') or 1.0)
    if first is None or last is None or (last - first).days < 30 or total <= 0:
        return {'return_pct': round((total - 1.0) * 100, 2), 'annualized_return_pct': None, 'reason': REASON_NO_ANNUAL}
    years = (last - first).days / 365.0
    return {
        'return_pct': round((total - 1.0) * 100, 2),
        'annualized_return_pct': round((total ** (1.0 / years) - 1.0) * 100, 2),
        'reason': None,
    }


def _gap_narrative(segments: Sequence[Mapping[str, Any]], gaps: Sequence[Mapping[str, Any]]) -> Tuple[int, str]:
    """断点计数与叙事尾句。

    ``gaps`` 里 ``kind='unavailable'`` 的条目与任职段完全同区间（表达「这段无净值」），
    不是日期空档；只有 ``kind='gap'`` 才计入断点数，避免同一事实被重复算成断点。
    """
    gap_count = sum(1 for g in gaps if g.get('kind') == 'gap')
    unavailable = sum(1 for s in segments if not s.get('available'))
    parts = [f'{gap_count} 处日期空档'] if gap_count else []
    if unavailable:
        parts.append(f'{unavailable} 段无公开净值')
    return gap_count, ('，' + '，'.join(parts) if parts else '')


def _stability(segments: Sequence[Mapping[str, Any]], gaps: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    companies = sorted({str(s.get('company_name')) for s in segments if s.get('company_name')})
    anns = [
        float(s['metrics']['annualized_return_pct'])
        for s in segments
        if s.get('metrics') and s['metrics'].get('annualized_return_pct') is not None
    ]
    days = 0
    for seg in segments:
        start = _as_date(seg.get('start_date')) or (_as_date(seg['points'][0]['date']) if seg.get('points') else None)
        end = _as_date(seg.get('end_date')) or (_as_date(seg['points'][-1]['date']) if seg.get('points') else None)
        if start and end and end >= start:
            days += (end - start).days
    dispersion = round(max(anns) - min(anns), 2) if len(anns) >= 2 else None
    gap_count, gap_tail = _gap_narrative(segments, gaps)
    narrative = f'{len(companies)} 家公司 {len(segments)} 段任职，覆盖 {round(days / 365.25, 1)} 年{gap_tail}'
    return {
        'company_count': len(companies),
        'company_names': companies,
        'stint_count': len(segments),
        'covered_years': round(days / 365.25, 1),
        'gap_count': gap_count,
        'annualized_dispersion_pp': dispersion,
        'narrative': narrative,
        'disclaimer': _DISCLAIMER,
    }


def build_manager_career_result(
    db: Session,
    mgr_code: str,
    window: str = DEFAULT_WINDOW,
    include_history: bool = True,
    today: Optional[date] = None,
) -> Dict[str, Any]:
    """组装经理职业生涯结果（事实层 / 产品证据 / API 共用同一真相源）。"""
    ref_day = today or date.today()
    cutoff = _window_cutoff(window, ref_day)
    subject = resolve_subject(db, mgr_code, include_history)
    base = {
        'mgr_code': mgr_code,
        'person_id': subject['person_id'],
        'window': window,
        'include_history': include_history,
        'identity_status': subject['identity_status'],
        'identity_reason': subject['reason'],
        'benchmark_code': BENCHMARK_CODE,
        'coverage': 'unavailable',
        'reason': subject['reason'],
        'start': None,
        'end': None,
        'segments': [],
        'gaps': [],
        'breakpoints': [],
        'company_bands': [],
        'benchmark': {'code': BENCHMARK_CODE, 'available': False, 'points': []},
        'chain': [],
        'window_stats': {'return_pct': None, 'annualized_return_pct': None, 'reason': subject['reason']},
        'stability': {
            'company_count': 0,
            'company_names': [],
            'stint_count': 0,
            'covered_years': 0.0,
            'gap_count': 0,
            'annualized_dispersion_pp': None,
            'narrative': '无任职段事实，无法汇总跨公司稳定性',
            'disclaimer': _DISCLAIMER,
        },
        'disclaimer': _DISCLAIMER,
    }
    if not subject['found']:
        return base
    stints = _load_stints(db, subject)
    if not stints:
        return {**base, 'reason': REASON_NO_STINT}
    history = _load_history(db, subject['mgr_ids'])
    fund_rows = {str(s['stint_key']): _rows_for_stint(s, history) for s in stints}
    codes = sorted({str(r['fund_code']) for rows in fund_rows.values() for r in rows if r.get('fund_code')})
    navs = _load_navs(db, codes)
    groups = _share_groups(db, codes)
    all_codes = sorted(set(codes) | {c for sibs in groups.values() for c in sibs})
    chain_out = build_career_chain(stints, fund_rows, navs, _load_benchmark(db), share_groups=groups, today=ref_day)
    styles, style_period = _load_styles(db, all_codes)
    metrics = [_segment_metrics(seg, styles, style_period) for seg in chain_out['segments']]
    visible = _visible_segments(chain_out['segments'], metrics, cutoff)
    window_chain = slice_chain_window(chain_out['chain'], window=window, today=ref_day)
    window_bench = slice_chain_window(chain_out['benchmark'].get('points') or [], window=window, today=ref_day)
    return {
        **base,
        'coverage': 'available' if chain_out['chain'] else 'partial',
        'reason': None if chain_out['chain'] else REASON_NO_STINT,
        'start': chain_out['start'],
        'end': chain_out['end'],
        'segments': visible,
        'gaps': chain_out['gaps'],
        'breakpoints': chain_out['breakpoints'],
        'company_bands': chain_out['company_bands'],
        'benchmark': {**chain_out['benchmark'], 'points': window_bench},
        'chain': window_chain,
        'window_stats': _chain_stats(window_chain),
        'stability': _stability(visible, chain_out['gaps']),
        'disclaimer': _DISCLAIMER,
    }


def decide_identity(
    db: Session,
    action: str,
    *,
    candidate_id: Optional[int],
    group_key: Optional[str],
    actor: str,
    note: Optional[str],
) -> Dict[str, Any]:
    """PR-1 的 confirm / reject 只写会话不提交；服务层统一收口事务与冲突回滚。"""
    from app.services.manager.manager_identity import confirm, reject  # noqa: PLC0415

    if action not in ('confirm', 'reject'):
        raise ValueError('未知裁决动作')
    try:
        result = (confirm if action == 'confirm' else reject)(
            db, candidate_id=candidate_id, group_key=group_key, actor=actor, note=note
        )
        db.commit()
        return result
    except ValueError:
        db.rollback()
        raise


def build_career_fact_blocks(db: Session, mgr_code: str) -> Dict[str, Any]:
    """事实层消费的职业生涯三块（进 fact_fingerprint）。"""
    result = build_manager_career_result(db, mgr_code, window=DEFAULT_WINDOW)
    return {
        'career_timeline': {
            'coverage': result['coverage'],
            'window': result['window'],
            'include_history': result['include_history'],
            'identity_status': result['identity_status'],
            'segments': result['segments'],
            'gaps': result['gaps'],
            'breakpoints': result['breakpoints'],
            'company_bands': result['company_bands'],
            'benchmark_code': result['benchmark_code'],
            'reason': result['reason'],
        },
        'cross_company': {
            'coverage': 'available' if result['stability']['stint_count'] else 'unavailable',
            **result['stability'],
        },
        'career_window': {
            'coverage': result['coverage'],
            'default': DEFAULT_WINDOW,
            'options': list(WINDOW_YEARS),
            'benchmark_code': result['benchmark_code'],
        },
    }


__all__ = [
    'DEFAULT_WINDOW',
    'REASON_NO_IDENTITY',
    'WINDOW_YEARS',
    'build_career_fact_blocks',
    'build_manager_career_result',
    'decide_identity',
    'resolve_subject',
]
