# -*- coding: utf-8 -*-
"""穿透股票仓位 vs 风险偏好目标区间（#1943 P1 收口）：**纯函数**。

## 这是整条链上唯一「有阈值」的一段，改动前先读

在此之前，组合体检的「穿透股票仓位」块**只出事实值、档位恒 unknown**——因为库里
没有风险偏好字段（只有 ``Portfolio.purpose`` 一段自由文本）。D202 给 ``portfolios``
加了用户自述的 ``risk_profile``（conservative / balanced / aggressive），本模块把它
翻成一条**目标区间**，再去比实际穿透股票仓位：

    保守 conservative 20% ~ 40%      平衡 balanced 40% ~ 65%      进取 aggressive 65% ~ 90%

（区间取自 fund-portfolio-checkup 的权威表，原样移植，不自造第二套。）

## 档位怎么算（三条，别改口径）

1. **区间内 → ``ok``**（未超阈值）；
2. **区间外 → 告警**：偏离幅度 ≤ ``TOLERANCE_PP`` 个百分点记 ``watch``（留意），
   超过它记 ``alert``（需核查）。偏离幅度 = 到最近区间边界的距离；
3. **没有风险偏好 / 没有仓位数据 → ``unknown``**，理由分别不同（不能用「未设偏好」
   冒充「合格」）。

**不做的事**：不生成买卖动作（「仓位超了要不要减」不由代码代答），不改任何持仓，
只在结构清单里给一行事实 + 档位。区间中线、建议仓位等一律不出。
"""

from __future__ import annotations

from typing import Any, Dict, Optional

#: 风险偏好 → （目标下限 %, 目标上限 %）。原样取自 fund-portfolio-checkup 权威表。
RISK_PROFILE_BANDS: Dict[str, tuple] = {
    'conservative': (20.0, 40.0),
    'balanced': (40.0, 65.0),
    'aggressive': (65.0, 90.0),
}

#: 中文标签（与前端下拉文案逐字一致；前后端不各写一套）
RISK_PROFILE_LABELS: Dict[str, str] = {
    'conservative': '保守',
    'balanced': '平衡',
    'aggressive': '进取',
}

#: 偏离在区间外多少个百分点内记「留意」，超过记「需核查」
TOLERANCE_PP = 5.0

LEVELS = ('alert', 'watch', 'ok', 'unknown')


def band_of(risk_profile: Optional[str]) -> Optional[tuple]:
    """风险偏好 → (下限, 上限)；认不出 / 未设返回 None。"""
    if not risk_profile:
        return None
    return RISK_PROFILE_BANDS.get(str(risk_profile).strip().lower())


def band_text(risk_profile: Optional[str]) -> Optional[str]:
    """区间文案（给清单的 ``threshold_text``）：``目标 40%~65%``；未设返回 None。"""
    band = band_of(risk_profile)
    if band is None:
        return None
    return f'目标 {band[0]:.0f}%~{band[1]:.0f}%'


def assess(equity_pct: Optional[float], risk_profile: Optional[str]) -> Dict[str, Any]:
    """穿透股票仓位 vs 风险偏好区间 → 档位 + 文案（纯函数）。

    Returns:
        ``{available, level, level_label, deviation_pp, band, band_text, profile,
        profile_label, reason}``；``level`` 取 ``alert/watch/ok/unknown``。
    """
    label = RISK_PROFILE_LABELS.get(str(risk_profile or '').strip().lower())
    band = band_of(risk_profile)
    result: Dict[str, Any] = {
        'available': False,
        'level': 'unknown',
        'level_label': '',
        'deviation_pp': None,
        'band': list(band) if band else None,
        'band_text': band_text(risk_profile),
        'profile': risk_profile if band else None,
        'profile_label': label if band else None,
        'reason': None,
    }
    if band is None:
        result['reason'] = '组合未设置风险偏好（保守 / 平衡 / 进取），只列事实值'
        return result
    if equity_pct is None:
        result['reason'] = '暂无穿透股票仓位数据'
        return result
    low, high = band
    value = float(equity_pct)
    deviation = 0.0
    if value < low:
        deviation = round(low - value, 2)
    elif value > high:
        deviation = round(value - high, 2)
    if deviation == 0:
        level, level_label = 'ok', '在目标区间内'
    elif deviation <= TOLERANCE_PP:
        level, level_label = 'watch', '略偏离目标区间'
    else:
        level, level_label = 'alert', '偏离目标区间'
    result.update(
        {
            'available': True,
            'level': level,
            'level_label': level_label,
            'deviation_pp': deviation,
            'reason': None,
        }
    )
    return result


__all__ = [
    'LEVELS',
    'RISK_PROFILE_BANDS',
    'RISK_PROFILE_LABELS',
    'TOLERANCE_PP',
    'assess',
    'band_of',
    'band_text',
]
