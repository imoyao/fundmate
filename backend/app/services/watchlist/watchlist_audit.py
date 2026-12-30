# -*- coding: utf-8 -*-
"""自选存量的**只读盘点**（#3855）：找出「疑似由持仓自动入自选产生」的行。

## 为什么是「疑似」，为什么只读

`watchlist` 没有 `source` 字段，**无法机械区分**「买入自动建」与「用户手工加」——
两者在库里长得一模一样。所以本模块只做三件事：

1. 按可解释的判据列出**候选**（给 owner 定清理范围，不替他决定）；
2. 报告**只读**：不删行、不改字段、不写库（清理是人的动作，且清理前要自己导出备份）；
3. 把判据与边界写在返回值里，避免下一个人看到「候选」就当成「该删」。

## 候选判据（四条全中才算）

- `status == 'HOLDING'`：由持仓写路径维护出来的状态；
- 该 symbol **当前有活跃持仓**（否则是用户自己留着的观察记录）；
- **四个元数据字段全空**：`favorite` / `notes` / `add_reason` / `next_review_date`
  ——用户动过任何一个，就说明他认领过这行；
- **没有任何自定义分组 / 标签**：同上，用户的手工痕迹。
"""

from __future__ import annotations

from typing import Any, Dict, List

from sqlalchemy.orm import Session

from app.domains.positions.models import Position
from app.domains.watchlist.models import WatchlistItem, WatchlistItemGroup, WatchlistItemTag
from app.services.common.position_scope import active_holdings


def audit_auto_join_candidates(db: Session, family_id: int, *, sample_limit: int = 20) -> Dict[str, Any]:
    """返回 `{total_holdings, candidates, sample, criteria, mutated}`（只读，`mutated` 恒为 False）。"""
    rows: List[WatchlistItem] = (
        db.query(WatchlistItem)
        .filter(WatchlistItem.family_id == family_id, WatchlistItem.status == 'HOLDING')
        .order_by(WatchlistItem.id.asc())
        .all()
    )
    held_symbols = {
        symbol
        for (symbol,) in active_holdings(db.query(Position.symbol))
        .filter(Position.family_id == family_id)
        .distinct()
        .all()
    }
    item_ids = [row.id for row in rows]
    grouped = set()
    tagged = set()
    if item_ids:
        grouped = {
            item_id
            for (item_id,) in db.query(WatchlistItemGroup.item_id)
            .filter(WatchlistItemGroup.item_id.in_(item_ids))
            .all()
        }
        tagged = {
            item_id
            for (item_id,) in db.query(WatchlistItemTag.item_id).filter(WatchlistItemTag.item_id.in_(item_ids)).all()
        }

    candidates = [
        row
        for row in rows
        if row.symbol in held_symbols
        and not row.favorite
        and not (row.notes or '').strip()
        and not (row.add_reason or '').strip()
        and row.next_review_date is None
        and row.id not in grouped
        and row.id not in tagged
    ]
    return {
        'family_id': family_id,
        'total_holdings_rows': len(rows),
        'candidate_count': len(candidates),
        'candidates': [
            {
                'id': row.id,
                'symbol': row.symbol,
                'market': row.market,
                'venue': row.venue,
                'asset_type': row.asset_type,
                'name': row.name,
            }
            for row in candidates[:sample_limit]
        ],
        'criteria': (
            'status=HOLDING 且当前有活跃持仓，且 favorite/notes/add_reason/next_review_date 全空，且无自定义分组与标签'
        ),
        'mutated': False,
    }
