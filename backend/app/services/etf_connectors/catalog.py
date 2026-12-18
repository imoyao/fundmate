# -*- coding: utf-8 -*-
"""把 ETF 数据能力派生为「数据连接页」的服务卡片（static_token 型）。

设计：连接卡的动作清单从 :data:`services.etf_connectors.service.CAPABILITIES` 派生，
不在 provider_catalog 里重复写死。新增/下架能力只改 CAPABILITIES 一处。
"""

from __future__ import annotations

from typing import Any, Dict, List

from app.services.etf_connectors.service import CAPABILITIES

#: provider → 卡片展示元数据（名称/描述/图标/排序）
_CARD_META: Dict[str, Dict[str, Any]] = {
    'htbr': {
        'name': '华泰柏瑞ETF',
        'description': 'ETF/指数/基金数据（PCF清单、估值分位、盈利预测、经理画像），用你自己的 API Key',
        'icon_key': 'htbr',
        'sort_order': 50,
    },
    'efund': {
        'name': '易方达指数直通车',
        'description': '全市场指数/ETF/场外基金数据（筛选排序、反查、分红、估值分位），用你自己的 API Key',
        'icon_key': 'efund',
        'sort_order': 51,
    },
    'etfirst': {
        'name': '南方基金ETFirst',
        'description': '指数/ETF/场外数据与实时溢折率、资金流、市场资讯，用你自己的 API Key',
        'icon_key': 'etfirst',
        'sort_order': 52,
    },
    'fsfund': {
        'name': '华宝基金ETF指数',
        'description': '指数/ETF/联接基金数据（动态接口、基金360、Alpha/Beta/信息比率），用你自己的 API Key',
        'icon_key': 'fsfund',
        'sort_order': 53,
    },
}


def etf_catalog_entries() -> List[Dict[str, Any]]:
    """生成四家 ETF 数据连接卡（动作从 CAPABILITIES 派生）。"""
    entries: List[Dict[str, Any]] = []
    for provider, meta in _CARD_META.items():
        actions = [
            {
                'action_key': cap.key,
                'name': cap.label,
                'summary': cap.summary,
                'capability_group': 'ETF与指数数据',
                'capability_tag': '',
                'tool_name': cap.key,
            }
            for cap in CAPABILITIES
            if cap.provider == provider
        ]
        entries.append(
            {
                'provider': provider,
                'name': meta['name'],
                'description': meta['description'],
                'icon_key': meta['icon_key'],
                'auth_types': ['static_token'],
                'preferred_auth_type': 'static_token',
                'supports_sync': False,
                'sort_order': meta['sort_order'],
                'actions': actions,
            }
        )
    return entries


__all__ = ['etf_catalog_entries']
