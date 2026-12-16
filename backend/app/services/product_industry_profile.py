# -*- coding: utf-8 -*-
# File : product_industry_profile.py
# app/services/product_industry_profile.py
"""产品行业背景（详情页「市场背景」卡 · 形态二）。

## 回答的问题

「这只标的处在哪一申万一级行业、这个行业现在热不热」——本服务只回答前半句：
给出可与行业拥挤度**按代码精确对齐**的申万一级归属；后半句由前端拿
``industries[].industry_code`` 去 ``/api/temperature/multi?source=industry_crowding`` 取。

## 为什么用 security_industry_maps(sw1) 而不是别的来源

- ``resolve`` 不返回行业字段；``stock-profile.sector`` 是东财口径、填充率有限，
  既对不齐申万代码也覆盖不了全行业；
- 基金行业配置表（``fund_industry_allocs``）是**证监会 / GICS** 口径，与申万
  ``801xxx`` 语义不同，跨体系对齐是错的，故本服务刻意不碰基金侧；
- ``sw1`` 覆盖直持证券（股票 / ETF / 可转债），且 ``industry_code`` 是裸六位码
  （如 ``801010``），与拥挤度 ``item_code``（``list_sw_industries()`` 去后缀后
  的裸码）**同构**，不需要中文模糊匹配。

## 指数为什么走成分聚合

指数本身没有行业归属字段。经 ``index_constituents`` 取成分股，再逐只查 ``sw1``
映射，按**成分股只数**聚合成行业分布并取前若干项。这是「成分股的申万归属分布」，
**不是指数官方行业权重**——响应 ``note`` 明写这一口径，``coverage`` 披露有多少
成分股真正命中映射，绝不把未命中的当成「没有行业」。

## 降级的诚实语义

无 sw1 映射 / 指数无成分数据 → 返回 ``None``，视图回 ``data: null``（而非 404）：
「这只标的没有申万行业背景」与「标的不存在」是两件事，前端据此渲染空态，
不把「没数」显示成 0。
"""

from __future__ import annotations

from collections import Counter
from datetime import date
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.core.symbol_utils import bare_code
from app.domains.indices.models import IndexConstituent
from app.domains.securities.models import SecurityIndustryMap

SW1_SCHEME = 'sw1'
MAX_INDUSTRIES = 5
BASIS_DIRECT = 'direct'
BASIS_INDEX = 'index_constituents'
INDEX_NOTE = '按指数成分股的申万一级归属统计（按成分股只数），非指数官方行业权重'


def _load_sw1(db: Session, codes: List[str]) -> Dict[str, Tuple[str, str, Optional[date]]]:
    """裸码 → (行业代码, 行业名, 映射生效日)；只取 ``sw1``，绝不混入其它体系。

    ``(symbol, scheme)`` 在表上有唯一约束，故每码最多一行，不需要按报告期去重
    （这正是不复用 ``penetration._load_industry_map`` 的原因：那张是基金按报告期
    披露的配置表，键与语义都不同）。
    """
    code_list = sorted({c for c in codes if c})
    if not code_list:
        return {}
    rows = (
        db.query(
            SecurityIndustryMap.symbol,
            SecurityIndustryMap.industry_code,
            SecurityIndustryMap.industry_name,
            SecurityIndustryMap.effective_date,
        )
        .filter(SecurityIndustryMap.scheme == SW1_SCHEME, SecurityIndustryMap.symbol.in_(code_list))
        .all()
    )
    return {sym: (code, name or '', eff) for sym, code, name, eff in rows}


def _item(industry_code: str, industry_name: str, count: int, total: int) -> Dict[str, Any]:
    """单项行业分布：占比以**命中映射的样本**为分母，未命中的不硬凑进分子分母。"""
    return {
        'industry_code': industry_code,
        'industry_name': industry_name,
        'constituent_count': count,
        'share_pct': round(count * 100.0 / total, 2) if total else None,
    }


def _build_direct(db: Session, code: str, asset_type: Optional[str]) -> Optional[Dict[str, Any]]:
    """股票 / ETF：一码一行业，直接出单元素 ``industries``。"""
    mapped = _load_sw1(db, [code]).get(code)
    if mapped is None:
        return None
    industry_code, industry_name, effective_date = mapped
    item = _item(industry_code, industry_name, 1, 1)
    return {
        'symbol': code,
        'asset_type': asset_type or 'stock',
        'scheme': SW1_SCHEME,
        'basis': BASIS_DIRECT,
        'industries': [item],
        'primary': item,
        'coverage': {'mapped': 1, 'total': 1},
        'effective_date': effective_date.isoformat() if effective_date else None,
        'note': None,
    }


def _build_index(db: Session, code: str) -> Optional[Dict[str, Any]]:
    """指数：成分股 → 申万一级归属 → 按只数聚合并取前 ``MAX_INDUSTRIES`` 项。"""
    rows = db.query(IndexConstituent.symbol).filter(IndexConstituent.index_code == code).all()
    symbols = sorted({row.symbol for row in rows if row.symbol})
    if not symbols:
        return None

    maps = _load_sw1(db, symbols)
    if not maps:
        return None

    counter: Counter = Counter()
    name_by_code: Dict[str, str] = {}
    dates: List[date] = []
    for sym in symbols:
        mapped = maps.get(sym)
        if mapped is None:
            continue
        industry_code, industry_name, effective_date = mapped
        counter[industry_code] += 1
        name_by_code.setdefault(industry_code, industry_name)
        if effective_date is not None:
            dates.append(effective_date)
    if not counter:
        return None

    mapped_total = sum(counter.values())
    ordered = sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))[:MAX_INDUSTRIES]
    industries = [
        _item(industry_code, name_by_code[industry_code], count, mapped_total) for industry_code, count in ordered
    ]
    return {
        'symbol': code,
        'asset_type': 'index',
        'scheme': SW1_SCHEME,
        'basis': BASIS_INDEX,
        'industries': industries,
        'primary': industries[0],
        'coverage': {'mapped': mapped_total, 'total': len(symbols)},
        'effective_date': max(dates).isoformat() if dates else None,
        'note': INDEX_NOTE,
    }


def build_industry_profile(db: Session, symbol: str, asset_type: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """查标的的申万一级行业背景；无映射 / 无成分数据返回 ``None``。

    ``asset_type='index'`` 走成分聚合，其余（stock / etf / 场外基金等）走证券直查。
    品类由详情页 resolver 判定后回传，本服务不重复推断身份——与同族 profile
    端点（``IndexProfileRequest`` / ``StockProfileRequest``）的分工一致。
    """
    code = bare_code(symbol)
    if not code:
        return None
    if asset_type == 'index':
        return _build_index(db, code)
    return _build_direct(db, code, asset_type)
