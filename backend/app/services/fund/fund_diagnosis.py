# -*- coding: utf-8 -*-
"""基金诊断证据卡（#1942）：红旗信号 / 基准偏离三层拆解 / 持有成本账。

只移植纯计算与阈值体系，**不输出评分、买卖指令或目标价**：结果固定带
``disclaimer='客观参考，非投资建议'``。所有数据来自本地快照，零新增抓取。

口径纪律：
- 夏普 / 最大回撤 / 跟踪误差 / 信息比率直接读 ``build_fund_performance`` 的返回值，
  与 ``GET /api/products/fund-performance/`` 逐位相等（不另算第二套）；
- 基准沿用 ``fund_benchmark`` 的类别代理基准，**不解析**合同基准文本（只原样展示）；
- 每块都带 ``available / reason / source / as_of / age_note``；缺数一律 ``None``，
  不补 0、不拿近似值冒充；
- 管理费 / 托管费 / 销售服务费来自 ``fee_ratios``（由 ``fund_fee_sync`` 从费率页同步）；
  缺项或份额不适用时年度持有成本与 A/C 平衡天数如实降级，赎回费档与 7 天惩罚提醒
  用 ``purchase / redeem`` 阶梯计算。
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from sqlalchemy.orm import Session

from app.core.coerce import to_float_or_none
from app.core.time_utils import today_shanghai
from app.services.analytics.scale_surge import build_scale_surge, scale_surge_flag
from app.services.analytics.scenario import build_scenario_block
from app.services.fund.fund_benchmark import (
    BENCH_BALANCED_HYBRID_FUND,
    BENCH_BOND_FUND,
    BENCH_CSI500,
    BENCH_CSI1000,
    BENCH_CSI2000,
    BENCH_EQUITY_FUND,
    BENCH_HS300,
    BENCH_HYBRID_FUND,
    load_index_points,
)
from app.services.fund.fund_checkup import DRAWDOWN_WARN, SCALE_WARN, TENURE_WARN_DAYS
from app.services.fund.fund_fee_ledger import build_fee_ledger
from app.services.fund.fund_fee_on_demand import maybe_trigger_fee_backfill
from app.services.fund.fund_holdings_detail import build_fund_holdings_detail
from app.services.fund.fund_metrics import load_nav_points
from app.services.fund.fund_performance import build_fund_performance
from app.services.fund.fund_risk_metrics import WINDOW_3Y
from app.services.fund.fund_scale_on_demand import maybe_trigger_scale_backfill
from app.services.manager.manager_scale import load_scale_history

DISCLAIMER = '客观参考，非投资建议'

SOURCE_RISK = 'fund_risk_metrics / daily_worth'
SOURCE_RED_FLAG = 'manager_tenures / funds / fund_benchmark / fund_holdings'
SOURCE_BENCHMARK = 'fund_benchmark（类别代理基准）/ index_daily / fund_holdings'

#: 经理变更观察窗口（天）：与 fund-xray RF1 同口径。
MANAGER_CHANGE_DAYS = 180
#: 规模迷你线（亿元）：与 fund-xray RF3 同口径；低于它标「清盘风险」类事实。
SCALE_MINI_YI = 0.5
#: 成立不足一年（天）：新基金历史业绩尚未验证。
INCEPTION_MIN_DAYS = 365
#: 高跟踪误差 + 负信息比率：源 RF5 阈值（年化跟踪误差 %、信息比率）。
TE_HIGH_PCT = 8.0
#: 长期跑输基准：源 RF8 阈值（区间累计超额收益百分点，严格小于 -10）。
EXCESS_UNDERPERFORM_PCT = -10.0
#: 仓位偏离「贴近基准」的绝对阈值（百分点），与源 verdict 一致。
POSITION_DEVIATION_WARN_PP = 5.0
#: 个股集中度偏离「贴近参考」的绝对阈值（百分点）。
CONCENTRATION_DEVIATION_WARN_PP = 10.0

#: 类别代理基准对应的参考权益仓位（%）。**不是基金合同条款**，只是类别中枢，
#: 用于回答「实际股票仓位相对这类产品常见仓位偏离多少」；
#: 不用于替换 ``fund_benchmark`` 的类别代理基准映射，也不解析合同基准文本。
_BENCHMARK_EQUITY_REF: Dict[str, float] = {
    BENCH_EQUITY_FUND: 90.0,
    BENCH_HYBRID_FUND: 80.0,
    BENCH_BALANCED_HYBRID_FUND: 50.0,
    BENCH_BOND_FUND: 0.0,
    BENCH_HS300: 100.0,
    BENCH_CSI500: 100.0,
    BENCH_CSI1000: 100.0,
    BENCH_CSI2000: 100.0,
}

#: 宽基指数成分 CR10 参考（%），沿用 fund-xray 的近似参考表；
#: 基金指数类没有公开成分集中度，用「宽基通用 25%」并在 verdict 里写明是参考值。
_BENCHMARK_CR10_REF: Dict[str, float] = {
    BENCH_HS300: 20.0,
    BENCH_CSI500: 8.0,
    BENCH_CSI1000: 6.0,
    BENCH_EQUITY_FUND: 25.0,
    BENCH_HYBRID_FUND: 25.0,
    BENCH_BALANCED_HYBRID_FUND: 25.0,
}
_GENERIC_CR10_REF = 25.0

#: 与 ``fund_checkup.ABNORMAL_LABELS`` 的词表映射：诊断红旗能解释哪些既有事实标签。
#: 同一页两处出现时，用同一套中文词，避免「体检说规模偏小、诊断说无红旗」的误读。
CHECKUP_LABEL_MAP: Dict[str, List[str]] = {
    '大仓位浮亏': [],
    '浮亏拖累较大': [],
    '近三年最大回撤较大': ['RF-DD'],
    '最新规模偏小': ['RF3', 'RF3b'],
    '同类表现靠后': [],
    '在管经理任期较短': ['RF1', 'RF1b'],
}

_LEVEL_ORDER = {'high': 0, 'mid': 1, 'low': 2}


def _block(
    *,
    available: bool,
    reason: Optional[str],
    source: Optional[str],
    as_of: Optional[str],
    age_note: Optional[str],
    **payload: Any,
) -> Dict[str, Any]:
    """统一块信封：四块都带这五个键，缺数目的一律 None（不补 0）。"""
    out: Dict[str, Any] = {
        'available': available,
        'reason': reason,
        'source': source,
        'as_of': as_of,
        'age_note': age_note,
    }
    out.update(payload)
    return out


def _flag(
    flag_id: str,
    level: str,
    title: str,
    detail: str,
    checkup_label: Optional[str],
    evidence: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    return {
        'id': flag_id,
        'level': level,
        'title': title,
        'detail': detail,
        'checkup_label': checkup_label,
        'evidence': evidence,
    }


# ── 红旗信号（纯函数可单测）──────────────────────────────────────────────


def manager_change_events(rows: Sequence[Tuple[Any, str]], create_date: Optional[date], today: date) -> Dict[str, Any]:
    """近 180 天经理变更事件。

    ``rows`` 为 ``(ManagerTenure, 经理姓名)`` 序列。刚成立（≤180 天）的基金不按
    「经理变更」计——建仓期首任经理上任不是变更。
    """
    if isinstance(create_date, date) and (today - create_date).days <= MANAGER_CHANGE_DAYS:
        return {'changed': False, 'events': []}
    cutoff = today - timedelta(days=MANAGER_CHANGE_DAYS)
    events: List[Dict[str, Any]] = []
    seen = set()
    for tenure, name in rows:
        start = getattr(tenure, 'start_date', None)
        if isinstance(start, date) and start >= cutoff:
            if create_date is None or start > create_date:
                key = (name, 'appointed', start)
                if key not in seen:
                    seen.add(key)
                    events.append({'manager': name, 'event': 'appointed', 'date': start.isoformat()})
        end = getattr(tenure, 'end_date', None)
        is_current = bool(getattr(tenure, 'current', False))
        if isinstance(end, date) and end >= cutoff and not is_current:
            key = (name, 'departed', end)
            if key not in seen:
                seen.add(key)
                events.append({'manager': name, 'event': 'departed', 'date': end.isoformat()})
    events.sort(key=lambda e: (e['date'], e['manager'], e['event']), reverse=True)
    return {'changed': bool(events), 'events': events}


def current_tenure_days(rows: Sequence[Tuple[Any, str]], today: date) -> List[int]:
    """当前在任经理的在任天数列表（无在任记录返回空列表）。"""
    days: List[int] = []
    for tenure, _name in rows:
        is_current = bool(getattr(tenure, 'current', False)) or getattr(tenure, 'end_date', None) is None
        start = getattr(tenure, 'start_date', None)
        if is_current and isinstance(start, date):
            days.append((today - start).days)
    return days


def _inception_flag(ctx: Mapping[str, Any], today: date) -> List[Dict[str, Any]]:
    create_date = ctx.get('create_date')
    if not isinstance(create_date, date):
        return []
    age_days = (today - create_date).days
    if age_days >= INCEPTION_MIN_DAYS:
        return []
    return [
        _flag(
            'RF0',
            'low',
            '成立不足1年',
            f'基金成立 {age_days} 天，历史业绩与风格尚未充分验证',
            None,
            {'age_days': age_days},
        )
    ]


def _manager_flags(ctx: Mapping[str, Any]) -> List[Dict[str, Any]]:
    change = ctx.get('manager_change') or {}
    if change.get('changed'):
        events = change.get('events') or []
        names = '、'.join(e.get('manager') or '' for e in events[:2]).strip('、') or '经理'
        return [
            _flag(
                'RF1',
                'high',
                '基金经理近期变更',
                f'近 {MANAGER_CHANGE_DAYS} 天内经理变动（{names}），风格与业绩连续性存疑',
                '在管经理任期较短',
                {'events': events[:4]},
            )
        ]
    tenure_days = [d for d in (ctx.get('current_tenure_days') or []) if isinstance(d, (int, float))]
    if tenure_days and all(d < TENURE_WARN_DAYS for d in tenure_days):
        return [
            _flag(
                'RF1b',
                'low',
                '现任经理任职未满1年',
                f'当前经理任职 {min(tenure_days)} 天，长期业绩尚未验证',
                '在管经理任期较短',
                {'days_in_office': min(tenure_days)},
            )
        ]
    return []


def _scale_flags(ctx: Mapping[str, Any]) -> List[Dict[str, Any]]:
    scale = ctx.get('scale')
    if not isinstance(scale, (int, float)) or scale <= 0:
        return []
    if scale < SCALE_MINI_YI:
        return [
            _flag(
                'RF3',
                'high',
                '规模迷你',
                f'最新规模 {scale:.2f} 亿元，低于 {SCALE_MINI_YI} 亿元迷你线，存在清盘风险',
                '最新规模偏小',
                {'scale_yi': scale},
            )
        ]
    if scale < SCALE_WARN:
        return [
            _flag(
                'RF3b',
                'low',
                '最新规模偏小',
                f'最新规模 {scale:.2f} 亿元，低于 {SCALE_WARN} 亿元',
                '最新规模偏小',
                {'scale_yi': scale},
            )
        ]
    return []


def _drawdown_flag(ctx: Mapping[str, Any]) -> List[Dict[str, Any]]:
    drawdown = ctx.get('max_drawdown')
    if not isinstance(drawdown, (int, float)) or abs(float(drawdown)) < DRAWDOWN_WARN:
        return []
    value = abs(float(drawdown))
    return [
        _flag(
            'RF-DD',
            'mid',
            '近三年最大回撤较大',
            f'近3年最大回撤 {value:.2f}%，达到 {DRAWDOWN_WARN:.0f}% 观察线',
            '近三年最大回撤较大',
            {'max_drawdown_pct': value},
        )
    ]


def _tracking_flags(ctx: Mapping[str, Any]) -> List[Dict[str, Any]]:
    flags: List[Dict[str, Any]] = []
    te = ctx.get('tracking_error_annual')
    ir = ctx.get('information_ratio')
    if isinstance(te, (int, float)) and isinstance(ir, (int, float)) and te > TE_HIGH_PCT and ir < 0:
        flags.append(
            _flag(
                'RF5',
                'mid',
                '疑似风格漂移',
                f'年化跟踪误差 {te:.2f}%（>{TE_HIGH_PCT:.0f}%）且信息比率 {ir:.2f}<0：主动偏离未带来超额',
                None,
                {'tracking_error_annual': te, 'information_ratio': ir},
            )
        )
    excess = ctx.get('interval_excess_pct')
    if isinstance(excess, (int, float)) and excess < EXCESS_UNDERPERFORM_PCT:
        flags.append(
            _flag(
                'RF8',
                'high',
                '长期大幅跑输基准',
                f'近3年累计超额 {excess:+.2f}pp，低于 {EXCESS_UNDERPERFORM_PCT:.0f}pp 阈值',
                None,
                {'interval_excess_pct': excess},
            )
        )
    return flags


def evaluate_red_flags(ctx: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """把客观数值翻译成红旗清单（纯函数）。

    ``ctx`` 键：today / scale / create_date / manager_change / current_tenure_days /
    tracking_error_annual / information_ratio / interval_excess_pct / max_drawdown /
    scale_surge（``analytics.scale_surge.build_scale_surge`` 的事实块，未触发或不可算都
    不产旗——不可算的原因由 ``unavailable_checks`` 说，不写进 items）。
    每一项无数据时不产出对应红旗（不在字段里写 0 冒充）。
    """
    today = ctx.get('today') or today_shanghai()
    surge_flag = scale_surge_flag(ctx.get('scale_surge'))
    flags = (
        _inception_flag(ctx, today)
        + _manager_flags(ctx)
        + _scale_flags(ctx)
        + ([surge_flag] if surge_flag else [])
        + _drawdown_flag(ctx)
        + _tracking_flags(ctx)
    )
    flags.sort(key=lambda f: _LEVEL_ORDER.get(f['level'], 9))
    return flags


# ── 基准偏离三层 ─────────────────────────────────────────────────────────


def cumulative_excess_pct(
    fund_points: Sequence[Tuple[date, Optional[float]]],
    bench_points: Sequence[Tuple[date, Optional[float]]],
    window: int = WINDOW_3Y,
    min_points: int = 2,
) -> Optional[float]:
    """共同交易日上的区间累计超额（百分点），与 ``benchmark_diagnostics`` 同源对齐逻辑。

    ``min_points`` 让「长期跑输」类信号不会用几个月的新序列凑出「近3年」结论。
    """
    fmap = {d: float(v) for d, v in fund_points if v is not None and float(v) > 0}
    bmap = {d: float(v) for d, v in bench_points if v is not None and float(v) > 0}
    common = sorted(set(fmap) & set(bmap))
    if window:
        common = common[-window:]
    if len(common) < max(2, min_points):
        return None
    fund_ratio = fmap[common[-1]] / fmap[common[0]]
    bench_ratio = bmap[common[-1]] / bmap[common[0]]
    if fund_ratio <= 0 or bench_ratio <= 0:
        return None
    return round((fund_ratio / bench_ratio - 1) * 100, 2)


def _position_layer(
    fund_equity_pct: Optional[float],
    benchmark_code: Optional[str],
    equity_position_period: Optional[str],
) -> Dict[str, Any]:
    ref = _BENCHMARK_EQUITY_REF.get(benchmark_code) if benchmark_code else None
    if fund_equity_pct is None:
        reason = '缺少股票仓位数据（未披露或未同步）'
        return _block(
            available=False,
            reason=reason,
            source='funds.equity_position / fund_benchmark',
            as_of=equity_position_period,
            age_note='股票仓位为最新报告期披露',
            fund_equity_pct=None,
            benchmark_equity_pct=ref,
            deviation_pct=None,
            verdict=None,
            threshold_pp=POSITION_DEVIATION_WARN_PP,
        )
    if ref is None:
        return _block(
            available=False,
            reason='当前基准无类别权益参考仓位，无法判定仓位偏离',
            source='funds.equity_position / fund_benchmark',
            as_of=equity_position_period,
            age_note='股票仓位为最新报告期披露',
            fund_equity_pct=fund_equity_pct,
            benchmark_equity_pct=None,
            deviation_pct=None,
            verdict=None,
            threshold_pp=POSITION_DEVIATION_WARN_PP,
        )
    deviation = round(fund_equity_pct - ref, 1)
    if abs(deviation) <= POSITION_DEVIATION_WARN_PP:
        verdict = '贴近基准参考'
    elif deviation > 0:
        verdict = f'高于基准参考 {deviation:.1f}pp（权益仓位偏高）'
    else:
        verdict = f'低于基准参考 {abs(deviation):.1f}pp（权益仓位偏低）'
    return _block(
        available=True,
        reason=None,
        source='funds.equity_position / fund_benchmark',
        as_of=equity_position_period,
        age_note='股票仓位为最新报告期披露；参考仓位是类别中枢，不是合同条款',
        fund_equity_pct=fund_equity_pct,
        benchmark_equity_pct=ref,
        deviation_pct=deviation,
        verdict=verdict,
        threshold_pp=POSITION_DEVIATION_WARN_PP,
    )


def _cr10_reference(benchmark_code: Optional[str]) -> Optional[float]:
    if not benchmark_code or benchmark_code == BENCH_BOND_FUND:
        return None
    return _BENCHMARK_CR10_REF.get(benchmark_code, _GENERIC_CR10_REF)


def _concentration_layer(holding_detail: Optional[Mapping[str, Any]], benchmark_code: Optional[str]) -> Dict[str, Any]:
    holdings = (holding_detail or {}).get('holdings') or {}
    rows = holdings.get('rows') or []
    base_meta = {
        'basis': holdings.get('basis'),
        'basis_label': holdings.get('basis_label'),
        'report_period': holdings.get('report_period'),
        'report_date': holdings.get('report_date'),
    }
    if not rows:
        return _block(
            available=False,
            reason='暂无持仓披露数据',
            source='fund_holdings',
            as_of=base_meta['report_date'],
            age_note='持仓为最新报告期披露',
            fund_cr10_pct=None,
            benchmark_cr10_ref_pct=None,
            deviation_pct=None,
            verdict=None,
            **base_meta,
        )
    top10 = sorted(rows, key=lambda r: r.get('rank') if r.get('rank') is not None else 9999)[:10]
    ratios = [to_float_or_none(r.get('ratio')) for r in top10]
    cr10: Optional[float] = None
    if ratios and all(v is not None for v in ratios):
        cr10 = round(sum(v for v in ratios if v is not None), 2)
    ref = _cr10_reference(benchmark_code)
    if cr10 is None:
        reason = '前十大持仓占比存在缺失，无法计算 CR10'
    elif ref is None:
        reason = '当前基准无股票集中度参考值'
    else:
        reason = None
    deviation = round(cr10 - ref, 1) if (cr10 is not None and ref is not None) else None
    verdict: Optional[str] = None
    if deviation is not None:
        if abs(deviation) <= CONCENTRATION_DEVIATION_WARN_PP:
            verdict = '贴近宽基参考'
        elif deviation > 0:
            verdict = f'高于宽基参考 {deviation:.1f}pp（个股集中度更高）'
        else:
            verdict = f'低于宽基参考 {abs(deviation):.1f}pp（个股集中度更低）'
    return _block(
        available=bool(cr10 is not None and ref is not None),
        reason=reason,
        source='fund_holdings',
        as_of=base_meta['report_date'],
        age_note='持仓为最新报告期披露；季报仅披露前十大，CR10 是披露口径下的事实',
        fund_cr10_pct=cr10,
        benchmark_cr10_ref_pct=ref,
        deviation_pct=deviation,
        verdict=verdict,
        threshold_pp=CONCENTRATION_DEVIATION_WARN_PP,
        **base_meta,
    )


def _tracking_layer(
    benchmark: Optional[Mapping[str, Any]],
    interval_excess_pct: Optional[float],
    as_of: Optional[str],
) -> Dict[str, Any]:
    if not benchmark:
        return _block(
            available=False,
            reason='无类别代理基准（货基 / 指数型 / QDII 等未映射）',
            source=SOURCE_BENCHMARK,
            as_of=as_of,
            age_note='基于类别代理基准与共同交易日对齐计算；不解析合同业绩比较基准文本',
            tracking_error_annual=None,
            information_ratio=None,
            excess_return=None,
            interval_excess_pct=interval_excess_pct,
            upside_capture=None,
            downside_capture=None,
        )
    if not benchmark.get('available'):
        return _block(
            available=False,
            reason=benchmark.get('reason') or '基准序列不可用',
            source=SOURCE_BENCHMARK,
            as_of=as_of,
            age_note='基于类别代理基准与共同交易日对齐计算；不解析合同业绩比较基准文本',
            tracking_error_annual=None,
            information_ratio=None,
            excess_return=None,
            interval_excess_pct=interval_excess_pct,
            upside_capture=None,
            downside_capture=None,
        )
    if benchmark.get('basis') != 'ok':
        return _block(
            available=False,
            reason='基金与基准的共同交易日样本不足',
            source=SOURCE_BENCHMARK,
            as_of=as_of,
            age_note='基于类别代理基准与共同交易日对齐计算；不解析合同业绩比较基准文本',
            tracking_error_annual=None,
            information_ratio=None,
            excess_return=None,
            interval_excess_pct=interval_excess_pct,
            upside_capture=None,
            downside_capture=None,
        )
    return _block(
        available=True,
        reason=None,
        source=SOURCE_BENCHMARK,
        as_of=benchmark.get('as_of') or as_of,
        age_note='基于类别代理基准与共同交易日对齐计算；不解析合同业绩比较基准文本',
        tracking_error_annual=benchmark.get('tracking_error_annual'),
        information_ratio=benchmark.get('information_ratio'),
        excess_return=benchmark.get('excess_return'),
        interval_excess_pct=interval_excess_pct,
        upside_capture=benchmark.get('upside_capture'),
        downside_capture=benchmark.get('downside_capture'),
    )


# ── 组装入口 ─────────────────────────────────────────────────────────────


def _load_nav_points(db: Session, fund_code: str) -> List[Tuple[date, float]]:
    from app.domains.funds.models import DailyWorth

    rows = (
        db.query(DailyWorth)
        .filter(DailyWorth.fund_code == fund_code, DailyWorth.acc_nav.isnot(None))
        .order_by(DailyWorth.date)
        .all()
    )
    return [(d, float(nav)) for d, nav in load_nav_points(rows) if nav is not None and float(nav) > 0]


def _manager_rows(db: Session, fund_id: int) -> List[Tuple[Any, str]]:
    from app.domains.funds.models import Manager, ManagerTenure

    return (
        db.query(ManagerTenure, Manager.name)
        .join(Manager, ManagerTenure.mgr_id == Manager.id)
        .filter(ManagerTenure.fund_id == fund_id)
        .all()
    )


def _risk_snapshot_block(
    perf: Mapping[str, Any], benchmark: Optional[Mapping[str, Any]], applicable: bool, fund_kind: Optional[str]
) -> Dict[str, Any]:
    risk_reason = None
    if not applicable:
        risk_reason = '货币基金无净值型风险指标' if fund_kind == 'money' else '净值样本不足，风险指标不可用'
    bench_ok = isinstance(benchmark, Mapping) and applicable
    return _block(
        available=applicable,
        reason=risk_reason,
        source=perf.get('source') or SOURCE_RISK,
        as_of=perf.get('as_of'),
        age_note='风险指标窗口为近3年；与详情页业绩与风险卡同源',
        sharpe=perf.get('sharpe') if applicable else None,
        max_drawdown=perf.get('max_drawdown') if applicable else None,
        annual_return=perf.get('annual_return') if applicable else None,
        annual_volatility=perf.get('annual_volatility') if applicable else None,
        tracking_error_annual=benchmark.get('tracking_error_annual') if bench_ok else None,
        information_ratio=benchmark.get('information_ratio') if bench_ok else None,
        risk_window=perf.get('risk_window') if applicable else None,
        sample_points=perf.get('risk_sample_points') if applicable else None,
        basis=perf.get('risk_basis') or perf.get('basis'),
    )


def _red_flags_block(
    *,
    fund: Any,
    manager_rows: Sequence[Tuple[Any, str]],
    manager_change: Mapping[str, Any],
    benchmark: Optional[Mapping[str, Any]],
    interval_excess: Optional[float],
    perf: Mapping[str, Any],
    applicable: bool,
    base: date,
    scale_surge: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    flags = evaluate_red_flags(
        {
            'today': base,
            'scale_surge': scale_surge,
            'scale': to_float_or_none(fund.scale),
            'create_date': fund.create_time if isinstance(fund.create_time, date) else None,
            'manager_change': manager_change,
            'current_tenure_days': current_tenure_days(manager_rows, base),
            'tracking_error_annual': benchmark.get('tracking_error_annual') if isinstance(benchmark, Mapping) else None,
            'information_ratio': benchmark.get('information_ratio') if isinstance(benchmark, Mapping) else None,
            'interval_excess_pct': interval_excess,
            'max_drawdown': perf.get('max_drawdown') if applicable else None,
        }
    )
    return _block(
        available=True,
        reason=None,
        source=SOURCE_RED_FLAG,
        as_of=base.isoformat(),
        age_note='规模与经理任职为最新快照；持仓相关信号为最近报告期披露',
        items=flags,
        label_mapping=CHECKUP_LABEL_MAP,
        unavailable_checks=_unavailable_checks(scale_surge),
    )


def _unavailable_checks(scale_surge: Optional[Mapping[str, Any]]) -> List[Dict[str, str]]:
    """本地算不了的检查逐条列出原因（**能算就不列**，不静默恒挂一条没过的词）。"""
    if isinstance(scale_surge, Mapping) and scale_surge.get('available'):
        return []
    reason = (scale_surge or {}).get('reason') if isinstance(scale_surge, Mapping) else None
    return [{'id': 'RF2', 'reason': reason or '缺少历史份额/规模序列，无法计算规模暴增'}]


def _benchmark_deviation_block(
    *,
    fund: Any,
    perf: Mapping[str, Any],
    benchmark: Optional[Mapping[str, Any]],
    holding_detail: Optional[Mapping[str, Any]],
    bench_code: Optional[str],
    interval_excess: Optional[float],
) -> Dict[str, Any]:
    bench_available = bool(benchmark and benchmark.get('available'))
    has_holding = bool(holding_detail and holding_detail.get('has_holding'))
    has_data = bool(benchmark or has_holding)
    return _block(
        available=has_data,
        reason=None if has_data else '暂无基准与持仓数据',
        source=SOURCE_BENCHMARK,
        as_of=perf.get('as_of'),
        age_note='三层口径并列：仓位偏离 / 个股集中度偏离 / 跟踪误差与信息比率',
        benchmark={
            'code': bench_code,
            'name': benchmark.get('name') if isinstance(benchmark, Mapping) else None,
            'matched_by': benchmark.get('matched_by') if isinstance(benchmark, Mapping) else None,
            'available': bench_available,
            'reason': benchmark.get('reason') if isinstance(benchmark, Mapping) else None,
            'contract_text': fund.benchmark,
            'note': '类别代理基准与合同业绩比较基准原文并列展示；合同文本不参与解析',
        },
        layers={
            'position': _position_layer(
                to_float_or_none(fund.equity_position),
                bench_code,
                fund.equity_position_period,
            ),
            'concentration': _concentration_layer(holding_detail, bench_code),
            'tracking': _tracking_layer(benchmark, interval_excess, perf.get('as_of')),
        },
    )


def build_fund_diagnosis(db: Session, fund_code: str, *, today: Optional[date] = None) -> Optional[Dict[str, Any]]:
    """组装单只基金的诊断证据卡；基金不存在返回 None（视图转 404）。"""
    from app.domains.funds.models import Fund
    from app.services.fund.fund_service import FundService

    code = (fund_code or '').strip()
    if not code:
        raise ValueError('缺少 fund_code')
    fund = db.query(Fund).filter(Fund.fund_code == code).first()
    if fund is None:
        return None

    base = today or today_shanghai()
    perf = build_fund_performance(db, code)
    if perf is None:
        return None
    benchmark = perf.get('benchmark') if perf.get('fund_kind') == 'fund' else None
    bench_code = benchmark.get('code') if isinstance(benchmark, Mapping) else None
    fund_kind = perf.get('fund_kind')
    applicable = bool(perf.get('applicable')) and fund_kind == 'fund'

    manager_rows = _manager_rows(db, fund.id)
    create_date = fund.create_time if isinstance(fund.create_time, date) else None
    manager_change = manager_change_events(manager_rows, create_date, base)
    nav_points = _load_nav_points(db, code) if applicable else []
    bench_points: List[Tuple[date, float]] = []
    if bench_code and isinstance(benchmark, Mapping) and benchmark.get('available'):
        bench_points = load_index_points(db, bench_code, limit=int(WINDOW_3Y * 1.1))
    interval_excess = cumulative_excess_pct(nav_points, bench_points, min_points=WINDOW_3Y) if bench_points else None

    holding_detail = build_fund_holdings_detail(db, code, holding_top_n=None)
    scale_points = load_scale_history(db, code)
    # #1941（用户「覆盖面可以按你的推荐进行扩大」）：规模史不足 5 期时后台单只回补。
    # 本请求不等待（判定纯内存 + 丢线程）；这只基金这次照旧按现有数据出结论/降级，
    # 回补落库后下一次打开才算得出 RF2。与 fund_nav_on_demand 同一条 L3 按需取纪律。
    maybe_trigger_scale_backfill(code, len(scale_points))
    scale_surge = build_scale_surge(scale_points)
    fee_ledger = build_fee_ledger(db, code, FundService.get_fund_fee_rates(db, code))
    # 费率按需回补（2026-12-25）：搜索框进来的基金本地常没有费率，体检「持有成本」整段
    # 只剩「—」。判据是「档位缺不缺」而不是「上次同步早不早」（见 fund_fee_on_demand）。
    # 本请求不等待：这次照旧按现有数据出结论，回补落库后下一次打开才算得出。
    maybe_trigger_fee_backfill(code, fee_ledger)
    return {
        'fund_code': code,
        'fund_name': fund.name,
        'as_of': base.isoformat(),
        'disclaimer': DISCLAIMER,
        'risk_snapshot': _risk_snapshot_block(perf, benchmark, applicable, fund_kind),
        'red_flags': _red_flags_block(
            fund=fund,
            manager_rows=manager_rows,
            manager_change=manager_change,
            benchmark=benchmark,
            interval_excess=interval_excess,
            perf=perf,
            applicable=applicable,
            base=base,
            scale_surge=scale_surge,
        ),
        'benchmark_deviation': _benchmark_deviation_block(
            fund=fund,
            perf=perf,
            benchmark=benchmark,
            holding_detail=holding_detail,
            bench_code=bench_code,
            interval_excess=interval_excess,
        ),
        'fee_ledger': fee_ledger,
        'scenario': build_scenario_block(nav_points[-250:]),
        'caveats': [
            '数据来自本地快照，基金持仓为最近报告期披露，存在披露时滞',
            '基准为类别代理基准；合同业绩比较基准原文仅展示，不参与数值计算',
            '年度持有成本与 A/C 平衡天数依赖管理费/托管费/销售服务费，缺项时对应字段为 null',
            '本卡只列客观事实与阈值信号，不构成投资建议',
        ],
    }


__all__ = [
    'DISCLAIMER',
    'build_fund_diagnosis',
    'cumulative_excess_pct',
    'current_tenure_days',
    'evaluate_red_flags',
    'manager_change_events',
]
