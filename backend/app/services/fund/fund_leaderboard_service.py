# -*- coding: utf-8 -*-
"""基金池优选：读最新榜单快照（探市页 API 的数据出口）。

契约（与前端约定，勿私改）
--------------------------
``resolve_fund_pool(db)`` 返回
``{"as_of": str|None, "stale": bool, "boards": [{key, title, description, funds: [payload...]}]}``。

- 只读 ``MAX(as_of)`` 那一批快照：不是「每张榜各自最新」，避免把不同日期的榜单拼成一张
  看起来同一天的榜单（跨日混拼正是这个页面最该避免的形态）；
- ``stale`` = 最新快照日期距今超过 ``STALE_DAYS`` 天；**没有任何快照时 as_of=None、
  stale=True、boards=[]**，前端走空态。绝不为了「有东西可显示」造数或改旧日期；
- ``funds`` 是快照里 ``payload`` 的**原样透出**：``yield_value`` 各榜口径不同，
  本服务不计算、不归一、不染色，只按榜内 rank 给出稳定顺序；
- ``title`` / ``description`` 来自 provider 的 13 策略榜 + 琅琊榜元数据（源端文案镜像）。快照表刻意
  只存行数据，不把榜单标题重复写进每行；源端某榜新增/改名时同步更新 BOARD_CATALOG。
"""

import re
from collections import defaultdict
from datetime import date
from typing import Any, Dict, List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.time_utils import today_shanghai
from app.domains.funds.models import FundLeaderboardSnapshot
from app.services.fund.fund_leaderboard_provider import BOARD_CATALOG, BOARD_KEYS
from app.services.product.product_evidence import build_fund_evidence_summaries

# 超过 N 个自然日视为陈旧（周末/节假日榜单不更新，3 天可覆盖一个周末）
STALE_DAYS = 3


def _code6(value: str) -> Optional[str]:
    """榜单 fund_code 可能带 `.OF` / `.SH` 后缀，证据表统一存 6 位裸码。"""
    match = re.match(r'^(\d{6})', str(value or ''))
    return match.group(1) if match else None


def _board_sort_key(key: str) -> tuple:
    """已知榜按源端顺序，未知榜（上游以后新增）按 key 追加在后，不丢数据。"""
    try:
        return (0, BOARD_KEYS.index(key))
    except ValueError:
        return (1, key)


def resolve_fund_pool(db: Session) -> Dict[str, Any]:
    """取最新 as_of 的整批榜单快照；无快照返回空列表，由前端显示空态。"""
    latest = db.query(func.max(FundLeaderboardSnapshot.as_of)).scalar()
    if latest is None:
        return {'as_of': None, 'stale': True, 'boards': []}

    rows = db.query(FundLeaderboardSnapshot).filter(FundLeaderboardSnapshot.as_of == latest).all()
    grouped: Dict[str, List] = defaultdict(list)
    for row in rows:
        grouped[row.board_key].append(row)

    # P6-3 #4196：一次批量给全部入榜基金补「证据完备度」（数据覆盖元数据，非投资评分）
    summaries = build_fund_evidence_summaries(db, [_code6(row.fund_code) for row in rows])
    boards: List[Dict[str, Any]] = []
    for key in sorted(grouped, key=_board_sort_key):
        meta = BOARD_CATALOG.get(key, {})
        ordered = sorted(
            grouped[key],
            key=lambda r: (r.rank is None, r.rank if r.rank is not None else 0, r.fund_code),
        )
        boards.append(
            {
                'key': key,
                'title': meta.get('title', ''),
                'description': meta.get('description', ''),
                'funds': [
                    {
                        **(row.payload or {}),
                        'evidence_completeness': (summaries.get(_code6(row.fund_code)) or {}).get(
                            'evidence_completeness'
                        ),
                    }
                    for row in ordered
                ],
            }
        )

    stale_days = (today_shanghai() - latest).days if isinstance(latest, date) else 0
    return {'as_of': str(latest), 'stale': stale_days > STALE_DAYS, 'boards': boards}


__all__ = ['STALE_DAYS', 'resolve_fund_pool']
