# -*- coding: utf-8 -*-
"""目标配比偏离的站内提醒（#2237 / #2236）：把越线的偏离转成通知候选并落库。

为什么与 `allocation.py` 分家（2026-11-30）
------------------------------------------
目标配比本体做的是「算」——占比、偏离、越线判定，纯函数式、不写任何表。
提醒做的是「说」——措辞、去重 key、通知表落库，且要按作用域逐个组合扫一遍。
两件事的失败模式完全不同：算错是数字错，说错是「同一只标的越线只提醒了一次」。
2026-11-30 给目标配比加组合作用域时，提醒侧要按组合分档去重（key 加 `p{id}:` 前缀），
主文件因此涨到 348 行、顶破 `guard_service_size` 的冻结基线（241/49/13）——
按该守卫的既定路径把「说」的那一半下沉到本文件，主文件回到只做「算」。

口径契约
--------
1. **措辞只陈述事实**：「当前 46.20%，目标 40.00%，偏离 +6.20 个百分点」。
   不出现「建议减仓 / 建议加仓」——是否行动由用户决定。
2. **去重按作用域隔离**：家庭档与组合档的同名标的越线是**两条**提醒。若共用一个
   `source_key`，后者会被静默吞掉，用户看到的提醒数会随组合数增加而**减少**。
3. **组合档的提醒带上是哪个组合**：`scope_name` 进标题。否则一条「沪深300 越线」
   无法判断是家庭那套目标还是「养老组合」那套。
"""

from __future__ import annotations

from datetime import date
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.core.notification_categories import (
    NotificationCategory,
    NotificationSourceType,
)
from app.domains.portfolios.models import Portfolio
from app.domains.strategy.models import FAMILY_DEFAULT_PORTFOLIO_ID, TargetAllocation
from app.services.notification.notification_service import build_dedup_key
from app.services.strategy_engine.allocation import (
    DEFAULT_THRESHOLD_PCT,
    compute_deviation,
)

SOURCE_TYPE = NotificationSourceType.ALLOCATION_DEVIATION.value
# 提醒级别：P1（消息盒）。再平衡不是紧急事项，占首页横栏（P0）会挤掉真正紧急的。
REMINDER_LEVEL = 'P1'


def collect_reminders(
    db: Session,
    family_id: int,
    *,
    threshold_pct: float = DEFAULT_THRESHOLD_PCT,
    today: Optional[date] = None,
    portfolio_id: Optional[int] = None,
    scope_name: Optional[str] = None,
) -> list[dict[str, Any]]:
    """把越线的偏离转成通知候选（不写库），供 `notification_service.emit_many` 消费。

    措辞只陈述事实 + 提醒「这是你定的线」，不给任何方向性建议。

    组合档的提醒必须带上是哪个组合（`scope_name`），并把它编进 `dedup_key`：
    否则「养老组合的沪深300 越线」与「家庭档的沪深300 越线」会被当成同一条，
    后者被静默吞掉——用户看到的提醒数量会随着组合数增加而**减少**。
    """
    result = compute_deviation(db, family_id, threshold_pct=threshold_pct, portfolio_id=portfolio_id)
    day = today or date.today()
    scope_prefix = f'（{scope_name}）' if scope_name else ''
    source_key_base = f'p{portfolio_id}:' if portfolio_id is not None else ''
    candidates: list[dict[str, Any]] = []
    for item in result['items']:
        if not item['breached']:
            continue
        deviation = item['deviation_pct']
        direction = '高于' if deviation > 0 else '低于'
        candidates.append(
            {
                'level': REMINDER_LEVEL,
                'category': NotificationCategory.STRATEGY.value,
                'title': (
                    f'配比偏离{scope_prefix}：{item["name"]} '
                    f'当前 {item["weight_pct"]:.2f}%，目标 {item["target_pct"]:.2f}%'
                ),
                'body': (
                    f'{direction}目标 {abs(deviation):.2f} 个百分点'
                    f'（你设定的容忍带 {threshold_pct:.1f}）。'
                    f'这条线是你自己定的，仅在越线当天提醒一次。'
                ),
                'dedup_key': build_dedup_key(SOURCE_TYPE, f'{source_key_base}{item["symbol"]}', day),
                'source_type': SOURCE_TYPE,
                'source_key': item['symbol'],
            }
        )
    return candidates


def _portfolio_scopes_with_targets(db: Session, family_id: int) -> list[tuple[int, str]]:
    """列出「设过目标且组合仍存在」的组合作用域：[(portfolio_id, name)]。

    只扫设过目标的组合：没定过规矩的组合即使偏离也无从判定（`target_pct` 全 None），
    扫它只会白跑一遍市值聚合。
    """
    rows = (
        db.query(TargetAllocation.portfolio_id, Portfolio.name)
        .join(Portfolio, Portfolio.id == TargetAllocation.portfolio_id)
        .filter(
            TargetAllocation.family_id == family_id,
            TargetAllocation.portfolio_id != FAMILY_DEFAULT_PORTFOLIO_ID,
            Portfolio.family_id == family_id,
            Portfolio.is_deleted.is_(False),
        )
        .distinct()
        .all()
    )
    return [(int(pid), name or f'组合 {pid}') for pid, name in rows]


def refresh_reminders(
    db: Session,
    family_id: int,
    *,
    threshold_pct: float = DEFAULT_THRESHOLD_PCT,
    today: Optional[date] = None,
) -> int:
    """跑一次偏离扫描并写入站内通知，返回**新建**条数（已存在则跳过）。

    扫描范围 = 家庭默认档 + 每个设过目标的组合档。组合档必须单独扫：目标按组合
    分档存，家庭档那一遍只看得到家庭默认目标。

    导入放在函数内而非模块顶层：`notification_service` 与本模块同属 services 层，
    顶层互引会在将来调整包结构时触发循环导入，延后到调用时更安全。
    """
    from app.services.notification import notification_service  # noqa: PLC0415

    created = notification_service.emit_many(
        db,
        family_id,
        collect_reminders(db, family_id, threshold_pct=threshold_pct, today=today),
    )
    for portfolio_id, name in _portfolio_scopes_with_targets(db, family_id):
        created += notification_service.emit_many(
            db,
            family_id,
            collect_reminders(
                db,
                family_id,
                threshold_pct=threshold_pct,
                today=today,
                portfolio_id=portfolio_id,
                scope_name=name,
            ),
        )
    return created
