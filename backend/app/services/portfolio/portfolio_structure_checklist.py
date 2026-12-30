# -*- coding: utf-8 -*-
"""组合结构清单（#1943 P1）：把已有的事实块汇总成一张「红黄绿」阈值诊断表。

回答的是「这一篮子基金，结构上有哪些项已经越过阈值」。**只做汇总，不新增任何取数**：
四项的值全部来自 ``portfolio_source_concentration`` 已算好的事实块
（同源集中 / 基金权重集中 / 穿透股票仓位），本模块是**纯函数**（无 DB、无 IO）。

## 为什么不做 0~100 总分

源 Skill（fund-portfolio-checkup）用「红 −15 / 黄 −5、黄项封顶 25」换算成 A/B/C/D 档。
本仓不跟进：总分会被读成「这个组合好不好」，而 **阈值诊断 ≠ 评级**，更不等于
收益预期或买卖建议（D112「客观参考，非投资建议」）。故这里只给**逐项档位 + 计数**
（``counts``），不给合计分。

## 也刻意不做「扣分去重」

源 Skill 的「黄项封顶 25」是在防止同一份风险被扣两次分。本仓没有分数，就不需要
封顶；但同一件事的**两个视角**（同一经理 / 同一管理人）确实会同时命中，故在
``caveats`` 里写明「两条同属一份同源风险，不做累加」——让读的人自己判断，而不是
用一个分数替他判断。

## 档位词表对齐（不另造）

- 同源集中：``red`` / ``yellow`` / ``ok`` / ``unknown``（``concentration_level``）；
- 权重集中：``caution`` / ``watch`` / ``info``（``rebalance_reference_rules.weight_level``）
  ⇒ 在清单里按严重度记成 ``alert`` / ``watch`` / ``ok``，**阈值本身一个字没改**；
- 穿透股票仓位：库里没有风险偏好（只有 ``Portfolio.purpose`` 自由文本）⇒
  **只出事实值，档位恒为 ``unknown``**（不拿拍脑袋的区间充当判据）。
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional

DISCLAIMER = '客观参考，非投资建议'
SOURCE = 'positions / funds / fund_managers / managers / fund_weight / equity_position'

LEVEL_ALERT = 'alert'
LEVEL_WATCH = 'watch'
LEVEL_OK = 'ok'
LEVEL_UNKNOWN = 'unknown'

LEVEL_LABELS: Dict[str, str] = {
    LEVEL_ALERT: '需核查',
    LEVEL_WATCH: '留意',
    LEVEL_OK: '未超阈值',
    LEVEL_UNKNOWN: '数据不足',
}

#: 权重档（rebalance_reference_rules）→ 清单严重度词表。阈值不变，只是换词表。
_WEIGHT_LEVEL_MAP = {'caution': LEVEL_ALERT, 'watch': LEVEL_WATCH, 'info': LEVEL_OK}

_CONS_LEVEL_MAP = {'red': LEVEL_ALERT, 'yellow': LEVEL_WATCH, 'ok': LEVEL_OK, 'unknown': LEVEL_UNKNOWN}

#: 风险偏好目标区间档（analytics.equity_risk_band）→ 清单严重度词表，与 _CONS_LEVEL_MAP 同表。
_BAND_LEVEL_MAP = {'alert': LEVEL_ALERT, 'watch': LEVEL_WATCH, 'ok': LEVEL_OK, 'unknown': LEVEL_UNKNOWN}

_CAVEATS = (
    '同一组基金可能同时命中「同一基金经理」与「同一管理人」，属同一份同源风险的两个视角，不做累加',
    '穿透股票仓位目前没有目标区间可比（库里无风险偏好字段），只列事实值，不给红黄档',
    '阈值只做标注，不构成买卖建议；缺数的项记「数据不足」，不当作合格',
)


def _item(
    *,
    key: str,
    title: str,
    level: str,
    value_pct: Optional[float],
    subject: Optional[str],
    threshold_text: Optional[str],
    note: Optional[str] = None,
    detail: Optional[str] = None,
) -> Dict[str, Any]:
    return {
        'key': key,
        'title': title,
        'level': level,
        'level_label': LEVEL_LABELS.get(level, LEVEL_LABELS[LEVEL_UNKNOWN]),
        'value_pct': value_pct,
        'subject': subject,
        'threshold_text': threshold_text,
        'note': note,
        'detail': detail,
    }


def _concentration_item(
    key: str,
    title: str,
    block: Mapping[str, Any],
    *,
    red_pct: float,
    yellow_pct: float,
    min_funds: int,
) -> Dict[str, Any]:
    """同源集中块 → 清单行：取暴露最高的那一组（``groups`` 已按曝光降序）。"""
    threshold_text = f'红 >{red_pct:.0f}% / 黄 >{yellow_pct:.0f}%'
    groups = block.get('groups') or []
    if block.get('available') is not True:
        return _item(
            key=key,
            title=title,
            level=LEVEL_UNKNOWN,
            value_pct=None,
            subject=None,
            threshold_text=threshold_text,
            note=block.get('reason'),
        )
    if not groups:
        return _item(
            key=key,
            title=title,
            level=LEVEL_UNKNOWN,
            value_pct=None,
            subject=None,
            threshold_text=threshold_text,
            note=f'组内基金数不足 {min_funds} 只，未形成同源集中诊断',
        )
    top = groups[0]
    level = _CONS_LEVEL_MAP.get(str(top.get('level')), LEVEL_UNKNOWN)
    return _item(
        key=key,
        title=title,
        level=level,
        value_pct=top.get('exposure_pct'),
        subject=top.get('name'),
        threshold_text=threshold_text,
        detail=f'{top.get("fund_count")} 只基金合计',
    )


def _weight_item(block: Mapping[str, Any]) -> Dict[str, Any]:
    """基金权重集中块 → 清单行：看第一大占比（``top1_pct``）。"""
    thresholds = block.get('thresholds') or {}
    watch = thresholds.get('watch_pct')
    caution = thresholds.get('caution_pct')
    threshold_text = f'留意 ≥{watch:.0f}% / 偏高 ≥{caution:.0f}%' if watch is not None and caution is not None else None
    if block.get('available') is not True:
        return _item(
            key='fund_weight',
            title='单一基金权重',
            level=LEVEL_UNKNOWN,
            value_pct=None,
            subject=None,
            threshold_text=threshold_text,
            note=block.get('reason'),
        )
    level = _WEIGHT_LEVEL_MAP.get(str(block.get('level')), LEVEL_UNKNOWN)
    return _item(
        key='fund_weight',
        title='单一基金权重',
        level=level,
        value_pct=block.get('top1_pct'),
        subject='第一大持仓基金',
        threshold_text=threshold_text,
        detail=(
            f'有效基金数 {block.get("effective_fund_count")}、HHI {block.get("hhi")}'
            if block.get('effective_fund_count') is not None and block.get('hhi') is not None
            else None
        ),
    )


def _equity_item(block: Mapping[str, Any]) -> Dict[str, Any]:
    """穿透股票仓位 → 清单行。有风险偏好就比目标区间（D202），没有就记「数据不足」。"""
    if block.get('available') is not True:
        return _item(
            key='equity_exposure',
            title='穿透股票仓位',
            level=LEVEL_UNKNOWN,
            value_pct=None,
            subject=None,
            threshold_text='无目标区间',
            note=block.get('reason'),
        )
    band = block.get('risk_band') or {}
    coverage = block.get('coverage_pct')
    detail = f'覆盖持仓市值 {coverage:.2f}%' if coverage is not None else None
    level = _BAND_LEVEL_MAP.get(str(band.get('level')), LEVEL_UNKNOWN)
    threshold_text = band.get('band_text') or '无目标区间'
    note = band.get('reason') or '未设风险偏好目标区间，只列事实值'
    if band.get('profile_label'):
        note = f'风险偏好：{band["profile_label"]}（{band.get("level_label") or ""}）'
    if band.get('deviation_pp'):
        note = f'{note}，偏离 {band["deviation_pp"]:.2f} 个百分点'
    return _item(
        key='equity_exposure',
        title='穿透股票仓位',
        level=level,
        value_pct=block.get('equity_pct'),
        subject='组合加权',
        threshold_text=threshold_text,
        note=note,
        detail=detail,
    )


def _counts(items: List[Mapping[str, Any]]) -> Dict[str, int]:
    counts = {LEVEL_ALERT: 0, LEVEL_WATCH: 0, LEVEL_OK: 0, LEVEL_UNKNOWN: 0}
    for item in items:
        level = str(item.get('level'))
        if level in counts:
            counts[level] += 1
    return counts


def build_structure_checklist(
    *,
    manager_block: Mapping[str, Any],
    company_block: Mapping[str, Any],
    weight_block: Mapping[str, Any],
    equity_block: Mapping[str, Any],
    manager_red_pct: float,
    manager_yellow_pct: float,
    company_red_pct: float,
    company_yellow_pct: float,
    min_funds: int,
    as_of: Optional[str],
    available: bool = True,
    reason: Optional[str] = None,
) -> Dict[str, Any]:
    """把四块事实汇总成结构清单（纯函数）。

    Args:
        manager_block / company_block / weight_block / equity_block: 已算好的事实块
            （各自的 ``available / reason / …`` 原样透传，缺数记「数据不足」）。
        *_red_pct / *_yellow_pct / min_funds: 阈值（调用方给，本模块不自持常量，
            避免与 ``portfolio_source_concentration`` 各存一份）。
        as_of: 口径日期。
        available / reason: 整体是否可算（持仓聚合失败时为 False，四条全落 unknown）。
    """
    if not available:
        items = [
            _item(
                key='manager_concentration',
                title='同一基金经理集中',
                level=LEVEL_UNKNOWN,
                value_pct=None,
                subject=None,
                threshold_text=f'红 >{manager_red_pct:.0f}% / 黄 >{manager_yellow_pct:.0f}%',
                note=reason,
            ),
            _item(
                key='company_concentration',
                title='同一管理人集中',
                level=LEVEL_UNKNOWN,
                value_pct=None,
                subject=None,
                threshold_text=f'红 >{company_red_pct:.0f}% / 黄 >{company_yellow_pct:.0f}%',
                note=reason,
            ),
            _weight_item({'available': False, 'reason': reason}),
            _equity_item({'available': False, 'reason': reason}),
        ]
    else:
        items = [
            _concentration_item(
                'manager_concentration',
                '同一基金经理集中',
                manager_block,
                red_pct=manager_red_pct,
                yellow_pct=manager_yellow_pct,
                min_funds=min_funds,
            ),
            _concentration_item(
                'company_concentration',
                '同一管理人集中',
                company_block,
                red_pct=company_red_pct,
                yellow_pct=company_yellow_pct,
                min_funds=min_funds,
            ),
            _weight_item(weight_block),
            _equity_item(equity_block),
        ]

    return {
        'available': available,
        'reason': reason,
        'source': SOURCE,
        'as_of': as_of,
        'age_note': '四项均来自当前持仓市值与基金最新公开披露，缺数记「数据不足」不补 0',
        'items': items,
        'counts': _counts(items),
        'caveats': list(_CAVEATS),
        'disclaimer': DISCLAIMER,
    }


__all__ = [
    'DISCLAIMER',
    'LEVEL_ALERT',
    'LEVEL_LABELS',
    'LEVEL_OK',
    'LEVEL_UNKNOWN',
    'LEVEL_WATCH',
    'build_structure_checklist',
]
