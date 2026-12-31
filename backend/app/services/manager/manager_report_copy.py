# -*- coding: utf-8 -*-
"""经理深度报告的页面文案单一来源（在线页与单文件 HTML 共用）。

为什么集中在这里：
- 页面「小结」要回答的是「这一页改变了什么判断」，不是解释章节含义，也不能
  把页头结论句换个说法再讲一遍；每一句都锚本页事实数字或可核对状态，并给出
  判断边界 / 跨页指向，不带操作指令。
- 「读图」只回答怎么读、口径与交互，不写结论；「AI 解释」负责因果层。
  三层文案职责分开，才能消除同一页反复说同一句话的噪音。
- 在线页通过 `manager-series` 的 `report_copy` 字段消费，单文件 HTML 渲染时
  调用本模块，两端共用同一份派生逻辑，不再各写一套文案导致漂移。
"""

from __future__ import annotations

from typing import Any, Dict

#: 证据核对页的五项维度（季报原文锚点 / 言行一致已归基金详情页，不再计入）
EVIDENCE_KEYS = (
    'holdings_detail',
    'scale',
    'holder_structure',
    'profit_fees',
    'peer_quantiles',
)


def _num(value: Any, digits: int = 2, signed: bool = False) -> str:
    if value is None:
        return '—'
    try:
        return f'{float(value):+.{digits}f}' if signed else f'{float(value):.{digits}f}'
    except (TypeError, ValueError):
        return '—'


def _scope(items: Dict[str, Any], key: str) -> Dict[str, Any]:
    value = items.get(key)
    return value if isinstance(value, dict) else {}


def _verdict_summary(fact: Dict[str, Any]) -> str:
    conclusion = _scope(fact, 'conclusion')
    total = conclusion.get('total_count')
    available = conclusion.get('available_count')
    satisfied = conclusion.get('satisfied')
    label = conclusion.get('label') or conclusion.get('tier')
    if total is None or available is None or satisfied is None:
        return '判据覆盖数据不足，暂不给可评估结论；缺口见 06 页。'
    if not available:
        return f'{total} 条判据均不可评估，暂不给结论；缺口见 06 页。'
    return (
        f'{total} 条判据中 {available} 条可评估、{satisfied} 条满足，'
        f'跟踪强度为「{label or "—"}」；结论只覆盖可核对部分，缺口见 06 页。'
    )


def _return_summary(series: Dict[str, Any]) -> str:
    points = _scope(series, 'points')
    days = points.get('aligned')
    if days is None:
        nav = series.get('nav') or []
        bench = dict(series.get('bench') or [])
        days = sum(1 for d, _ in nav if d in bench)
    if not days:
        return '共同交易日不足，不做收益差值判断。'
    return f'这段收益覆盖 {days} 个共同交易日；期末差值只对应当前窗口，换起点可能改变强弱排序，跨区间稳定性见 04 页。'


def _drawdown_summary(fact: Dict[str, Any]) -> str:
    dd = _scope(fact, 'drawdown')
    mdd = dd.get('max_drawdown')
    if mdd is None:
        return '回撤数据不足，不给持有体验结论。'
    recover = dd.get('recover_days')
    days = '至今未修复' if recover is None else f'{_num(recover, 0)} 天修复'
    return f'最大回撤 {_num(mdd)}%、{days}：这轮深跌已在历史净值中走完；单一样本不足以推断下一次回撤也能同样恢复。'


def _timing_summary(series: Dict[str, Any]) -> str:
    annual = series.get('annual') or []
    rolling = series.get('rolling_excess') or []
    if not annual or not rolling:
        return '年度或滚动超额样本不足，无法判断超额是否跨区间稳定。'
    positive_years = sum(1 for row in annual if (row.get('excess') or 0) > 0)
    positive_windows = sum(1 for _, value in rolling if (value or 0) > 0)
    ratio = round(positive_windows / len(rolling) * 100)
    return (
        f'{len(annual)} 个年度中 {positive_years} 年跑赢基准，'
        f'滚动一年超额为正的窗口占 {ratio}%；'
        '超额若集中在少数年份，01 页的跟踪强度就更依赖样本起点。'
    )


def _source_summary(fact: Dict[str, Any]) -> str:
    attr = _scope(fact, 'attribution')
    alpha = attr.get('alpha_annual')
    t = attr.get('alpha_t')
    if attr.get('available') is False or alpha is None or t is None:
        return '因子回归数据不足，不给超额来源判断。'
    if attr.get('significant'):
        return (
            f'扣因子后 α 为 {_num(alpha)}%（t = {_num(t)}），历史超额可与运气区分；'
            '这解释的是过去来源，不保证同一风格继续有效。'
        )
    return f'扣因子后 α 为 {_num(alpha)}%，但 t = {_num(t)} 不足以与运气区分；不能把历史超额归因于可复制的能力。'


def _evidence_summary(fact: Dict[str, Any]) -> str:
    levels = [(_scope(fact, key).get('coverage') or 'unavailable') for key in EVIDENCE_KEYS]
    avail = levels.count('available')
    partial = levels.count('partial')
    missing = len(levels) - avail - partial
    return (
        f'五项证据中 {avail} 项可核对、{partial} 项部分可核对、{missing} 项无数据；'
        '缺失项保留原因，不以 0 或估算值补齐。'
    )


