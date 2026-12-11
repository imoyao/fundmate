# -*- coding: utf-8 -*-
"""单值序列的批量写入（历史回填专用）。

## 为什么不复用 ``TemperatureService.save_singles``

``save_singles`` 的语义是「今日快照」：逐条 delete 同日旧行再插入。红利温度首次
接入要回填 2020 年至今约 1680 行，逐条 delete 会让一次 job 变成 1680 次 DELETE
（实测数十秒，且把写锁占在温度任务里）。

本模块的做法是：先按 ``(source, name)`` 取出生效区间内的既有行，一次性删冲突，
再 ``add_all``。语义仍是「(source, name, 日期) 幂等」，只是批量化。

## 为什么单独成文件而不是塞回 service

``services/thermometer/service.py`` 是体量冻结文件（``scripts/guard_service_size.py``），
往冻结文件里加 50 行必然顶破闸门；而这是「另一种写入策略」而非「聚合查询」，
按职责拆开也更好读。
"""

from __future__ import annotations

from typing import Any, List

from loguru import logger

from app.core import database
from app.domains.temperature.models import MarketSingleValue
from app.services.thermometer.record_date import as_date


def save_single_series(items: List[dict]) -> int:
    """批量写入带历史日期的单值序列，返回写入行数。"""
    if not items:
        return 0
    db = database.get_session()
    try:
        grouped: dict[tuple[Any, Any], List[dict]] = {}
        for item in items:
            grouped.setdefault((item.get('source'), item.get('name')), []).append(item)

        deleted = 0
        for (source, name), rows in grouped.items():
            dates = sorted({as_date(r.get('collected_at')) for r in rows})
            if not dates:
                continue
            conflict_ids = [
                row_id
                for (row_id,) in db.query(MarketSingleValue.id).filter(
                    MarketSingleValue.source == source,
                    MarketSingleValue.name == name,
                    MarketSingleValue.collected_at >= dates[0],
                    MarketSingleValue.collected_at <= dates[-1],
                )
            ]
            for start in range(0, len(conflict_ids), 500):
                chunk = conflict_ids[start : start + 500]
                db.query(MarketSingleValue).filter(MarketSingleValue.id.in_(chunk)).delete(synchronize_session=False)
                deleted += len(chunk)

        for item in items:
            db.add(
                MarketSingleValue(
                    source=item.get('source'),
                    name=item.get('name'),
                    value=item.get('value'),
                    label=item.get('label'),
                    unit=item.get('unit'),
                    collected_at=item.get('collected_at'),
                    stale=item.get('stale', False),
                )
            )
        db.commit()
        if deleted:
            logger.info(f'历史序列回填覆盖旧行 {deleted} 条')
        return len(items)
    except Exception as e:
        db.rollback()
        logger.error(f'保存历史序列失败: {e}')
        raise
    finally:
        db.close()
