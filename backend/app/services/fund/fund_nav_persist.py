# -*- coding: utf-8 -*-
"""净值的**落库口径**（`daily_worth` 的唯一写入口）。

## 为什么单独成模块

`FundService._persist_navs` 是它唯一调用方，但那条规则（累计净值只写真实值）容易被
「顺手写一行」破坏，而破坏的后果不体现在报错里、只体现在**算低的收益率**上：

历史实现写 `acc_nav = nav_val`（两列恒等）。调用方只拿得到单位净值时，它被迫编一个
「累计净值」，分红过的基金于是把分红算成没发生——`NavService.get_navs_at_or_before`
明确「区间涨跌幅优先取 acc_nav」，拿等于 unit 的值去算，等于把累计涨幅系统性算低。
本机 006717 实测 `unit 1.3318 / acc 1.3818`（差 0.05，约 3.7%）。

「不知道累计净值」写 `NULL` 是诚实的；编一个等于 unit 的数是错的。

模块放这里而不是写进 `fund_service`（已在 `guard_service_size` 的冻结基线内），
也让这条规则有个能被单独测试、单独引用的名字。
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Dict, Optional

from loguru import logger

from app.core import database
from app.domains.funds.models import DailyWorth


def persist_navs(
    nav_map: Dict[str, Decimal],
    target_date: date,
    acc_map: Optional[Dict[str, Optional[Decimal]]] = None,
) -> None:
    """把远程净值幂等 upsert 进 `daily_worth`。

    - 已有行：`unit_nav` 照写；`acc_nav` **只在给出真实值时**写（不拿 unit 顶替、也不清空）；
    - 新行：`acc_nav` 取 `acc_map` 里的值，没有就留 `NULL`。

    失败整体回滚并抛出（调用方要能感知「这次没落库」）。
    """
    acc_map = acc_map or {}
    with database.get_session() as db:
        try:
            for code, nav_val in nav_map.items():
                acc_val = acc_map.get(code)
                existing = (
                    db.query(DailyWorth).filter(DailyWorth.fund_code == code, DailyWorth.date == target_date).first()
                )
                if existing:
                    existing.unit_nav = nav_val
                    if acc_val is not None:
                        existing.acc_nav = acc_val
                else:
                    db.add(
                        DailyWorth(
                            fund_code=code,
                            date=target_date,
                            unit_nav=nav_val,
                            acc_nav=acc_val,
                        )
                    )
            db.commit()
            logger.info(f'净值持久化成功: {len(nav_map)} 条记录')
        except Exception:
            db.rollback()
            logger.exception('净值持久化失败')
            raise


__all__ = ['persist_navs']
