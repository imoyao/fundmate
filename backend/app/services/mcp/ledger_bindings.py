# -*- coding: utf-8 -*-
"""账户列表的「上游绑定」批量投影（账户卡片「上游同步」角标的数据源）。

## 为什么单独一个文件

账户列表的组装点是 ``services/ledger/ledger_summary_payload.build_ledger_list_items``，
而该文件已被 ``scripts/guard_service_size.py`` 的 BASELINE 冻结。把查询写进去只能靠
放宽基线；而「哪些账本绑了哪个上游账户」与「账户摘要怎么编排」本来就是两件职责，
故单独成文件，由列表装配点**每请求调用一次**（不是逐账本调用）。

## 契约（与前端 ``LedgerSyncLink`` 逐字对应）

- 一笔账本**没有**上游绑定时不出现在返回值里（调用方写 ``None``，前端按「无角标」渲染）；
- 只读**当前用户**的绑定：``mcp_account_links`` 是用户私有事实，家庭其他成员的上游
  账户 id 不该出现在别人的列表里；
- 一本账多条绑定时取最近更新的一条（改绑即覆盖 ``ledger_id``，见模型 docstring）。

## 为什么是两条查询而不是 join

账户绑定（``mcp_account_links``）与同步审计（``mcp_sync_audits``）都在 user 域，可以
join；但「最近一次同步时刻」是**聚合**语义，用 ``group by`` 一次算完比 join 后再去重
更直白，也不会因为一本账多次同步而把绑定行放大成 N 行。
"""

from __future__ import annotations

from typing import Any, Dict, Iterable

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.coerce import iso_or_none
from app.models.mcp_account_link import McpAccountLink
from app.models.mcp_sync_audit import McpSyncAudit


def bindings_by_ledger(db: Session, user_id: int, ledger_ids: Iterable[int]) -> Dict[int, Dict[str, Any]]:
    """``{ledger_id: sync_link}``：一次 ``in_`` 取绑定 + 一次 ``group by`` 取最近同步时刻。

    ``ledger_ids`` 为空时**不发查询**（``IN ()`` 在 SQLAlchemy 里会退化成恒假条件，
    既浪费一次往返，也让「没有账户」与「查不到」在日志里长得一样）。
    """
    ids = [int(item) for item in ledger_ids if item is not None]
    if not ids:
        return {}

    links = (
        db.query(McpAccountLink)
        .filter(McpAccountLink.user_id == user_id, McpAccountLink.ledger_id.in_(ids))
        .order_by(McpAccountLink.updated_at.desc(), McpAccountLink.id.desc())
        .all()
    )
    if not links:
        return {}

    # 最近一次成功同步的时刻：summary_json 为空的行是调用失败 / 历史行，没有「上游这么说」
    # 的声明可读，不能冒充「上次同步」。
    moments = dict(
        db.query(McpSyncAudit.ledger_id, func.max(McpSyncAudit.created_at))
        .filter(
            McpSyncAudit.user_id == user_id,
            McpSyncAudit.ledger_id.in_(ids),
            McpSyncAudit.summary_json.isnot(None),
        )
        .group_by(McpSyncAudit.ledger_id)
        .all()
    )

    # 函数内导入：连接器包会拉起 MCP 凭据层，模块顶层导入容易在启动期互相拉起。
    from app.services.mcp.sync_capabilities import provider_display_name  # noqa: PLC0415
    from app.services.mcp.sync_flow import ACCOUNT_GROUPS  # noqa: PLC0415

    result: Dict[int, Dict[str, Any]] = {}
    for link in links:
        if link.ledger_id in result:
            continue  # 已按 updated_at 降序取过最近一条
        result[link.ledger_id] = {
            'provider': link.provider,
            'provider_name': provider_display_name(link.provider),
            'group': link.account_group,
            'group_label': ACCOUNT_GROUPS.get(link.account_group, (link.account_group, ''))[0],
            'upstream_account_id': link.upstream_account_id,
            'last_synced_at': iso_or_none(moments.get(link.ledger_id)),
        }
    return result


__all__ = ['bindings_by_ledger']
