# -*- coding: utf-8 -*-
"""上市公司财报红旗 + 关键指标（#1946）：**纯函数**，零 DB、零 IO。

回答一个问题：**这份财报里有哪些该去核对的事实异常**。

## 口径纪律（改之前先读）

1. **只给事实与阈值，不给评级**：不做 0~100 分、不出 A~D 档、不推导买卖（D112
   「客观参考，非投资建议」）。源 Skill（report-analyst）的五维评分不移植。
2. **档位词表与组合结构清单同一套**（``alert`` / ``watch`` / ``ok`` / ``unknown`` +
   中文标签，从 ``portfolio_structure_checklist`` 导入）——同一页面上两处诊断不应说
   两套话。
3. **缺数记 ``unknown`` 且不当合格**：银行 / 保险没有 ``INVENTORY`` / ``XSMLL``，把它们
   当 0 会直接判出「存货异常」。字段 None ⇒ 该条 ``unknown`` + ``reason``。
4. **年报与季报分开用**：经营现金流、审计意见只认**年报**（季报无审计意见、现金流
   季节性波动会误判）；扣非盈亏、应收/存货增速用**最新报告期**（时效性优先）。
5. **序号从「该做哪一件事」出发**：每条红旗只回答一个可核对的点，不给合计分、
   不做累加去重（没有分数就不需要封顶）。
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence

from app.services.portfolio.portfolio_structure_checklist import (
    LEVEL_ALERT,
    LEVEL_LABELS,
    LEVEL_OK,
    LEVEL_UNKNOWN,
    LEVEL_WATCH,
)

DISCLAIMER = '客观参考，非投资建议'

#: 数据源说明（与 ``services/stock/stock_financial_service`` 的 SOURCE 同源）
SOURCE = 'eastmoney_datacenter_financials（主要指标 / 资产负债表 / 现金流量表）'

#: 经营现金流连续为负：连续「几个年报」为负才报
OCF_NEGATIVE_YEARS = 2

#: 净现比（经营现金流 / 归母净利）背离阈值：低于它且仍盈利 = 利润没变成现金
NCO_NP_BELOW = 0.5

#: 商誉占归母净资产阈值（%）：超过它说明商誉减值风险开始压秤
GOODWILL_RATIO_HIGH_PCT = 30.0

#: 应收 / 存货增速高出营收增速多少个百分点算「显著超营收」
GROWTH_GAP_PCT = 30.0

#: 审计意见里的「标准」字样（年报审计意见字段是中文全称）
_STANDARD_OPINION_TOKEN = '标准无保留'


def _num(value: Any) -> Optional[float]:
    """None / NaN / 非数值 → None，**不补 0**。"""
    if value is None:
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    if out != out:  # noqa: PLR0124 - NaN 自反
        return None
    return out


def _round(value: Optional[float], digits: int = 2) -> Optional[float]:
    return None if value is None else round(value, digits)


def _fmt_pct(value: Optional[float]) -> str:
    return '—' if value is None else f'{value:.2f}%'


def _records_by_date(records: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """按报告期倒序（新 → 旧）；缺 report_date 的行丢弃（它是唯一时序键）。"""
    out = [dict(r) for r in records or [] if r.get('report_date')]
    out.sort(key=lambda r: str(r['report_date']), reverse=True)
    return out


def _annuals(records: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """只留年报（``is_annual`` 为真）。"""
    return [dict(r) for r in records if r.get('is_annual')]


def _latest(records: Sequence[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    return dict(records[0]) if records else None


def _item(
    *,
    key: str,
    title: str,
    level: str,
    value_text: Optional[str],
    threshold_text: Optional[str],
    detail: Optional[str] = None,
    reason: Optional[str] = None,
    report_date: Optional[str] = None,
) -> Dict[str, Any]:
    return {
        'key': key,
        'title': title,
        'level': level,
        'level_label': LEVEL_LABELS.get(level, LEVEL_LABELS[LEVEL_UNKNOWN]),
        'value_text': value_text,
        'threshold_text': threshold_text,
        'detail': detail,
        'reason': reason,
        'report_date': report_date,
    }


def _ocf_negative_check(annuals: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """RF-A 经营现金流连续为负（看年报）：连续 N 年经营现金流 < 0 才报。"""
    title = '经营现金流连续为负'
    threshold = f'连续 {OCF_NEGATIVE_YEARS} 个年报经营现金流为负'
    picks = [dict(r) for r in annuals[:OCF_NEGATIVE_YEARS]]
    if len(picks) < OCF_NEGATIVE_YEARS:
        return _item(
            key='ocf_negative',
            title=title,
            level=LEVEL_UNKNOWN,
            value_text=None,
            threshold_text=threshold,
            reason=f'年报样本不足 {OCF_NEGATIVE_YEARS} 期，无法判断连续性',
        )
    values = [_num(r.get('operate_cash_flow')) for r in picks]
    if any(v is None for v in values):
        return _item(
            key='ocf_negative',
            title=title,
            level=LEVEL_UNKNOWN,
            value_text=None,
            threshold_text=threshold,
            reason='经营现金流字段缺失',
            report_date=picks[0].get('report_date'),
        )
    negative = [v for v in values if v < 0]
    level = LEVEL_ALERT if len(negative) == OCF_NEGATIVE_YEARS else LEVEL_OK
    return _item(
        key='ocf_negative',
        title=title,
        level=level,
        value_text=f'{len(negative)}/{OCF_NEGATIVE_YEARS} 年为负',
        threshold_text=threshold,
        detail='近两年年报经营现金流：' + ' / '.join(f'{v / 1e8:.2f} 亿' for v in values),
        report_date=picks[0].get('report_date'),
    )


def _nco_np_check(annuals: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """RF-B 净现比背离（看最近年报）：仍在盈利但利润没变成现金。"""
    title = '净现比背离'
    threshold = f'净现比 < {NCO_NP_BELOW} 且仍盈利'
    latest = _latest(annuals)
    if latest is None:
        return _item(
            key='nco_np_diverge',
            title=title,
            level=LEVEL_UNKNOWN,
            value_text=None,
            threshold_text=threshold,
            reason='暂无可用的年报数据',
        )
    ocf = _num(latest.get('operate_cash_flow'))
    profit = _num(latest.get('net_profit'))
    ratio: Optional[float] = None
    if ocf is not None and profit not in (None, 0):
        ratio = round(ocf / profit, 2)
    elif _num(latest.get('nco_to_np')) is not None:
        ratio = round(float(latest['nco_to_np']), 2)
    if ratio is None or profit is None:
        return _item(
            key='nco_np_diverge',
            title=title,
            level=LEVEL_UNKNOWN,
            value_text=None,
            threshold_text=threshold,
            reason='经营现金流或净利润字段缺失',
            report_date=latest.get('report_date'),
        )
    if profit <= 0:
        return _item(
            key='nco_np_diverge',
            title=title,
            level=LEVEL_UNKNOWN,
            value_text=f'{ratio:.2f}',
            threshold_text=threshold,
            reason='最近年报未盈利，净现比不作背离判据',
            report_date=latest.get('report_date'),
        )
    level = LEVEL_ALERT if ratio < NCO_NP_BELOW else LEVEL_OK
    return _item(
        key='nco_np_diverge',
        title=title,
        level=level,
        value_text=f'{ratio:.2f}',
        threshold_text=threshold,
        detail=f'经营现金流 {ocf / 1e8:.2f} 亿 / 归母净利 {profit / 1e8:.2f} 亿' if ocf is not None else None,
        report_date=latest.get('report_date'),
    )


def _deducted_loss_check(records: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """RF-C 扣非亏损（看最新报告期）：扣非归母净利 < 0。"""
    title = '扣非亏损'
    threshold = '扣非归母净利 < 0'
    latest = _latest(records)
    if latest is None:
        return _item(
            key='deducted_loss',
            title=title,
            level=LEVEL_UNKNOWN,
            value_text=None,
            threshold_text=threshold,
            reason='暂无可用报告期',
        )
    deducted = _num(latest.get('deducted_net_profit'))
    if deducted is None:
        return _item(
            key='deducted_loss',
            title=title,
            level=LEVEL_UNKNOWN,
            value_text=None,
            threshold_text=threshold,
            reason='扣非归母净利字段缺失',
            report_date=latest.get('report_date'),
        )
    level = LEVEL_ALERT if deducted < 0 else LEVEL_OK
    return _item(
        key='deducted_loss',
        title=title,
        level=level,
        value_text=f'{deducted / 1e8:.2f} 亿',
        threshold_text=threshold,
        report_date=latest.get('report_date'),
    )


def _goodwill_check(annuals: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """RF-D 商誉占净资产过高（看最近年报）。"""
    title = '商誉占净资产过高'
    threshold = f'商誉 / 归母净资产 > {GOODWILL_RATIO_HIGH_PCT:.0f}%'
    latest = _latest(annuals)
    if latest is None:
        return _item(
            key='goodwill_ratio',
            title=title,
            level=LEVEL_UNKNOWN,
            value_text=None,
            threshold_text=threshold,
            reason='暂无可用的年报数据',
        )
    goodwill = _num(latest.get('goodwill'))
    equity = _num(latest.get('parent_equity'))
    # 没有商誉列（未单列 / 为 0）是合法值：商誉 0 不代表「数据不足」
    if goodwill is None and latest.get('goodwill') is None:
        goodwill = 0.0 if latest.get('parent_equity') is not None else None
    if goodwill is None or equity in (None, 0):
        return _item(
            key='goodwill_ratio',
            title=title,
            level=LEVEL_UNKNOWN,
            value_text=None,
            threshold_text=threshold,
            reason='商誉或归母净资产字段缺失',
            report_date=latest.get('report_date'),
        )
    ratio = round(goodwill / equity * 100, 2)
    level = LEVEL_ALERT if ratio > GOODWILL_RATIO_HIGH_PCT else LEVEL_OK
    return _item(
        key='goodwill_ratio',
        title=title,
        level=level,
        value_text=f'{ratio:.2f}%',
        threshold_text=threshold,
        detail=f'商誉 {goodwill / 1e8:.2f} 亿 / 归母净资产 {equity / 1e8:.2f} 亿',
        report_date=latest.get('report_date'),
    )


def _growth_gap_check(records: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """RF-E 应收 / 存货增速显著超营收（看最新报告期）。"""
    title = '应收 / 存货增速超营收'
    threshold = f'增速高出营收 {GROWTH_GAP_PCT:.0f} 个百分点'
    latest = _latest(records)
    if latest is None:
        return _item(
            key='growth_gap',
            title=title,
            level=LEVEL_UNKNOWN,
            value_text=None,
            threshold_text=threshold,
            reason='暂无可用报告期',
        )
    rev_yoy = _num(latest.get('revenue_yoy_pct'))
    ar_yoy = _num(latest.get('accounts_receivable_yoy_pct'))
    inv_yoy = _num(latest.get('inventory_yoy_pct'))
    gaps: List[str] = []
    watch = False
    for label, value in (('应收', ar_yoy), ('存货', inv_yoy)):
        if value is None or rev_yoy is None:
            continue
        gap = round(value - rev_yoy, 2)
        gaps.append(f'{label}同比 {_fmt_pct(value)}（营收 {_fmt_pct(rev_yoy)}）')
        if gap >= GROWTH_GAP_PCT:
            watch = True
    if rev_yoy is None or not gaps:
        return _item(
            key='growth_gap',
            title=title,
            level=LEVEL_UNKNOWN,
            value_text=None,
            threshold_text=threshold,
            reason='营收增速或应收 / 存货增速字段缺失',
            report_date=latest.get('report_date'),
        )
    level = LEVEL_WATCH if watch else LEVEL_OK
    return _item(
        key='growth_gap',
        title=title,
        level=level,
        value_text='、'.join(gaps),
        threshold_text=threshold,
        report_date=latest.get('report_date'),
    )


def _audit_opinion_check(annuals: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """RF-F 非标审计意见（看最近年报）。"""
    title = '非标审计意见'
    threshold = '年报审计意见含「非标准」'
    latest = _latest(annuals)
    if latest is None:
        return _item(
            key='audit_opinion',
            title=title,
            level=LEVEL_UNKNOWN,
            value_text=None,
            threshold_text=threshold,
            reason='暂无可用的年报数据',
        )
    opinion = latest.get('audit_opinion')
    if not opinion:
        return _item(
            key='audit_opinion',
            title=title,
            level=LEVEL_UNKNOWN,
            value_text=None,
            threshold_text=threshold,
            reason='该报告期未披露审计意见',
            report_date=latest.get('report_date'),
        )
    level = LEVEL_OK if _STANDARD_OPINION_TOKEN in str(opinion) else LEVEL_ALERT
    return _item(
        key='audit_opinion',
        title=title,
        level=level,
        value_text=str(opinion),
        threshold_text=threshold,
        report_date=latest.get('report_date'),
    )


def build_financial_flags(records: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """财报红旗清单（纯函数）。

    Args:
        records: 按任意顺序给的三表合并记录（``services/stock/stock_financial_service``
            的 ``records`` 形状）；本函数自己排序。

    Returns:
        ``{available, reason, as_of, items, counts, key_metrics, caveats, disclaimer}``。
        无记录时 ``available=False`` + ``reason``，items 为空、counts 全 0
        （**不把「没数据」说成「没有红旗」**）。
    """
    ordered = _records_by_date(records)
    annuals = _annuals(ordered)
    if not ordered:
        return {
            'available': False,
            'reason': '暂无可用的财务披露数据',
            'as_of': None,
            'items': [],
            'counts': {LEVEL_ALERT: 0, LEVEL_WATCH: 0, LEVEL_OK: 0, LEVEL_UNKNOWN: 0},
            'key_metrics': {},
            'caveats': list(_CAVEATS),
            'disclaimer': DISCLAIMER,
        }
    items = [
        _ocf_negative_check(annuals),
        _nco_np_check(annuals),
        _deducted_loss_check(ordered),
        _goodwill_check(annuals),
        _growth_gap_check(ordered),
        _audit_opinion_check(annuals),
    ]
    counts = {LEVEL_ALERT: 0, LEVEL_WATCH: 0, LEVEL_OK: 0, LEVEL_UNKNOWN: 0}
    for item in items:
        counts[item['level']] = counts.get(item['level'], 0) + 1
    return {
        'available': True,
        'reason': None,
        'as_of': ordered[0].get('report_date'),
        'latest_report_name': ordered[0].get('report_name'),
        'items': items,
        'counts': counts,
        'key_metrics': build_key_metrics(ordered, annuals),
        'caveats': list(_CAVEATS),
        'disclaimer': DISCLAIMER,
    }


def build_key_metrics(ordered: Sequence[Mapping[str, Any]], annuals: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """关键指标子集（#1946 验收第 3 条）：ROE / 营收与净利增速 / 毛利率 / 净现比 / FCF。

    每项 ``{key, label, value, unit, report_date, available}``；缺数 ``value=None``。
    毛利率用最新报告期（银行 / 保险无此字段 → None），现金流口径取年报（避免季节性）。
    """
    latest = _latest(ordered) or {}
    year = _latest(annuals) or {}
    ocf = _num(year.get('operate_cash_flow'))
    capex = _num(year.get('capex'))
    fcf = ocf - capex if ocf is not None and capex is not None else None
    profit = _num(year.get('net_profit'))
    nco_ratio = round(ocf / profit, 2) if ocf is not None and profit not in (None, 0) else None
    if nco_ratio is None:
        nco_ratio = _num(year.get('nco_to_np'))
    metrics = [
        ('roe', 'ROE', _num(latest.get('roe_pct')), '%', latest.get('report_date')),
        (
            'revenue_yoy',
            '营收同比',
            _num(latest.get('revenue_yoy_pct')),
            '%',
            latest.get('report_date'),
        ),
        (
            'net_profit_yoy',
            '归母净利同比',
            _num(latest.get('net_profit_yoy_pct')),
            '%',
            latest.get('report_date'),
        ),
        ('gross_margin', '毛利率', _num(latest.get('gross_margin_pct')), '%', latest.get('report_date')),
        ('nco_np', '净现比（年报）', nco_ratio, '倍', year.get('report_date')),
        ('free_cash_flow', '自由现金流（年报）', fcf, '元', year.get('report_date')),
    ]
    return {
        key: {
            'key': key,
            'label': label,
            'value': _round(value, 4),
            'unit': unit,
            'report_date': report_date,
            'available': value is not None,
        }
        for key, label, value, unit, report_date in metrics
    }


_CAVEATS = [
    '红旗只做事实与阈值标注，不构成评级或买卖建议；缺数的项记「数据不足」，不当作合格',
    '经营现金流、净现比、商誉与审计意见取最近年报；扣非盈亏与应收/存货增速取最新报告期',
    '银行 / 保险等不披露存货、毛利率的行业，对应项记「数据不足」，不按 0 处理',
    '财务数据来自东财 datacenter 公开三表，按需抓取不落库；报告期为披露口径，未做重述校正',
]


__all__ = [
    'DISCLAIMER',
    'GROWTH_GAP_PCT',
    'GOODWILL_RATIO_HIGH_PCT',
    'NCO_NP_BELOW',
    'OCF_NEGATIVE_YEARS',
    'SOURCE',
    'build_financial_flags',
    'build_key_metrics',
]
