# -*- coding: utf-8 -*-
"""账户快照的读写与「账本同步概况」（D140）。

为什么单独成模块，而不是塞进 ``sync_flow``：那边是**流程编排**（选账户 → 调工具 →
逐条比对 → 审计），已经贴着 800 行闸门；这里是**状态读写**（按天 upsert 快照、
按账本反查绑定与上次同步时间），与 ``account_link`` 的定位同族。

口径纪律（与 ``sync_flow`` 模块头一致，且是本次改造的边界）：

- 上游给的是**余额快照**，本地账本记的是**流水累加**。快照只存本表、只用于
  「跨口径核对」，**绝不回写** positions / transactions / ledgers 的任何字段；
- 同一天多次同步幂等覆盖（唯一键 ``(user, provider, group, account_id, date)``），
  跨天各留一行——用户不定期手动同步的差额本身是信息（外部资金进出、分红到账）；
- 缺字段一律存 NULL：上游没给 ≠ 资产为零，补 0 会让「差多少」这个结论失真。
"""

from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.core.database import user_session
from app.core.time_utils import now_shanghai
from app.domains.ledgers.models import Ledger
from app.models.mcp_account_link import McpAccountLink
from app.models.mcp_account_snapshot import McpAccountSnapshot
from app.models.mcp_sync_audit import McpSyncAudit

#: 概览里回看历史快照的天数（够看「最近一个月同步过几次、总资产怎么走」）
HISTORY_DAYS = 30


def _number(value: Any) -> Optional[float]:
    """上游数值字段全是字符串（"369847.963000000"）；解析失败返回 None。"""
    if value is None or value == '':
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _cents(value: Optional[float]) -> Optional[int]:
    """元 → 分（整数）。None 原样返回：缺字段不能变成 0 分。"""
    if value is None:
        return None
    return int(round(value * 100))


def _yuan(cents: Optional[int]) -> Optional[float]:
    """分 → 元（读侧展示）。None 原样返回。"""
    if cents is None:
        return None
    return round(cents / 100.0, 2)


