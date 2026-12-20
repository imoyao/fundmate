# -*- coding: utf-8 -*-
"""指数详情页阶段性收益的**本地点位兜底**（万得系）。

为什么单开这一模块
------------------
`index_metrics.py` 冻结在 426 行 / max_func 82 / max_cc 15，把「读本地 index_daily」
内联进 `_fetch_daily_series` 会三值齐涨撞基线。故把「中证官网 → 腾讯 → 本地库」
三段抓取整体下沉到本模块，`index_metrics` 只留一次委托调用（净减）。

为什么需要这一路
----------------
万得系（881001 等 18 只）的点位**每天 18:00 已在落库**（`index_daily_job`），
但详情页收益此前只走中证官网/腾讯直连——万得码两路都不覆盖（中证只发自己的指数，
腾讯不认 .WI），于是阶段收益全是「—」。库里有序列却读不到，是接线缺口不是数据缺失。

口径边界（勿混）
----------------
本地万得系点位有两种口径（`index_daily.price_mode`）：`anchored`（有真实收盘锚，
反推派生）与 `normalized`（起点归一化 1000）。它们与交易所指数的 `raw` 真实收盘
**不是同一尺度**，但本兜底只对万得码生效，且只在两路直连都空时触发——不存在
跨源拼接（同族教训 #2464）。收益是相对值，用派生序列算前后比价在口径内自洽；
脚注用 `source='index_daily'` 标注，与 `csindex` / `tencent` 区分。
"""

from typing import List, Optional, Tuple

from loguru import logger
from sqlalchemy.orm import Session

from app.domains.indices.models import IndexCatalog, IndexDaily
from app.services.adapters import direct_feeds

#: 万得码在本地 `index_daily` 的原生后缀（名录是裸码，点位表带 .WI）。
_WIND_SUFFIX = '.WI'


def _is_wind_catalog(db: Session, code: str) -> bool:
    """名录里该码是否 source='wind'——不用「8 开头」猜码族（与 #1419 同纪律）。"""
    row = db.query(IndexCatalog.source).filter(IndexCatalog.index_code == code).first()
    return row is not None and row.source == 'wind'


def _read_local(db: Session, code: str) -> List[Tuple[str, float]]:
    """读本地 index_daily 万得码全部历史，按交易日升序。

    代码形态兼容裸码与 `.WI`：优先精确查 `code + '.WI'`（点位表原生形态），
    空了再查裸码（历史行可能未带后缀）。0 值/空值跳过，不写假点位。
    """
    for candidate in (code if code.endswith(_WIND_SUFFIX) else code + _WIND_SUFFIX, code):
        rows = (
            db.query(IndexDaily.trade_date, IndexDaily.close)
            .filter(IndexDaily.index_code == candidate, IndexDaily.close.isnot(None))
            .order_by(IndexDaily.trade_date.asc())
            .all()
        )
        if rows:
            return [(d.isoformat(), float(close)) for d, close in rows]
    return []


def fetch_daily_series(
    db: Optional[Session], code: str, exchange: Optional[str]
) -> Tuple[List[Tuple[str, float]], Optional[str]]:
    """中证官网优先 → 腾讯兜底 → 本地 index_daily（仅万得码）。

    Args:
        db: market 域会话；`None` 时本地兜底跳过（测试 / 无会话路径）。
        code: 裸指数码。
        exchange: 名录里的交易所前缀（SH/SZ）；万得码为 None。

    Returns:
        ``([(trade_date_iso, close), ...], source)``；source ∈
        ``csindex`` / ``tencent`` / ``index_daily`` / None（全空）。
    """
    rows = direct_feeds.fetch_daily_csindex(code)
    if rows:
        return rows, 'csindex'
    symbol = f'{code}.{exchange}' if exchange in ('SH', 'SZ') else code
    rows = direct_feeds.fetch_daily_tencent(symbol)
    if rows:
        return rows, 'tencent'
    if db is not None and _is_wind_catalog(db, code):
        local = _read_local(db, code)
        if local:
            logger.debug(f'指数 {code} 阶段收益回退本地 index_daily：{len(local)} 条')
            return local, 'index_daily'
    return [], None
