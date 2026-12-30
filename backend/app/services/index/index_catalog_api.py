# -*- coding: utf-8 -*-
"""指数名录浏览接口（#3854）：给自选页「指数条个性化设置」提供**可搜索的候选池**。

## 为什么需要它

指数条的候选池此前是前端硬编码的 26 条（`frontend/.../composables/indexCatalog.ts`）：
用户想加「中证红利」「科创50」「万得全A」「恒生指数」都加不了，而 `index_catalog`
里其实有 4.2k 条。本模块把名录变成接口，前端只负责渲染与保存选择。

## 与聚合搜索（`/api/search/assets/`）的分工

- 聚合搜索：一次搜全品种（股票/基金/指数/经理…），每条带展示用字段，用于「录入」；
- 本接口：只搜指数、只要指数条需要的字段（含**行情码**），用于「配置可选池」。
两者的排序/筛选诉求不同（这里默认把核心指数排前面），硬合并会让两边都别扭。

## 行情码（`quote`）怎么给

指数条要显示实时点位，前端历史上用两种码：腾讯 `qt.gtimg.cn`（`sh000300`）与东财
分时 secid（`1.000300`）。这里按**命名空间**给码，不做跨市场猜测：

| 名录 exchange | symbol | 腾讯码 | 东财 secid |
|---|---|---|---|
| SH / SZ | `SH000300` / `SZ399001` | `sh000300` / `sz399001` | `1.…` / `0.…` |
| CSI | `CSI930950` | 空（腾讯无中证专属码） | `2.…` |
| CNI | `CNI399303` | 空 | `0.…` |
| HK / US / JP / UK / DE / FR | `HKHSI` … | 空（境外码未逐个实测） | 显式表 `100.HSI` … |

给不出码就**留空**，前端据此把该条降级为「只有名字、无行情」（`—`），而不是错码乱查。
万得系（无 exchange，裸 `88xxxx`）没有公开行情码，只能靠库内 `index_daily`。
"""

import re
from typing import Any, Dict, List, Optional

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

# 指数条上限（与前端 MAX_INDEX_COUNT 解耦：这里只是单页条数上限）
_MAX_PAGE_SIZE = 200
_DEFAULT_PAGE_SIZE = 50

# 境外市场 → 东财 secid 前缀（`100.` 是东财的国际指数通道）。与
# `sync/jobs/index_daily_job.OVERSEAS_EM_SECID` 同源口径，但**这里只给前缀**：
# 前端要的是「分时 secid」，指数同步要的是「日线 secid」，两者字符串形态一致，
# 但拆成两张表会让「改了其中一个忘了另一个」变成静默故障——故共用一张显式表。
_OVERSEAS_EM_SECID = {
    'HSI.HK': '100.HSI',
    'N225.JP': '100.N225',
    'FTSE.UK': '100.FTSE',
    'GDAXI.DE': '100.GDAXI',
    'FCHI.FR': '100.FCHI',
    'SPX.US': '100.SPX',
    'NDX.US': '100.NDX',
}


def symbol_of(row) -> str:
    """名录行 → 自选/指数条使用的 symbol（`SH000300` / `CSI930950` / `HKHSI` / `881001`）。"""
    exchange = (row.exchange or '').strip().upper()
    return f'{exchange}{row.index_code}' if exchange else row.index_code


def quote_codes(row) -> Dict[str, str]:
    """给一条名录行推导行情码；给不出就留空（不猜）。"""
    exchange = (row.exchange or '').strip().upper()
    code = row.index_code or ''
    symbol = symbol_of(row)
    if exchange in ('SH', 'SZ'):
        prefix = 'sh' if exchange == 'SH' else 'sz'
        return {'tencent_code': f'{prefix}{code}', 'em_secid': f'{"1" if exchange == "SH" else "0"}.{code}'}
    if exchange == 'CSI':
        return {'tencent_code': '', 'em_secid': f'2.{code}'}
    if exchange == 'CNI':
        return {'tencent_code': '', 'em_secid': f'0.{code}'}
    if exchange in ('HK', 'US', 'JP', 'UK', 'DE', 'FR'):
        return {'tencent_code': '', 'em_secid': _OVERSEAS_EM_SECID.get(f'{code}.{exchange}', '')}
    # 万得系（无 exchange）：只有库内 `index_daily`（`881001.WI`），无公开实时码
    return {'tencent_code': '', 'em_secid': ''}


