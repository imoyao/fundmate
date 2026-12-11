# -*- coding: utf-8 -*-
"""产品 → 温度计绑定：把「这只产品该看哪个温度」算出来，而不是让用户手工配。

## 为什么不做「行业配置推导主题」

第一反应是拿 ``fund_industry_allocs`` 算暴露：军工产品 = 国防军工占比高。
**这条在数据上走不通**——该表的口径是证监会门类（``scheme='csrc'``，A~S 单字母），
军工属于「制造业」（C），与消费、机械、医药同门；GICS 侧只有「工业」板块，同样盖住
军工与航运。用它会得出「军工基金 = 制造业基金」，与全市场温度无异，属于**看起来
有数据、实际没有信息**。

## 所以只认两把尺子 + 一个兜底

1. **用户自己的标签/分组**（``watchlist_tag_defs`` / ``watchlist_groups``）——最高置信；
2. **产品名称关键词**（红利/股息、军工/国防、转债…）——中置信；
3. 都不命中 ⇒ 落到**综合市场温度**，并标 ``needs_review=True``。

第 3 条是刻意的：产品主题「定义不明确」时，正确的做法不是硬猜一个主题温度
（猜错会让用户在错误的信号上做决策），而是**明确告诉用户「没识别出来，先按综合看」**，
把「猜」变成可见的待办。置信度随卡片一起返回，前端据此显示「自动识别 / 待确认」。
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional, Sequence

from app.services.thermometer.registry import FALLBACK_KEY, SPECS, ThermometerSpec

#: 均衡型产品的名称特征：命中即绑定综合温度，算是「识别成功」而非兜底
COMPOSITE_KEYWORDS = (
    '均衡',
    '平衡',
    '全天候',
    '多资产',
    '目标风险',
    '稳健配置',
    '灵活配置',
    '股债',
    '固收+',
    '固收加',
)


def bindable_specs() -> Sequence[ThermometerSpec]:
    return tuple(spec for spec in SPECS if spec.bindable)


def _topic_keywords() -> List[tuple[str, str]]:
    """(关键词, 温度计 key)，按关键词长度降序，避免「军工」被「工」类短词先命中。"""
    pairs = [(kw, spec.key) for spec in bindable_specs() for kw in spec.topic_keywords]
    return sorted(pairs, key=lambda p: -len(p[0]))


def _hit(text: str, keywords: Iterable[str]) -> Optional[str]:
    for kw in keywords:
        if kw and kw in text:
            return kw
    return None


def classify_product(
    name: str,
    tags: Sequence[str] = (),
    groups: Sequence[str] = (),
) -> Dict[str, Any]:
    """单个产品 → 温度计。纯函数，可单测。

    Returns:
        ``{'key', 'confidence', 'reason', 'needs_review', 'matched'}``
        confidence: high（用户标签）/ medium（名称）/ low（兜底）
    """
    text = (name or '').strip()
    user_text = ' '.join([*tags, *groups])
    pairs = _topic_keywords()

    if user_text:
        for kw, key in pairs:
            if kw in user_text:
                return {
                    'key': key,
                    'confidence': 'high',
                    'reason': f'你的标签/分组含「{kw}」',
                    'needs_review': False,
                    'matched': kw,
                }
        for kw in COMPOSITE_KEYWORDS:
            if kw in user_text:
                return {
                    'key': FALLBACK_KEY,
                    'confidence': 'high',
                    'reason': f'你的标签/分组含「{kw}」',
                    'needs_review': False,
                    'matched': kw,
                }

    for kw, key in pairs:
        if kw in text:
            return {
                'key': key,
                'confidence': 'medium',
                'reason': f'名称含「{kw}」',
                'needs_review': False,
                'matched': kw,
            }
    hit = _hit(text, COMPOSITE_KEYWORDS)
    if hit:
        return {
            'key': FALLBACK_KEY,
            'confidence': 'medium',
            'reason': f'名称含「{hit}」',
            'needs_review': False,
            'matched': hit,
        }

    return {
        'key': FALLBACK_KEY,
        'confidence': 'low',
        'reason': '未识别主题，按综合市场温度观察',
        'needs_review': True,
        'matched': '',
    }


def _watchlist_rows(db, family_id: int) -> List[Dict[str, Any]]:
    from app.domains.watchlist.models import (
        WatchlistGroup,
        WatchlistItem,
        WatchlistItemGroup,
        WatchlistItemTag,
        WatchlistTagDef,
    )

    items = db.query(WatchlistItem).filter(WatchlistItem.family_id == family_id).all()
    if not items:
        return []
    ids = [item.id for item in items]

    # 标签/分组各一次关联查询 + 一次定义查询：join 到定义表容易把两个多对多
    # 混在同一行（同一标的既是「红利」标签又在「核心仓」分组时行数相乘），
    # 故按 id 分开取、在 Python 侧归并。
    tag_map: Dict[int, List[str]] = {}
    for item_id, tag_id in db.query(WatchlistItemTag.item_id, WatchlistItemTag.tag_id).filter(
        WatchlistItemTag.item_id.in_(ids)
    ):
        tag_map.setdefault(item_id, []).append(str(tag_id))
    tag_names = {str(t.id): t.name for t in db.query(WatchlistTagDef).filter(WatchlistTagDef.family_id == family_id)}

    group_map: Dict[int, List[str]] = {}
    for item_id, group_id in db.query(WatchlistItemGroup.item_id, WatchlistItemGroup.group_id).filter(
        WatchlistItemGroup.item_id.in_(ids)
    ):
        group_map.setdefault(item_id, []).append(str(group_id))
    group_names = {str(g.id): g.name for g in db.query(WatchlistGroup).filter(WatchlistGroup.family_id == family_id)}

    rows = []
    for item in items:
        rows.append(
            {
                'symbol': item.symbol,
                'name': item.name or item.symbol,
                'asset_type': item.asset_type or '',
                'origin': 'watch',
                'tags': [tag_names[t] for t in tag_map.get(item.id, []) if t in tag_names],
                'groups': [group_names[g] for g in group_map.get(item.id, []) if g in group_names],
            }
        )
    return rows


def _holding_rows(db, family_id: int) -> List[Dict[str, Any]]:
    from app.domains.positions.models import Position

    positions = db.query(Position).filter(Position.family_id == family_id, Position.quantity > 0).all()
    return [
        {
            'symbol': pos.symbol,
            'name': pos.name or pos.symbol,
            'asset_type': pos.asset_type or '',
            'origin': 'holding',
            'tags': [],
            'groups': [],
        }
        for pos in positions
    ]


def collect_products(db, family_id: int) -> List[Dict[str, Any]]:
    """家庭范围内「持仓 + 自选」的产品清单，逐条附上温度计判定。

    同一代码在持仓与自选中出现时以持仓为准（有持仓才谈得上「影响我」），
    但自选的标签/分组仍会并入判定依据——用户往往在自选里写主题标签。
    """
    seen: Dict[str, Dict[str, Any]] = {}
    holdings = _holding_rows(db, family_id)
    watches = _watchlist_rows(db, family_id)
    for row in [*watches, *holdings]:
        symbol = row['symbol']
        if symbol in seen:
            merged = seen[symbol]
            merged['tags'] = list({*merged['tags'], *row['tags']})
            merged['groups'] = list({*merged['groups'], *row['groups']})
            if row['origin'] == 'holding':
                merged['origin'] = 'holding'
                merged['name'] = row['name']
            continue
        seen[symbol] = dict(row)

    products = []
    for row in seen.values():
        verdict = classify_product(row['name'], row.get('tags') or [], row.get('groups') or [])
        products.append({**row, **verdict})
    products.sort(key=lambda p: (p['origin'] != 'holding', p['name']))
    return products


def summarise(products: Sequence[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """按温度计 key 汇总：数量 + 前三个名字（前端卡片上的「相关持仓 N」）。"""
    summary: Dict[str, Dict[str, Any]] = {}
    for product in products:
        key = product['key']
        bucket = summary.setdefault(
            key,
            {'count': 0, 'names': [], 'symbols': [], 'needs_review': 0, 'holding_count': 0},
        )
        bucket['count'] += 1
        bucket['symbols'].append(product['symbol'])
        bucket['holding_count'] += 1 if product['origin'] == 'holding' else 0
        bucket['needs_review'] += 1 if product.get('needs_review') else 0
        if len(bucket['names']) < 3:
            bucket['names'].append(product['name'])
    return summary
