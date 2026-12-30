# -*- coding: utf-8 -*-
# File : product_industry_profile.py
# app/services/product/product_industry_profile.py
"""产品行业背景（详情页「市场背景」卡 · 形态二）。

## 回答的问题

「这只标的处在哪一申万一级行业、这个行业现在热不热」——本服务只回答前半句：
给出可与行业拥挤度**按代码精确对齐**的申万一级归属；后半句由前端拿
``industries[].industry_code`` 去 ``/api/temperature/multi?source=industry_crowding`` 取。

## 为什么用 security_industry_maps(sw1) 而不是别的来源

- ``resolve`` 不返回行业字段；``stock-profile.sector`` 是东财口径、填充率有限，
  既对不齐申万代码也覆盖不了全行业；
- 基金行业配置表（``fund_industry_allocs``）是**证监会 / GICS** 口径，与申万
  ``801xxx`` 语义不同，跨体系对齐是错的，故本服务**不读那张表**。基金的申万一级
  另走持仓穿透（见下），两者口径不同、互不混用；
- ``sw1`` 覆盖直持证券（股票 / ETF / 可转债），且 ``industry_code`` 是裸六位码
  （如 ``801010``），与拥挤度 ``item_code``（``list_sw_industries()`` 去后缀后
  的裸码）**同构**，不需要中文模糊匹配。

## 指数 / 基金为什么走穿透聚合

指数本身没有行业归属字段：经 ``index_constituents`` 取成分股，逐只查 ``sw1``，
按**成分股只数**聚合。基金同理但数据源不同：经 ``fund_holdings`` 取最新报告期
持仓（full 优先、无 full 用 top10），逐只查 ``sw1``，按**持仓占净值比**聚合。
两者都是「底层证券的申万归属分布」，**不是官方行业权重**——响应 ``note`` 明写
口径，``coverage`` 披露命中数 / 总数，绝不把未命中的当成「没有行业」。

## 降级的诚实语义

无 sw1 映射 / 指数无成分数据 → 返回 ``None``，视图回 ``data: null``（而非 404）：
「这只标的没有申万行业背景」与「标的不存在」是两件事，前端据此渲染空态，
不把「没数」显示成 0。
"""

from __future__ import annotations

from collections import Counter
from datetime import date
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import and_, func
from sqlalchemy.orm import Session

from app.core.symbol_utils import bare_code
from app.domains.funds.models import FundHolding
from app.domains.indices.models import IndexConstituent
from app.domains.securities.models import SecurityIndustryMap

SW1_SCHEME = 'sw1'
MAX_INDUSTRIES = 5
BASIS_DIRECT = 'direct'
BASIS_INDEX = 'index_constituents'
BASIS_FUND = 'fund_holdings'
INDEX_NOTE = '按指数成分股的申万一级归属统计（按成分股只数），非指数官方行业权重'
FUND_NOTE = '按基金披露持仓的申万一级归属统计（按占净值比例），非基金官方申万行业配置'
BASIS_FULL = 'full'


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


def _load_fund_holdings(db: Session, code: str) -> Optional[Tuple[List[FundHolding], str, str]]:
    """取基金最新报告期持仓，同期 full（全量）优先于 top10（前十大）。

    返回 ``(chosen, holding_basis, report_period)``；无持仓返回 ``None``。
    报告期口径与 ``penetration._load_holding_map`` 一致，取该基金最大报告期。
    """
    latest = (
        db.query(
            FundHolding.fund_code.label('fund_code'),
            func.max(FundHolding.report_period).label('rp'),
        )
        .filter(FundHolding.fund_code == code)
        .group_by(FundHolding.fund_code)
        .subquery()
    )
    rows = (
        db.query(FundHolding)
        .join(
            latest,
            and_(
                FundHolding.fund_code == latest.c.fund_code,
                FundHolding.report_period == latest.c.rp,
            ),
        )
        .all()
    )
    if not rows:
        return None
    full = [row for row in rows if row.holding_basis == BASIS_FULL]
    if full:
        return full, BASIS_FULL, full[0].report_period
    return rows, (rows[0].holding_basis or 'unknown'), rows[0].report_period