def _iso(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat() if value is not None else None


def parse_upstream_summary(payload: Dict[str, Any], family: str) -> Dict[str, Optional[float]]:
    """从上游账户查询返回里抽账户级汇总（元）。

    ``queryStockPosition`` 与 ``queryFundAccount`` 的汇总字段并不完全一致：
    股票账户有 ``availableFunds`` / ``totalLiability``；基金账户只有 ``totalAsset``
    （场外基金没有「可用资金」，也不融资）。基金账户缺 ``totalMarketValue`` 时
    用 ``totalAsset`` 顶替——货基 / 场外组合的资产就是持仓，不存在另一块现金，
    这与 ``sync_flow`` 对账时「基金只比 totalAsset」的口径一致。
    """
    total_asset = _number(payload.get('totalAsset'))
    market_value = _number(payload.get('totalMarketValue'))
    if market_value is None and family == 'fund':
        market_value = total_asset
    return {
        'available_funds': _number(payload.get('availableFunds')),
        'total_market_value': market_value,
        'total_asset': total_asset,
        'total_liability': _number(payload.get('totalLiability')),
    }


def archive_from_reconcile(
    user_id: int,
    provider: str,
    account: Dict[str, Any],
    ledger_id: int,
    family: str,
    payload: Dict[str, Any],
    held_local: Dict[str, Dict[str, Any]],
    confidence: str,
) -> Optional[Dict[str, Any]]:
    """对账成功后按天存档账户快照（``run_reconcile`` 的唯一调用点）。

    为什么单独成函数而不是在 ``run_reconcile`` 里铺开：那个函数已 118 行、贴着
    120 行的闸门；这里只是「把已经算好的两侧数字落一行」，属于状态读写，
    放回本模块才符合分层（流程编排 vs 状态持久化）。
    """
    local_market_value = round(sum(item['marketValue'] for item in held_local.values()), 2)
    return record_snapshot(
        user_id=user_id,
        provider=provider,
        group=str(account.get('group')),
        upstream_account_id=str(account.get('id')),
        ledger_id=ledger_id,
        summary=parse_upstream_summary(payload, family),
        local_market_value=local_market_value,
        local_position_count=len(held_local),
        confidence=confidence,
    )


def record_snapshot(
    *,
    user_id: int,
    provider: str,
    group: str,
    upstream_account_id: str,
    ledger_id: int,
    summary: Dict[str, Optional[float]],
    local_market_value: Optional[float],
    local_position_count: Optional[int],
    confidence: Optional[str],
    source: str = 'reconcile',
) -> Optional[Dict[str, Any]]:
    """按天 upsert 一行快照，返回落库后的展示结构；失败返回 None（不打断业务流）。

    为什么 upsert 而不是「先查后插」：同一天连点同步 / 两个标签页同时同步都会
    命中这条唯一键，先查后插的窗口里后到者会撞唯一键抛 IntegrityError，而未捕获的
    500 在前端只会显示「同步失败」——真因完全不可见（同 ``account_link._upsert_link``）。

    为什么失败不抛出：快照是**旁路留痕**，写失败不该让一次成功的对账变成失败
    （与 ``sync_flow._write_audit`` 同纪律）。调用方拿到 None 继续返回对账结果。
    """
    moment = now_shanghai().replace(tzinfo=None)
    values = {
        'user_id': user_id,
        'provider': provider,
        'account_group': group,
        'upstream_account_id': upstream_account_id,
        'ledger_id': ledger_id,
        'snapshot_date': moment.date(),
        'as_of': moment,
        'available_funds_cents': _cents(summary.get('available_funds')),
        'total_market_value_cents': _cents(summary.get('total_market_value')),
        'total_asset_cents': _cents(summary.get('total_asset')),
        'total_liability_cents': _cents(summary.get('total_liability')),
        'local_market_value_cents': _cents(local_market_value),
        'local_position_count': local_position_count,
        'confidence': confidence,
        'source': source,
    }
    keys = ['user_id', 'provider', 'account_group', 'upstream_account_id', 'snapshot_date']
    try:
        with user_session() as db:
            try:
                table_insert = pg_insert if db.get_bind().dialect.name == 'postgresql' else sqlite_insert
                stmt = table_insert(McpAccountSnapshot).values(**values)
                update_fields = {key: value for key, value in values.items() if key not in keys}
                db.execute(stmt.on_conflict_do_update(index_elements=keys, set_=update_fields))
                from flask import has_request_context  # noqa: PLC0415

                if not has_request_context():
                    db.commit()
            except Exception:
                db.rollback()
                raise
    except Exception:  # noqa: BLE001 - 旁路留痕失败不允许打断对账
        from loguru import logger

        logger.exception(f'账户快照落库失败 provider={provider} ledger={ledger_id}')
        return None
    market_value = summary.get('total_market_value')
    return {
        'snapshot_date': moment.date().isoformat(),
        'as_of': _iso(moment),
        'available_funds': summary.get('available_funds'),
        'total_market_value': market_value,
        'total_asset': summary.get('total_asset'),
        'total_liability': summary.get('total_liability'),
        'local_market_value': local_market_value,
        'local_position_count': local_position_count,
        # 与读路径同构：差值一律「上游 − 本地」；缺任一值就是 None，不补 0
        'diff_market_value': None
        if market_value is None or local_market_value is None
        else round(market_value - local_market_value, 2),
        'confidence': confidence,
    }


def _snapshot_view(row: McpAccountSnapshot) -> Dict[str, Any]:
    """ORM 行 → 展示结构（元）。差值一律「上游 − 本地」，缺任一值就是 None。"""
    upstream = _yuan(row.total_market_value_cents)
    local = _yuan(row.local_market_value_cents)
    return {
        'snapshot_date': row.snapshot_date.isoformat() if row.snapshot_date else None,
        'as_of': _iso(row.as_of),
        'available_funds': _yuan(row.available_funds_cents),
        'total_market_value': upstream,
        'total_asset': _yuan(row.total_asset_cents),
        'total_liability': _yuan(row.total_liability_cents),
        'local_market_value': local,
        'local_position_count': row.local_position_count,
        'diff_market_value': None if upstream is None or local is None else round(upstream - local, 2),
        'confidence': row.confidence,
    }


def _query_snapshots(
    user_id: int,
    provider: str,
    group: str,
    upstream_account_id: str,
    *,
    days: Optional[int] = None,
    limit: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """按账户查快照（倒序）；``days`` 为 None 表示不限时间窗。

    时间窗与条数分开给：概览里「最近一次同步」不能因为超过 30 天就显示成没同步过，
    而「较上次变化」又只需要最近两条——两种需求共用一个入口，避免各写一遍过滤。
    """
    with user_session() as db:
        q = db.query(McpAccountSnapshot).filter(
            McpAccountSnapshot.user_id == user_id,
            McpAccountSnapshot.provider == provider,
            McpAccountSnapshot.account_group == group,
            McpAccountSnapshot.upstream_account_id == upstream_account_id,
        )
        if days is not None:
            # 业务日一律东八区：UTC 16:00 之后本地已是「明天」，date.today() 会少看一天
            q = q.filter(McpAccountSnapshot.snapshot_date >= now_shanghai().date() - timedelta(days=days))
        q = q.order_by(McpAccountSnapshot.snapshot_date.desc(), McpAccountSnapshot.id.desc())
        if limit is not None:
            q = q.limit(limit)
        return [_snapshot_view(row) for row in q.all()]


def snapshot_history(
    user_id: int, provider: str, group: str, upstream_account_id: str, days: int = HISTORY_DAYS
) -> List[Dict[str, Any]]:
    """最近 ``days`` 天的快照，按日期倒序（第一行即最新）。"""
    return _query_snapshots(user_id, provider, group, upstream_account_id, days=days)


def latest_snapshot(user_id: int, provider: str, group: str, upstream_account_id: str) -> Optional[Dict[str, Any]]:
    """最新一条快照（不设时间窗：历史再久也是「最近一次同步」的证据）。"""
    rows = _query_snapshots(user_id, provider, group, upstream_account_id, limit=1)
    return rows[0] if rows else None


def _last_reconcile_at(user_id: int, provider: str, ledger_id: int) -> Optional[str]:
    """该账本最近一次成功的对账时间（审计行是唯一可信来源，任务表会被清理）。"""
    with user_session() as db:
        row = (
            db.query(McpSyncAudit.created_at)
            .filter(
                McpSyncAudit.user_id == user_id,
                McpSyncAudit.provider == provider,
                McpSyncAudit.ledger_id == ledger_id,
                McpSyncAudit.confidence != 'error',
            )
            .order_by(McpSyncAudit.created_at.desc(), McpSyncAudit.id.desc())
            .first()
        )
        return _iso(row[0]) if row else None


def bindings_for_ledger(user_id: int, ledger_id: int) -> List[Dict[str, Any]]:
    """该账本的上游绑定（一条账本理论上可被多个上游账户指认，按最近更新排序）。"""
    from app.services.mcp.sync_flow import ACCOUNT_GROUPS  # noqa: PLC0415 - 避免循环导入

    with user_session() as db:
        links = (
            db.query(McpAccountLink)
            .filter(McpAccountLink.user_id == user_id, McpAccountLink.ledger_id == ledger_id)
            .order_by(McpAccountLink.updated_at.desc(), McpAccountLink.id.desc())
            .all()
        )
        return [
            {
                'provider': link.provider,
                'group': link.account_group,
                'group_label': ACCOUNT_GROUPS.get(link.account_group, (link.account_group, ''))[0],
                'upstream_account_id': link.upstream_account_id,
                'authority': link.authority,
                'updated_at': _iso(link.updated_at),
            }
            for link in links
        ]


def ledger_sync_overview(user_id: int, ledger_id: int) -> Optional[Dict[str, Any]]:
    """账本详情页「数据同步」区块的全部数据；账本不属于该用户时返回 None（视图 404）。

    返回结构是**给页面直接渲染**的：绑定、最近快照、与上次的差额、上次对账时间、
    以及该上游账户当前能同步哪些数据（能力矩阵，含未接入项，前端据此显示「待接入」
    而不是假装支持）。
    """
    from app.services.mcp.sync_capabilities import capabilities_for, provider_display_name  # noqa: PLC0415
    from app.services.mcp.sync_flow import ACCOUNT_GROUPS  # noqa: PLC0415

    with user_session() as db:
        ledger = db.get(Ledger, ledger_id)
        if ledger is None:
            return None
        from app.services.mcp.account_link import ledger_belongs_to_user  # noqa: PLC0415

        if not ledger_belongs_to_user(user_id, ledger_id):
            return None
        ledger_name = ledger.name

    links = bindings_for_ledger(user_id, ledger_id)
    base: Dict[str, Any] = {
        'ledger': {'id': ledger_id, 'name': ledger_name},
        'bound': bool(links),
        'links': links,
        'link': links[0] if links else None,
        'snapshot': None,
        'change': None,
        'last_reconcile_at': None,
        'capabilities': [],
    }
    if not links:
        return base

    link = links[0]
    provider = link['provider']
    group = link['group']
    account_id = link['upstream_account_id']
    # 最近两条：第一条展示，第二条算「较上次同步」的差额（不受 30 天窗口限制）
    history = _query_snapshots(user_id, provider, group, account_id, limit=2)
    base['snapshot'] = history[0] if history else None
    if len(history) >= 2 and history[0]['total_asset'] is not None and history[1]['total_asset'] is not None:
        base['change'] = {
            'previous_as_of': history[1]['as_of'],
            'total_asset': round(history[0]['total_asset'] - history[1]['total_asset'], 2),
        }
    base['last_reconcile_at'] = _last_reconcile_at(user_id, provider, ledger_id)
    base['capabilities'] = capabilities_for(provider, group)
    base['group_label'] = ACCOUNT_GROUPS.get(group, (group, ''))[0]
    base['provider_name'] = provider_display_name(provider)
    return base
