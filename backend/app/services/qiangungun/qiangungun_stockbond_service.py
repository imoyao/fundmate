# -*- coding: utf-8 -*-
"""中欧财富（qiangungun）股债性价比打分读取服务（纯只读，不含抓取/写库）。

数据源仅两处：
- ``market_single_values``（source=``qiangungun_stockbond``）：周度打分历史，
  ``collected_at`` 是上游业务日期；
- ``market_composites``（source=``qiangungun_stockbond_detail``）：当前档位详情。

**语义纪律**：``score`` 是「股债性价比投资分」（高=相对更值得配股票），
不是估值温度，不做反转、不贴温度档色标。

新鲜度：``updated_at`` 取 single 的最新业务日期（数据真实日期），前端据此显示
「更新时间」；上游停更时它会停住，不会随采集时刻前移——这正是数据陈旧的可见信号。
"""

from datetime import date
from typing import Any, Dict, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.domains.temperature.models import MarketComposite, MarketSingleValue
from app.services.thermometer.constants import FRESHNESS_THRESHOLD_DAYS

SCORE_SOURCE = 'qiangungun_stockbond'
DETAIL_SOURCE = 'qiangungun_stockbond_detail'
SCORE_NAME = '股债性价比分'


def get_latest_stockbond(db: Session, history_days: int = 26) -> Optional[Dict[str, Any]]:
    """当前打分 + 档位详情 + 历史序列；无数据返回 None（前端走空态）。

    ``history_days`` 是历史点数上限（周度数据，26 ≈ 半年），不是自然日窗口——
    周度打分按数据点取最近 N 个，避免自然日窗口在停更时把曲线截空。
    """
    latest_date = (
        db.query(func.max(MarketSingleValue.collected_at))
        .filter(MarketSingleValue.source == SCORE_SOURCE, MarketSingleValue.stale.is_(False))
        .scalar()
    )
    if latest_date is None:
        return None

    # 历史序列（按业务日期升序，取最近 N 点）
    rows = (
        db.query(MarketSingleValue.collected_at, MarketSingleValue.value)
        .filter(MarketSingleValue.source == SCORE_SOURCE, MarketSingleValue.stale.is_(False))
        .order_by(MarketSingleValue.collected_at.desc())
        .limit(history_days)
        .all()
    )
    series = [{'date': str(d), 'score': float(v)} for d, v in reversed(rows) if v is not None]
    current_score = float(rows[0].value) if rows and rows[0].value is not None else None

    # 当前档位详情（composite 最新一条）
    detail_row = (
        db.query(MarketComposite)
        .filter(MarketComposite.source == DETAIL_SOURCE, MarketComposite.stale.is_(False))
        .order_by(MarketComposite.collected_at.desc())
        .first()
    )
    detail: Dict[str, Any] = (detail_row.data or {}) if detail_row else {}
    # composite 的分数以 single 为准（单一真相源），detail 里的 score 仅作留档
    if current_score is not None:
        detail['score'] = current_score

    # 新鲜度：最新业务日期距今的自然日数（周度数据，阈值另判，见下）
    age_days = (date.today() - latest_date).days if isinstance(latest_date, date) else None
    # 周度数据正常间隔 7 天，给 14 天容差（容纳发布延迟 + 一个周更周期）
    stale = age_days is not None and age_days > max(FRESHNESS_THRESHOLD_DAYS, 14)

    return {
        'updated_at': str(latest_date),
        'age_days': age_days,
        'stale': stale,
        'score': current_score,
        'series': series,
        'source': SCORE_SOURCE,
        **detail,
    }
