# -*- coding: utf-8 -*-
"""指数日线的**按需回填**（#3875 P1）：让指数条/自选里的任意指数都有日频价。

## 解决什么

`index_daily` 的落库清单是**固定**的（万得 18 + 交易所 12 + 中证 2 + 境外 7，见
`sync/jobs/index_daily_job`）。用户从名录里加了「中证红利」「科创50」「国证2000」之后，
指数条只能显示 `—`：不是没有数据源，而是**没人为它拉过**。

本模块补的就是这一格：按 symbol 现拉一次、落库、之后正常读。

## 为什么按需而不是扩全量清单

名录 4.2k 条，全量每天跑 = 4.2k 次外部请求/天，且 99% 用户看不到（数据策略 #D21
「按需存」）。这里的触发点只有**用户真的选中了它**（指数条选中集 / 自选行），
天然是「用户触达范围」。

## 通道（与 `index_quote.index_daily_candidates` 的命名空间一一对应）

| 名录 exchange | symbol | 取数 | 落库码 |
|---|---|---|---|
| SH / SZ | `SH000300` / `SZ399006` | 腾讯 `sh000300` / `sz399006` | `000300.SH` / `399006.SZ` |
| CNI 且 399 段 | `CNI399303` | 腾讯 `sz399303`（实测可取） | `399303.CNI` |
| CSI | `CSI930950` | 中证官网 | `930950.CSI` |
| HK/US/JP/UK/DE/FR | `HKHSI` | 东财 `100.HSI` | `HSI.HK` |
| 万得裸码 / CNI 98x 段 | `881001` / `CNI980031` | **无公开通道**，跳过 | — |

给不出通道就**跳过并如实返回**（调用方保持 `—`），不猜代码、不编数。

## 成本闸门

- `MAX_SYMBOLS_PER_CALL`：单次请求最多回填 6 个（10 个指数条上限也够用，且不会把
  一次页面请求拖成批量抓取）；
- `FRESH_DAYS`：库内已有近 3 天数据就不再拉（30 秒轮询不会反复打源）；
- 单symbol 失败只记日志，不抛给调用方（指数条是展示层，不能因补数失败而整块报错）。
"""

from datetime import date, timedelta
from typing import List, Optional, Tuple

from loguru import logger
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.time_utils import now_shanghai
from app.domains.indices.models import IndexDaily as IndexDailyModel

#: 单次请求最多回填几个指数（与指数条 MAX_INDEX_COUNT=10 同量级，留一点余量）
MAX_SYMBOLS_PER_CALL = 6

#: 库内已有这么近的数据就不再回填（30 秒轮询不会反复打源）
FRESH_DAYS = 3

#: 首次回填窗口（自然日）：≈520 交易日，够算涨跌幅与 500 日分位
BACKFILL_DAYS = 800

#: 增量窗口：只补最近缺口，1 页即足
INCREMENTAL_DAYS = 30

_OVERSEAS_SECID = {
    'HSI.HK': '100.HSI',
    'N225.JP': '100.N225',
    'FTSE.UK': '100.FTSE',
    'GDAXI.DE': '100.GDAXI',
    'FCHI.FR': '100.FCHI',
    'SPX.US': '100.SPX',
    'NDX.US': '100.NDX',
}


def channel_for(symbol: str) -> Optional[Tuple[str, str, str]]:
    """symbol → `(source, 取数参数, index_daily 落库码)`；无通道返回 None。"""
    from app.services.index.index_quote import index_daily_candidates

    codes = index_daily_candidates(symbol)
    if not codes:
        return None
    code = codes[0]  # 当前每个 symbol 只推 1 个候选（同命名空间，不跨交易所）
    base, _, suffix = code.partition('.')

    if suffix in ('SH', 'SZ'):
        # 交易所指数字段：沪 000xxx / 深 399xxx（`index_daily_candidates` 已把个股码段滤掉）
        return 'tencent', ('sh' if suffix == 'SH' else 'sz') + base, code
    if suffix == 'CNI':
        # 国证 399xxx 段在腾讯走深市通道（实测 sz399303 可取）；98x 段腾讯没有，跳过
        return ('tencent', f'sz{base}', code) if base.startswith('399') else None
    if suffix == 'CSI':
        return 'csindex', base, code
    secid = _OVERSEAS_SECID.get(code)
    return ('eastmoney', secid, code) if secid else None


def _latest_trade_date(db: Session, code: str) -> Optional[date]:
    return db.query(func.max(IndexDailyModel.trade_date)).filter(IndexDailyModel.index_code == code).scalar()


def _fetch(source: str, arg: str, start: date) -> List[Tuple[str, float]]:
    """按通道取日线；异常一律吞掉（返回空），由调用方决定是否留 `—`。"""
    from app.services.adapters.direct_feeds import fetch_daily_csindex, fetch_daily_tencent
    from app.services.adapters.eastmoney_series import fetch_series_eastmoney

    try:
        if source == 'tencent':
            return fetch_daily_tencent(arg, start_date=start)
        if source == 'csindex':
            # 中证官网一次给全序列，没有增量概念；按 start 过滤不打折（1 个请求）
            rows = fetch_daily_csindex(arg)
            return [(d, c) for d, c in rows if d >= start.isoformat()]
        if source == 'eastmoney':
            dates, closes = fetch_series_eastmoney(arg)
            return [(d, c) for d, c in zip(dates, closes) if d >= start.isoformat()]
    except Exception as e:  # noqa: BLE001 - 单源失败降级为「这次没补上」
        logger.warning(f'指数日线按需回填失败 {source}:{arg}: {e}')
    return []


def _upsert(db: Session, code: str, rows: List[Tuple[str, float]], source: str) -> int:
    """幂等写入（按 (index_code, trade_date) 覆盖），返回新增行数。"""
    if not rows:
        return 0
    existing = {
        r.trade_date
        for r in db.query(IndexDailyModel.trade_date).filter(
            IndexDailyModel.index_code == code,
            IndexDailyModel.trade_date.in_([date.fromisoformat(d) for d, _ in rows]),
        )
    }
    added = 0
    for d, close in rows:
        trade_date = date.fromisoformat(d)
        if trade_date in existing:
            continue
        db.add(
            IndexDailyModel(
                index_code=code,
                trade_date=trade_date,
                close=close,
                source=f'on_demand_{source}',
                price_mode='raw',
            )
        )
        added += 1
    return added


def ensure_index_daily(db: Session, symbols: List[str], max_symbols: int = MAX_SYMBOLS_PER_CALL) -> int:
    """为给定 symbol 补齐最近的 `index_daily`，返回本次新增行数。

    只写不 commit（与项目事务纪律一致：请求上下文由 teardown 提交）；
    已新鲜的、无通道的、取数失败的一律跳过 —— 幂等、可重复调用。
    """
    today = now_shanghai().date()
    fresh_after = today - timedelta(days=FRESH_DAYS)
    added = 0
    touched = 0

    for symbol in symbols:
        if touched >= max_symbols:
            break
        channel = channel_for(symbol)
        if not channel:
            continue
        source, arg, code = channel
        latest = _latest_trade_date(db, code)
        if latest and latest >= fresh_after:
            continue
        touched += 1
        start = today - timedelta(days=INCREMENTAL_DAYS if latest else BACKFILL_DAYS)
        rows = _fetch(source, arg, start)
        if not rows:
            continue
        added += _upsert(db, code, rows, source)
        logger.info(f'指数日线按需回填 {code}({source}): +{len(rows)} 行')
    if added:
        db.flush()
    return added
