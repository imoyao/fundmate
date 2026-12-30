# -*- coding: utf-8 -*-
"""天天基金自选「投顾码 → 名称」补齐（导入预览 / 应用共用）。

上游 ``TTFUND_FAVOR_ZX`` 的 ``tg_query`` 只给 ``fcode``（如 ``FP14LGN``）**不给名称**，
直接落库会让用户在导入预览与自选列表里只看到一串编码。天天基金公开接口
``FundIATGInfoAggr``（与 ``adapters/tiantian_advisor_adapter.py`` 同源、零鉴权）
可按 ``TGCODE`` 取 ``TGNAME``。

策略（成本与健壮性）：
1. 一次 ``IN`` 先查本地 ``advisor_portfolios`` 已有名称；
2. 仅对缺失的码请求公开接口，取到即**按需回填** ``advisor_portfolios``
   （``platform='TIANTIAN'``）——展示名反查链（``display_names``）与后续导入都受益，
   不重复打外网，符合「按需存、禁止全量堆砌」；
3. 网络 / 解析失败只记日志、名称留空（前端回退显示编码），**绝不阻断导入**。
"""

from __future__ import annotations

from typing import Dict, Iterable, List, Optional

import requests
from loguru import logger
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.domains.funds.models import AdvisorPortfolio

API_AGGR = 'https://dataapi.1234567.com.cn/dataapi/IAAGGR/FundIATGInfoAggr'
TIMEOUT = 6


def fetch_ttfund_advisor_name(code: str) -> Optional[str]:
    """按 ``TGCODE`` 调公开概览接口取 ``TGNAME``；任何失败返回 None。"""
    try:
        resp = requests.get(API_AGGR, params={'FIELDS': 'TGNAME', 'TGCODE': code}, timeout=TIMEOUT)
        if resp.status_code != 200:
            logger.warning('[watchlist.sync] 天天基金投顾名称查询 HTTP {} code={}', resp.status_code, code)
            return None
        body = resp.json()
        rows = body.get('data') if isinstance(body, dict) else None
        if not (isinstance(rows, list) and rows and isinstance(rows[0], dict)):
            return None
        name = rows[0].get('TGNAME')
        return name.strip() if isinstance(name, str) and name.strip() else None
    except (requests.RequestException, ValueError, TypeError, AttributeError) as exc:
        logger.warning('[watchlist.sync] 天天基金投顾名称查询失败 code={}: {}', code, exc)
        return None


def _cache_advisor_name(db: Session, code: str, name: str) -> None:
    """按需把「码 → 名」写进公开参照目录（并发撞唯一键时以库内为准）。"""
    try:
        if db.query(AdvisorPortfolio).filter_by(code=code).first() is not None:
            return
        db.add(AdvisorPortfolio(code=code, platform='TIANTIAN', name=name))
        db.flush()
    except IntegrityError:
        db.rollback()
        logger.debug('[watchlist.sync] 投顾目录已存在 code={}，跳过回填', code)


def resolve_ttfund_advisor_names(db: Session, codes: Iterable[str]) -> Dict[str, str]:
    """返回 ``code → name``：本地目录优先，缺失的按需查公开接口并回填。

    调用点（``fetch_ttfund_follows``）在写入自选**之前**执行，故回填失败时的
    ``rollback`` 不会冲掉任何自选数据。
    """
    wanted: List[str] = list(dict.fromkeys(c.strip() for c in codes if c and c.strip()))
    if not wanted:
        return {}
    names: Dict[str, str] = {
        code: name
        for code, name in db.query(AdvisorPortfolio.code, AdvisorPortfolio.name)
        .filter(AdvisorPortfolio.code.in_(wanted))
        .all()
        if name
    }
    for code in wanted:
        if code in names:
            continue
        name = fetch_ttfund_advisor_name(code)
        if not name:
            continue
        names[code] = name
        _cache_advisor_name(db, code, name)
    return names


def backfill_empty_advisor_names(
    db: Session,
    *,
    family_id: Optional[int] = None,
    source: str = 'connector:ttfund',
    commit: bool = False,
) -> Dict[str, int]:
    """回填自选里「天天投顾、名称空」的存量行（快照 + 目录），让展示链恢复正常。

    背景（2026-12-23）：``tg_query`` 只给投顾码不给名称。补名模块上线前同步的
    ``connector:ttfund`` 组合行 ``name`` 落成空串，且 ``advisor_portfolios`` 目录
    里也没有这些码 → 展示链「快照 → 反查链 → symbol」两级落空，退化成编码。

    复用 :func:`resolve_ttfund_advisor_names`（本地目录优先、缺失才查公开接口并回填
    目录），同时补上 ``watchlist.name`` 快照与 ``advisor_portfolios`` 目录行；查不到
    名称的保持空串，绝不编造。幂等、不重复打外网。
    """
    from app.domains.watchlist.models import WatchlistItem

    query = db.query(WatchlistItem).filter(
        WatchlistItem.asset_type == 'portfolio',
        WatchlistItem.source == source,
    )
    if family_id is not None:
        query = query.filter(WatchlistItem.family_id == family_id)
    rows = [r for r in query.all() if not (r.name or '').strip()]
    if not rows:
        return {'scanned': 0, 'filled': 0}

    names = resolve_ttfund_advisor_names(db, [r.symbol for r in rows])
    filled = 0
    for row in rows:
        name = names.get(row.symbol)
        if name:
            row.name = name
            filled += 1
    if commit:
        db.commit()
    return {'scanned': len(rows), 'filled': filled}


def heal_empty_advisor_names_on_apply(db: Session, family_id: int, source: str) -> Dict[str, int]:
    """同步落库后的存量自愈接线：仅天天自选投顾来源回填空名称（非该来源直接跳过）。"""
    if source != 'connector:ttfund':
        return {'scanned': 0, 'filled': 0}
    return backfill_empty_advisor_names(db, family_id=family_id, source=source, commit=True)
