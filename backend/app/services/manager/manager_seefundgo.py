# -*- coding: utf-8 -*-
"""基金经理详情页「见基行事深画像」卡片的数据编排（2026-12-17）。

职责：把 fundmate 内部的 ``mgr_code`` 映射到见基行事 ``sfg_manager`` 的入参
（``name`` + ``inst_name``，**两者都必填**），调 seefundgo 直调 service，再按
**合规边界**只保留客观数据 section——「经理画像 / 分年度业绩 / 风格 / 换手 /
行业配置」等事实字段可展示；主观「观点 / 报告文本」一律过滤，不给「点评好坏」
留口子（与 intent_guard B3 同一条红线）。

失败一律降级返回 ``{'items': [], 'degraded': True, ...}``，不抛异常——详情页非
核心区块，外部源失败不该拖垮整页。积分是用户自付费，故调用带按天缓存（service 层）。
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from app.services.manager.manager_profile import build_manager_profile
from app.services.seefundgo_service import call as sfg_call

#: 允许展示的客观 section 标签（其余如「观点 / 报告文本」过滤掉）
_ALLOWED_LABELS = frozenset({
    '经理画像',
    '分年度业绩',
    '风格',
    '换手',
    '行业配置',
})

#: 定期报告观点里**默认展示**的字段：经理本人在法定定期报告里的原话 + 披露元数据。
#: 这是客观事实（「某人在某报告里写了 X」），不是 fundmate / 平台的评价。
_OPINION_PUBLIC_FIELDS = ('opinion', 'info_source', 'publish_date', 'end_date', 'symbol')
#: 定期报告观点里**默认折叠**的字段：见基行事平台用 AI 从报告里抽的定性标签与
#: 行业买卖倾向——属第三方平台的判断（非披露原文），前端折叠 + 点击展开 + 明确
#: 标注「平台判断，仅供参考」。不能直接平铺，否则等于 fundmate 背书这些评价。
_OPINION_PLATFORM_FIELDS = (
    'style_type', 'style_reason', 'style_attitude', 'style_content_quality',
    'style_investment_concept', 'style_strategic',
    'buy_industry', 'sell_industry', 'unclear_industry',
)


def _build_opinions(name: str, inst: str, user_id: str) -> Dict[str, Any]:
    """定期报告观点：经理原话默认展示，平台 AI 定性标签分离到 platform_view。

    失败一律降级为空（观点是增值区，不拖累客观画像）。缓存由 service 层按能力
    处理（7 天），不烧重复积分。
    """
    empty: Dict[str, Any] = {'opinions': [], 'opinion_attribution': '', 'opinion_disclaimer': ''}
    res = sfg_call(
        'manager_opinion',
        {'params': {'manager': name, 'inst_name': inst}},
        user_id=user_id,
        question=f'基金经理 {name}（{inst}）在定期报告里的观点原文',
    )
    if not res.get('ok'):
        return empty

    payload = res.get('data') or {}
    attribution = payload.get('_source') or payload.get('_attribution', {}).get('line', '')
    disclaimer = payload.get('_attribution', {}).get('disclaimer', '') if isinstance(
        payload.get('_attribution'), dict) else ''
    opinions = []
    for row in payload.get('items') or []:
        if not isinstance(row, dict) or not (row.get('opinion') or '').strip():
            continue  # 无原话不展示（避免空壳 + 只有平台标签）
        opinions.append({
            'public': {k: row.get(k) for k in _OPINION_PUBLIC_FIELDS},
            'platform_view': {k: row.get(k) for k in _OPINION_PLATFORM_FIELDS
                              if row.get(k) not in (None, '', [])},
        })
    return {'opinions': opinions, 'opinion_attribution': attribution,
            'opinion_disclaimer': disclaimer}


def build_manager_deep_profile(db, mgr_code: str, user_id: str) -> Optional[Dict[str, Any]]:
    """经理深画像：内部码 → sfg_manager → 客观 section 过滤。

    Returns:
        ``None`` 表示经理不存在（调用方转 404）；否则返回
        ``{'name': str, 'sections': [...], 'degraded': bool, 'attribution': str}``。
    """
    profile = build_manager_profile(db, mgr_code, fund_limit=1)
    if profile is None:
        return None

    name = profile.get('name') or ''
    inst = profile.get('company') or profile.get('company_full_name') or ''
    base: Dict[str, Any] = {
        'name': name,
        'inst_name': inst,
        'sections': [],
        'degraded': False,
        'attribution': '',
        'opinions': [],
        'opinion_attribution': '',
        'opinion_disclaimer': '',
    }
    if not name or not inst:
        # sfg_manager 要 name+inst_name 都必传；缺一即降级，不猜
        return {**base, 'degraded': True}

    res = sfg_call(
        'manager',
        {'name': name, 'inst_name': inst},
        user_id=str(user_id),
        question=f'基金经理 {name}（{inst}）的客观画像与业绩',
    )
    if not res.get('ok'):
        return {**base, 'degraded': True}

    sections = []
    for item in (res.get('data') or {}).get('items') or []:
        if not isinstance(item, dict) or not item.get('ok'):
            continue
        if str(item.get('label') or '') not in _ALLOWED_LABELS:
            continue  # 主观 section 过滤（合规边界）
        sections.append({'label': item['label'], 'data': item.get('data')})

    return {
        **base,
        'sections': sections,
        'degraded': False,
        'attribution': (res.get('data') or {}).get('_source') or '',
        **_build_opinions(name, inst, user_id),
    }


__all__ = ['build_manager_deep_profile']
