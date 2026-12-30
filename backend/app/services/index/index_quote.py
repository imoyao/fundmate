# -*- coding: utf-8 -*-
"""指数自选行的最新点位行情（#3817 P3）。

## 解决什么

自选行的「最新价 / 涨跌幅」来自 `watchlist_service.compute_latest_quote`，两条取数
链路都按**自选 symbol 原样**查：

- 场内 → `price_history.symbol`（`SH600519` 形态，行还需 security_id 外键 → 指数行不可能存在）；
- 场外基金 → `daily_worth.fund_code`（裸 6 位码）。

而指数点位在 `index_daily`，其 `index_code` 是**数据源原生形态**（`000300.SH` /
`881001.WI` / `932000.CSI`），与自选 symbol（`SH000300` / `881001` / `CSI932000`）
不同形 ⇒ 两条链路都查不到，万得指数加进自选后「最新价 / 涨跌幅」恒显示 `—`。

本模块把两套形态对上：`index_daily_candidates()` 由自选 symbol 推出候选代码，
`fetch_index_quotes()` 一次 IN 查齐并按 symbol 回填（与 `compute_latest_quote`
返回**同形**：`{'trade_date','close','change_pct','prev_close'}`）。

## 形态映射（只做**不跨码空间**的映射，避免撞号）

| 自选 symbol | index_daily 候选 |
|---|---|
| `SH000300` / `SZ399001` | `000300.SH` / `399001.SZ`（**不**跨交易所回退） |
| `CSI930950` / `CNI399303` | `930950.CSI` / `399303.CNI` |
| `881001`（无前缀，万得系） | `881001.WI` |

为什么不跨交易所回退（`SZ000001` → 也查 `000001.SH`）：`000001.SH` 是上证指数、
`SZ000001` 是平安银行——同号不同物，回退就会把个股的价显示成指数的点位。
那正是「撞号」最贵的一种错（见 #1497 裸码撞表）。故只做**同命名空间**的推导。

## 边界

- 只读、无副作用；`index_daily` 无该指数行时返回空（调用方保持 `—`，不编数）；
- 与 `product_trend._fetch_index_series` 的候选推导**不是同一口径**（那边面向详情页
  曲线，按 `.SH/.SZ/裸码` 试；这边面向自选行 symbol，按命名空间推导）——刻意分开：
  详情页入口是裸码，自选行入口是带前缀码。
"""

import re
from typing import Dict, List, Optional

from sqlalchemy.orm import Session

_PREFIXES = ('SH', 'SZ', 'BJ', 'CSI', 'CNI')

# 境外市场命名空间（#3851）：`HKHSI` / `USSPX` / `JPN225` / `UKFTSE` / `DEGDAXI` / `FRFCHI`
# ↔ `index_daily` 的 `HSI.HK` / `SPX.US` / … 。码本身**不含数字**，故必须在
# 「裸码必须是数字」那道判断**之前**处理，否则会一律返回空。
_OVERSEAS_PREFIXES = ('HK', 'US', 'JP', 'UK', 'DE', 'FR')


def index_daily_candidates(symbol: str) -> List[str]:
    """由自选 symbol 推导 `index_daily.index_code` 候选（同命名空间，不跨交易所）。"""
    s = (symbol or '').strip().upper()
    # 境外指数：前缀 + **字母开头**的基准码（`HKHSI` / `USSPX` / `JPN225`）。
    # 字母判断是防撞号的关键：`HK00700` 是港股个股（数字开头），不能当指数去查
    # `index_daily`（同族教训见本模块 docstring「不跨码空间」）。
    for prefix in _OVERSEAS_PREFIXES:
        if s.startswith(prefix):
            rest = s[len(prefix) :]
            if rest and rest[0].isalpha():
                return [f'{rest}.{prefix}']
            break
    bare = re.sub(r'\D', '', s)
    if not bare:
        return []
    prefix = next((p for p in _PREFIXES if s.startswith(p)), '')
    if prefix in ('CSI', 'CNI'):
        return [f'{bare}.{prefix}']
    if prefix in ('SH', 'SZ'):
        # 交易所指数码段：沪市 000xxx、深市 399xxx。其它码段是个股/ETF/可转债的
        # 码空间（`SH600519` → `600519.SH` 不在指数表），推导出来只会白查一次。
        if (prefix, bare[:3]) in (('SH', '000'), ('SZ', '399')):
            return [f'{bare}.{prefix}']
        return []
    # 无前缀（万得系，如 881001 万得全A）：index_daily 存 `.WI` 原生形态。
    # 只认 88 开头的万得码：裸 6 位码在别处是场外基金码空间（000001 等），
    # 无条件映射成 `.WI` 会让基金行去指数表查一遍（撞号，见模块 docstring）。
    return [f'{bare}.WI'] if bare.startswith('88') else []


def fetch_index_quotes(db: Session, symbols: List[str]) -> Dict[str, dict]:
    """批量取指数点位行情，返回 `{自选 symbol: quote}`（取不到的不出现在结果里）。

    quote 与 `compute_latest_quote` 同形：`{'trade_date','close','change_pct','prev_close'}`，
    其中 `change_pct` / `prev_close` 来自**同一代码**的最近两根点位（样本不足则 None）。
    """
    from app.domains.indices.models import IndexDaily
    from app.services.watchlist.watchlist_service import _build_quote

    by_candidate: Dict[str, str] = {}
    for sym in symbols:
        for code in index_daily_candidates(sym):
            by_candidate[code] = sym
    if not by_candidate:
        return {}

    rows = (
        db.query(IndexDaily.index_code, IndexDaily.trade_date, IndexDaily.close)
        .filter(IndexDaily.index_code.in_(list(by_candidate)), IndexDaily.close.isnot(None))
        .order_by(IndexDaily.index_code, IndexDaily.trade_date.desc())
        .all()
    )
    grouped: Dict[str, list] = {}
    for code, trade_date, close in rows:
        grouped.setdefault(code, []).append((trade_date, close))

    out: Dict[str, dict] = {}
    for code, points in grouped.items():
        sym = by_candidate[code]
        # 同一 symbol 可能有多个候选（当前每个 symbol 只推 1 个，保留取最新一根的通用口径）
        points.sort(key=lambda p: p[0], reverse=True)
        quote: Optional[dict] = _build_quote(points[0][0], points[0][1], points[1][1] if len(points) > 1 else None)
        if not quote:
            continue
        prev = out.get(sym)
        if prev is None or quote['trade_date'] > prev['trade_date']:
            out[sym] = quote
    return out


def index_quote_for_symbol(db: Session, symbol: str) -> Optional[dict]:
    """单个自选 symbol 的指数点位行情（无候选 / 无数据返回 None，不编数）。"""
    return fetch_index_quotes(db, [symbol]).get(symbol)
