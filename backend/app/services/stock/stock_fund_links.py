# -*- coding: utf-8 -*-
"""股票 → 持股基金（#2504 · 设计 §3.8 层 4）：按需取 + 缓存 + 可降级。

## 为什么是「按需取」而不是全市场预抓

层 4 的数据源是东财「基金持仓明细」（`adapters/eastmoney_fund_holders.py`）：
按股票代码查，一次返回该股全部持股基金（2026-06-30 贵州茅台 1697 只）。
全市场有几千只股票 × 上千只基金——预抓既慢（逐股一次请求）也存不下（百万级关系行），
故按 `data-strategy.md` L4 口径走 **按需取**：股票详情页要看时才取，
取回**持股市值前 20** 只基金写进缓存。

## 缓存落在哪

`channel_links`（设计 CrossVenueLink 的落点）：`link_type='stock_fund'`，
`source='ondemand'`——`channel_link` job 的覆盖式重建只删 `source='auto'`，
不会把这里按需写入的行抹掉。

## 为什么股票端存 `SH600519` 而不是裸码

股票 6 位码与场外基金裸码**大面积重叠**（实测 1147 只被基金持有的股票里 195 只
与基金代码同号，如 000001 平安银行 vs 华夏成长混合A）——`channel_links` 其余品类
统一存裸码，读侧靠 `channel_link_types.side_rules` 按品类隔离；股票端多做一层
存储隔离（完整 symbol），撞码时也不可能误命中。

## 降级

上游失败 / 超时：有旧缓存（哪怕过期）就返回旧缓存，没有就返回 `[]`（前端 `—`）。
「确实没有基金持有」的负结果在进程内短缓存，避免每次打开详情页都重复打上游。
"""

from __future__ import annotations

import threading
from datetime import datetime, timedelta
from typing import Dict, Iterable, List, Optional, Set

from loguru import logger

from app.core.symbol_utils import EXCHANGE_PREFIXES, bare_code
from app.core.time_utils import as_shanghai, now_shanghai
from app.domains.funds.models import ChannelLink
from app.domains.securities.models import Security
from app.services.adapters.eastmoney_fund_holders import fetch_stock_fund_holders

LINK_TYPE = 'stock_fund'
#: 展示/缓存上限（按持股市值降序前 N 只；上游首个报告期有数据即止）
MAX_FUNDS = 20
#: 缓存新鲜期（天）；过期后下次访问会重取（报告期按季更，7 天足够新鲜）
CACHE_TTL_DAYS = 7
#: 「确认无基金持有」的负结果在进程内缓存多久（小时）——只为省重复请求，不落库
NEGATIVE_TTL_HOURS = 6

_negative_cache: Dict[str, datetime] = {}
_negative_lock = threading.Lock()


def resolve_stock_symbol(db, symbol: str) -> Optional[str]:
    """入参（`SH600519` / `600519` / `sz000001`）→ 带前缀的 `SH600519`；认不出返回 None。"""
    s = (symbol or '').strip().upper()
    if not s:
        return None
    if len(s) > 6 and (s[:2] in EXCHANGE_PREFIXES or s.startswith('HK')):
        return s
    code = bare_code(s)
    if not code:
        return None
    candidates = [f'{p}{code}' for p in EXCHANGE_PREFIXES]
    if len(code) == 5:
        candidates.append(f'HK{code}')
    row = db.query(Security.symbol).filter(Security.symbol.in_(candidates)).first()
    return row[0] if row else None


def _is_stale(rows: Iterable[ChannelLink]) -> bool:
    latest = None
    for r in rows:
        ts = as_shanghai(r.updated_at)
        if ts is not None and (latest is None or ts > latest):
            latest = ts
    if latest is None:
        return True
    return now_shanghai() - latest > timedelta(days=CACHE_TTL_DAYS)


def _negative_hit(code: str) -> bool:
    with _negative_lock:
        ts = _negative_cache.get(code)
        if ts is None:
            return False
        if datetime.now() - ts > timedelta(hours=NEGATIVE_TTL_HOURS):
            _negative_cache.pop(code, None)
            return False
        return True


def _mark_negative(code: str) -> None:
    with _negative_lock:
        _negative_cache[code] = datetime.now()


def _cached_rows(db, stock_symbol: str) -> List[ChannelLink]:
    return (
        db.query(ChannelLink)
        .filter(ChannelLink.link_type == LINK_TYPE, ChannelLink.from_symbol == stock_symbol)
        .order_by(ChannelLink.id)
        .all()
    )


def ensure_stock_fund_links(db, symbol: str) -> List[ChannelLink]:
    """取一只股票的持股基金缓存；缺失 / 过期时按需向东财取前 `MAX_FUNDS` 只并写回。

    写库失败（并发写锁等）不阻止返回本次取到的清单——列表照常展示，下次再补缓存。
    """
    stock_symbol = resolve_stock_symbol(db, symbol)
    if not stock_symbol:
        return []
    rows = _cached_rows(db, stock_symbol)
    if rows and not _is_stale(rows):
        return rows

    code = bare_code(stock_symbol)
    if _negative_hit(code):
        return rows
    fetched = fetch_stock_fund_holders(code, limit=MAX_FUNDS)
    if fetched is None:
        # 上游失败：有旧缓存就用旧缓存（哪怕过期），没有就诚实返回空
        logger.warning(f'个股持股基金取数失败（{stock_symbol}），降级{"用旧缓存" if rows else "空关联"}')
        return rows
    holders = fetched.get('holders') or []
    if not holders:
        _mark_negative(code)
        return rows

    stock_name = fetched.get('stock_name')
    replaced = db.query(ChannelLink).filter(ChannelLink.link_type == LINK_TYPE, ChannelLink.from_symbol == stock_symbol)
    try:
        for stale_row in replaced.all():
            db.delete(stale_row)
        db.flush()
        fresh: List[ChannelLink] = []
        for item in holders:
            link = ChannelLink(
                link_type=LINK_TYPE,
                from_symbol=stock_symbol,
                from_name=stock_name,
                to_symbol=item['fund_code'],
                to_name=(item.get('fund_name') or '')[:80],
                match_type='fund_holder_top20',
                source='ondemand',
            )
            db.add(link)
            fresh.append(link)
        db.commit()
        logger.info(f'个股持股基金缓存写入 {stock_symbol} → {len(fresh)} 只（{fetched.get("report_date")}）')
        return _cached_rows(db, stock_symbol) or fresh
    except Exception as e:  # noqa: BLE001 - 写缓存失败不得拖垮详情页
        db.rollback()
        logger.warning(f'个股持股基金缓存写入失败（{stock_symbol}）: {e}')
        return rows


def etf_peer_codes(db, fund_codes: Iterable[str]) -> Set[str]:
    """这批基金代码里哪些是场内 ETF（决定对端跳 `/etf/` 还是 `/fund/`）。"""
    codes = [c for c in fund_codes if c]
    if not codes:
        return set()
    indexed = {
        r[0]
        for r in db.query(ChannelLink.to_symbol)
        .filter(ChannelLink.link_type == 'index_etf', ChannelLink.to_symbol.in_(codes))
        .all()
    }
    prefixed = [f'{p}{c}' for c in codes for p in ('SH', 'SZ')]
    secs = {
        r[0][2:]
        for r in db.query(Security.symbol)
        .filter(Security.type == 'etf', Security.symbol.in_(prefixed))
        .all()
        .__iter__()
    }
    return indexed | secs