def _item(row) -> Dict[str, Any]:
    from app.domains.indices.models import INDEX_PUBLISHER_LABELS

    return {
        'symbol': symbol_of(row),
        'name': row.name,
        'exchange': row.exchange or '',
        'market': 'CN_A' if row.exchange in ('SH', 'SZ') else (row.exchange or 'CN_A'),
        'is_core': bool(row.is_core),
        'publisher': INDEX_PUBLISHER_LABELS.get(row.publisher),
        'quote': quote_codes(row),
    }


def list_index_quotes(db: Session, symbols: List[str]) -> Dict[str, Dict[str, Any]]:
    """批量取指数最新点位（库内 `index_daily`，零外部请求）。

    返回 `{symbol: {close, change_pct, trade_date}}`；没有该指数的行就不出现在结果里
    （前端显示 `—`，不编数）。组装也放在这里而不是视图里：视图只做 HTTP 编排
    （`scripts/check_view_thickness.py` 的判据）。
    """
    from app.services.index.index_quote import fetch_index_quotes

    quotes = fetch_index_quotes(db, symbols)
    return {
        sym: {
            'close': q['close'],
            'change_pct': q.get('change_pct'),
            'trade_date': q['trade_date'].isoformat() if q.get('trade_date') else None,
        }
        for sym, q in quotes.items()
    }


def list_index_catalog(
    db: Session,
    q: str = '',
    page: int = 1,
    page_size: int = _DEFAULT_PAGE_SIZE,
    core_only: bool = False,
) -> Dict[str, Any]:
    """分页列出名录（可按名称/代码/前缀码搜）。核心指数置顶，其余按代码稳定排序。

    与聚合搜索的关键差异：**空 q 也要出结果**（配置页需要「一进来就有可选池」），
    故 q 为空时不做过滤、直接按核心 + 代码排；`core_only` 只给「默认候选池」用
    （核心 14 只），不传则全量。
    """
    from app.domains.indices.models import IndexCatalog

    page = max(1, int(page or 1))
    page_size = max(1, min(int(page_size or _DEFAULT_PAGE_SIZE), _MAX_PAGE_SIZE))

    query = db.query(IndexCatalog)
    if core_only:
        query = query.filter(IndexCatalog.is_core.is_(True))
    q = (q or '').strip()
    if q:
        prefixed = func.coalesce(IndexCatalog.exchange, '').concat(IndexCatalog.index_code)
        compact = re.sub(r'\s+', '', q)
        conditions = [
            IndexCatalog.index_code.ilike(f'%{q}%'),
            IndexCatalog.name.ilike(f'%{q}%'),
            prefixed.ilike(f'%{q}%'),
        ]
        if compact and compact != q:
            conditions.extend(
                [
                    IndexCatalog.index_code.ilike(f'%{compact}%'),
                    IndexCatalog.name.ilike(f'%{compact}%'),
                    prefixed.ilike(f'%{compact}%'),
                ]
            )
        query = query.filter(or_(*conditions))

    total: Optional[int] = query.count()
    rows = (
        query.order_by(
            IndexCatalog.is_core.desc(),
            func.coalesce(IndexCatalog.core_rank, 999),
            IndexCatalog.index_code,
        )
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    items: List[Dict[str, Any]] = [_item(r) for r in rows]
    return {
        'items': items,
        'total': total or 0,
        'page': page,
        'page_size': page_size,
        'has_more': (page * page_size) < (total or 0),
    }
