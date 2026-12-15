# -*- coding: utf-8 -*-
"""产品名称别名「确认即记忆」（#3643 后续，记忆链③补强）。

为什么不能只靠 commit 写回：
导入确认只提交**已勾选且数据完整**的行（前端 confirmImport 只发选中行），而补码
抽屉里匹配的产品常因缺净值/缺数量被标「待补全」不入选——这批行既不落库也不写
别名，下次重新解析仍显示未匹配。别名是用户刚确认过的「名称→代码」映射，确认
那一刻就该记住，不等整批导入成功（前端 fire-and-forget，乐观更新不阻塞 UI）。

本模块只做入参清洗与字段适配，upsert 唯一实现仍在
:func:`app.services.importer.name_alias.record_import_aliases`。
"""

from dataclasses import dataclass
from typing import Iterable

from sqlalchemy.orm import Session

from app.services.importer.name_alias import record_import_aliases

#: 单次请求最多处理条数（抽屉一批缺码通常几十只，200 留足余量又挡住异常放大）
MAX_ALIAS_ITEMS = 200
MAX_NAME_LEN = 120
MAX_SYMBOL_LEN = 30
MAX_SOURCE_LEN = 30


@dataclass
class ConfirmedAlias:
    """最小记录形状：满足 `record_import_aliases` 读取的字段（不构造整条交易记录）。"""

    name: str
    symbol: str
    asset_type: str = 'fund'
    source: str = 'import_drawer'
    error: str = ''


def remember_confirmed_aliases(db: Session, raw_items: Iterable[dict]) -> int:
    """把补码抽屉确认的映射写入别名表，返回实际写入/更新的条数。

    非法/空项静默跳过；`asset_type` 不在可记忆品类时由 `record_import_aliases`
    自身过滤（单一判据来源 `name_alias.ALIASABLE_ASSET_TYPES`）。
    """
    items: list[ConfirmedAlias] = []
    seen: set[tuple[str, str]] = set()
    for raw in raw_items or []:
        if not isinstance(raw, dict):
            continue
        name = str(raw.get('name') or '').strip()[:MAX_NAME_LEN]
        symbol = str(raw.get('symbol') or '').strip()[:MAX_SYMBOL_LEN]
        if not name or not symbol:
            continue
        key = (name.upper(), symbol)
        if key in seen:
            continue
        seen.add(key)
        items.append(
            ConfirmedAlias(
                name=name,
                symbol=symbol,
                asset_type=str(raw.get('asset_type') or 'fund').strip() or 'fund',
                source=str(raw.get('source') or 'import_drawer').strip()[:MAX_SOURCE_LEN] or 'import_drawer',
            )
        )
        if len(items) >= MAX_ALIAS_ITEMS:
            break
    if not items:
        return 0
    return record_import_aliases(db, items)