def _review_summary(fact: Dict[str, Any]) -> str:
    review = _scope(fact, 'review_conditions')
    gaps = _scope(review, 'upgrade').get('gaps') or []
    signals = _scope(review, 'downgrade').get('signals') or []
    if not gaps and not signals:
        return '复核条件依据不足，全部口径与局限见下方附录。'
    return f'升级还差 {len(gaps)} 项、下调信号 {len(signals)} 项；后续按这些可观测条件复核，全部口径与局限见下方附录。'


def _return_heading(series: Dict[str, Any]) -> str:
    nav = series.get('nav') or []
    bench = dict(series.get('bench') or [])
    diff = None
    if nav and nav[-1][0] in bench and nav[-1][1] is not None and bench[nav[-1][0]] is not None:
        diff = (nav[-1][1] - bench[nav[-1][0]]) * 100
    if diff is None:
        return '任职以来的收益与基准'
    return f'任职以来{"跑赢" if diff >= 0 else "跑输"}基准 {_num(abs(diff))} 个百分点'


def _drawdown_heading(fact: Dict[str, Any]) -> str:
    dd = _scope(fact, 'drawdown')
    mdd = dd.get('max_drawdown')
    if mdd is None:
        return '回撤：数据不足'
    recover = dd.get('recover_days')
    days = '至今未修复' if recover is None else f'{_num(recover, 0)} 天修复'
    return f'最大回撤 {_num(mdd)}%，{days}'


def _timing_heading(series: Dict[str, Any]) -> str:
    rolling = series.get('rolling_excess') or []
    if not rolling:
        return '超额什么时候出现：样本不足一年'
    positive = sum(1 for _, value in rolling if (value or 0) > 0)
    ratio = round(positive / len(rolling) * 100)
    return f'近一年滚动超额 {_num(rolling[-1][1], 2, True)}%，{ratio}% 的窗口跑赢基准'


def _source_heading(fact: Dict[str, Any]) -> str:
    attr = _scope(fact, 'attribution')
    alpha, t = attr.get('alpha_annual'), attr.get('alpha_t')
    if attr.get('available') is False or alpha is None or t is None:
        return '超额从哪里来：数据不足'
    if attr.get('significant'):
        return f'α {_num(alpha, 2, True)}% 且统计显著（t = {_num(t)}）'
    return f'α {_num(alpha, 2, True)}%，但 t = {_num(t)} 不足以与运气区分'


def _headings(fact: Dict[str, Any], series: Dict[str, Any]) -> Dict[str, str]:
    """页头结论句：报本页算出的事实，不与小结重复。"""
    conclusion = _scope(fact, 'conclusion')
    return {
        'nav-verdict': conclusion.get('summary') or '可评估判据不足，暂不给结论。',
        'nav-return': _return_heading(series),
        'nav-drawdown': _drawdown_heading(fact),
        'nav-timing': _timing_heading(series),
        'nav-source': _source_heading(fact),
        'nav-evidence': '证据核对：把判断回溯到持仓、规模与原文',
        'nav-review': '复核条件不是免责声明，是「他失灵时你会先看到什么」',
    }


def _readers(fact: Dict[str, Any], series: Dict[str, Any]) -> Dict[str, str]:
    annual = series.get('annual') or []
    shape = _scope(fact, 'excess_shape')
    shape_text = (
        f'{shape.get("sample_months") or 0} 个完整月：'
        f'超额为正 {shape.get("positive_months") or 0} 个月、'
        f'为负 {shape.get("negative_months") or 0} 个月。'
        f'{shape.get("basis") or ""}'
    )
    return {
        'return': '起点 = 1；只算共同交易日，停牌日不补 0；切换窗口核对不同起点下的强弱。',
        'drawdown': '曲线从历史高点向下累计，回到 0 才算修复；与净值图共享十字准线对照时点。',
        'rolling': '滚动 252 个交易日复利后相减；曲线跨 0 时不能只看末值。',
        'annual': f'{len(annual)} 个年度样本，不完整年度已标注；点击表头排序，悬停行高亮图中对应年度。',
        'beta': 'β 为正表示与对应风格同向放大；|t| 越大，暴露越不像噪音。',
        'quadrants': '格子内为月均超额，结合胜率判断稳定性；悬停格子或气泡双向高亮。',
        'excess_shape': shape_text if shape.get('available') else '样本不足时不给集中度结论。',
    }


def build_report_copy(fact: Dict[str, Any], series: Dict[str, Any]) -> Dict[str, Dict[str, str]]:
    """按页签给出「页头标题」「小结」「读图」三套文案。

    每页小结只出现一次、放在正文之后；页头标题报事实，读图卡讲方法，
    AI 解释段讲因果，避免同一句话在三层里反复出现。
    """
    fact = fact or {}
    series = series or {}
    return {
        'headings': _headings(fact, series),
        'summaries': {
            'nav-verdict': _verdict_summary(fact),
            'nav-return': _return_summary(series),
            'nav-drawdown': _drawdown_summary(fact),
            'nav-timing': _timing_summary(series),
            'nav-source': _source_summary(fact),
            'nav-evidence': _evidence_summary(fact),
            'nav-review': _review_summary(fact),
        },
        'readers': _readers(fact, series),
    }


__all__ = ['EVIDENCE_KEYS', 'build_report_copy']