def _aggregate_fund_holdings(
    chosen: List[FundHolding], maps: Dict[str, Tuple[str, str, Optional[date]]]
) -> Optional[Tuple[Dict[str, float], Dict[str, int], Dict[str, str], List[date], bool, int]]:
    """持仓逐只查 sw1 归属并按行业聚合；无命中返回 ``None``。

    返回 ``(weight, count, name_by_code, dates, all_have_ratio, mapped_total)``。
    未命中（港股 / 无映射）不硬凑进分子分母；ratio 缺失只记标志，口径由上层改述。
    """
    weight: Dict[str, float] = {}
    count: Dict[str, int] = {}
    name_by_code: Dict[str, str] = {}
    dates: List[date] = []
    all_have_ratio = True
    mapped_total = 0
    for row in chosen:
        mapped = maps.get(bare_code(row.stock_code))
        if mapped is None:
            continue
        industry_code, industry_name, effective_date = mapped
        ratio = row.ratio
        if ratio is None:
            all_have_ratio = False
        w = float(ratio) if ratio is not None else 0.0
        weight[industry_code] = weight.get(industry_code, 0.0) + w
        count[industry_code] = count.get(industry_code, 0) + 1
        name_by_code.setdefault(industry_code, industry_name)
        mapped_total += 1
        if effective_date is not None:
            dates.append(effective_date)
    if not weight:
        return None
    return weight, count, name_by_code, dates, all_have_ratio, mapped_total


def _build_fund(db: Session, code: str) -> Optional[Dict[str, Any]]:
    """基金：最新报告期持仓 → 申万一级归属 → 按占净值比聚合并取前 ``MAX_INDUSTRIES`` 项。

    与指数聚合同源（逐只查 ``sw1``），但权重口径不同：指数按成分股只数，基金按
    ``fund_holdings.ratio``（占净值比例）。数据源也不是 ``fund_industry_allocs``
    （那是证监会 / GICS 口径，不能与申万混），而是持仓明细表本身。

    命中的持仓按裸码聚合，覆盖率披露「命中只数 / 持仓只数」，未命中的（港股 /
    未映射标的）不硬凑进分子分母。持仓明细缺 ratio 时退化为等权计数、note 改述，
    不把「按只数」冒充「按占净值比」。取持仓与聚合分别下沉到两个子函数。
    """
    loaded = _load_fund_holdings(db, code)
    if loaded is None:
        return None
    chosen, holding_basis, report_period = loaded

    maps = _load_sw1(db, [bare_code(row.stock_code) for row in chosen])
    if not maps:
        return None
    aggregated = _aggregate_fund_holdings(chosen, maps)
    if aggregated is None:
        return None
    weight, count, name_by_code, dates, all_have_ratio, mapped_total = aggregated

    # 全有 ratio 且合计为正 → 用占净值比归一化；否则退化为按持仓只数（诚实改述口径）
    use_ratio = all_have_ratio and sum(weight.values()) > 0
    denominator = sum(weight.values()) if use_ratio else mapped_total
    ordered = sorted(count, key=lambda ic: (-weight.get(ic, 0.0), -count[ic], ic))[:MAX_INDUSTRIES]
    industries = []
    for industry_code in ordered:
        numerator = weight[industry_code] if use_ratio else count[industry_code]
        industries.append(
            {
                'industry_code': industry_code,
                'industry_name': name_by_code[industry_code],
                'constituent_count': count[industry_code],
                'share_pct': round(numerator * 100.0 / denominator, 2) if denominator else None,
            }
        )
    note = (
        FUND_NOTE
        if use_ratio
        else (
            f'按基金披露持仓的申万一级归属统计（按持仓只数，占净值比例缺失），报告期 {report_period}；'
            f'披露口径 {holding_basis}，非基金官方申万行业配置'
        )
    )
    return {
        'symbol': code,
        'asset_type': 'fund',
        'scheme': SW1_SCHEME,
        'basis': BASIS_FUND,
        'industries': industries,
        'primary': industries[0],
        'coverage': {'mapped': mapped_total, 'total': len(chosen)},
        'effective_date': max(dates).isoformat() if dates else None,
        'note': note,
        'report_period': report_period,
        'holding_basis': holding_basis,
    }


def build_industry_profile(db: Session, symbol: str, asset_type: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """查标的的申万一级行业背景；无映射 / 无数据返回 ``None``。

    ``asset_type='index'`` 走成分聚合，``'fund'`` 走持仓穿透，其余
    （stock / etf）走证券直查。品类由详情页 resolver 判定后回传，本服务不重复
    推断身份——与同族 profile 端点（``IndexProfileRequest`` / ``StockProfileRequest``）
    的分工一致。
    """
    code = bare_code(symbol)
    if not code:
        return None
    if asset_type == 'index':
        return _build_index(db, code)
    if asset_type == 'fund':
        return _build_fund(db, code)
    return _build_direct(db, code, asset_type)
