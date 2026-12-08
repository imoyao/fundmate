# -*- coding: utf-8 -*-
"""上游声明的读取与「账本同步概况」（D140）。

## 为什么不建账户快照表（本模块存在的理由）

上游账户汇总（总资产 / 可用资金 / 总市值 / 总负债）是**第三方对余额的声明**，
本地 ``positions`` 是**流水累加的结果**。两者事实不同，都必须留；但**落点只能有一个**：

- 本地口径的账户日资产 → ``asset_snapshots``（``ledger_id`` 非空即账户级，#1181）。
  它的模型注释写明「不新建账户快照表：拆两张必然出现『某日某账户的账面值』两套口径」；
- 第三方的原始报文与判定 → ``mcp_sync_audits``（#3304 起就有，一次同步一行）。

再建 ``mcp_account_snapshots`` 等于把上面两者各抄一份：既要处处解释「用哪张表」，
又因为按天 upsert 把同日多次同步压成一行——**证据变少，口径变多**。
故 D140 的形态是「审计行 + 一个摘要列」（``summary_json``）：读侧按账户取最近
一两条，页面上的数字全部由证据投影得出，不落第二份事实。

## 为什么摘要里还有「本地」

上游声明是**时点**的；拿「此刻」的本地市值去减它，差额里混进了行情波动，
那不是对账结论。故摘要同时记对账**当时**的本地市值与持仓数——它是这次对账的输入
（价格会变，事后无法精确复算），属于证据的一部分，不是重复存账本事实。

## 缺数据一律 None

上游没给 ≠ 资产为零。补 0 会让「差多少」这个结论失真，前端还会画成「真的清零」。
"""

import json
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from app.core.database import user_session
from app.domains.ledgers.models import Ledger
from app.models.mcp_account_link import McpAccountLink
from app.models.mcp_sync_audit import McpSyncAudit

#: 「较上次同步」只需要最近两条声明
COMPARE_ROWS = 2


def _number(value: Any) -> Optional[float]:
    """上游数值字段全是字符串（"369847.963000000"）；空串与解析失败都返回 None。"""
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


def _count(value: Any) -> Optional[int]:
    """持仓数等计数值：只接受非负整数，其余按缺失处理（不把字符串当个数用）。"""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def _yuan(cents: Optional[int]) -> Optional[float]:
    """分 → 元（展示）。None 原样返回。"""
    if cents is None:
        return None
    return round(cents / 100.0, 2)


def _iso(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat() if value is not None else None


def statement_digest(upstream: Dict[str, Any], local: Dict[str, Any], family: str) -> Dict[str, Any]:
    """一次对账的两侧数字 → 摘要（金额一律整数分，缺值为 None）。

    ``family == 'fund'`` 时用 ``totalAsset`` 顶替缺失的 ``totalMarketValue``：
    场外基金没有独立现金账户，资产即持仓，与 ``sync_flow`` 只比 ``totalAsset``
    是同一种口径；不兜底会让基金账户的「差额」永远显示占位符。

    这个结构是**本模块与 ``sync_flow`` 之间的私有契约**，不进 API、不进文档；
    写侧（``sync_flow``）与读侧（本模块）同源，改结构必须同时改两边的测试。
    """
    total_asset = _number(upstream.get('totalAsset'))
    market_value = _number(upstream.get('totalMarketValue'))
    if market_value is None and family == 'fund':
        market_value = total_asset
    local_market_value = _number(local.get('marketValue'))
    return {
        'upstream': {
            'available_funds_cents': _cents(_number(upstream.get('availableFunds'))),
            'total_market_value_cents': _cents(market_value),
            'total_asset_cents': _cents(total_asset),
            'total_liability_cents': _cents(_number(upstream.get('totalLiability'))),
        },
        'local': {
            'market_value_cents': _cents(local_market_value),
            'position_count': _count(local.get('positionCount')),
            'dormant_count': _count(local.get('dormantCount')),
        },
        'diff': {
            # 差值一律「上游 − 本地」；缺任一侧就是 None，绝不补 0
            'market_value_cents': None
            if market_value is None or local_market_value is None
            else _cents(market_value - local_market_value),
        },
    }


def _statement_view(row: McpSyncAudit) -> Optional[Dict[str, Any]]:
    """审计行 → 展示结构（元）。摘要缺失 / 损坏返回 None：跳过，不从 payload 反解。

    反解原始报文看似「更全」，实则让读路径依赖上游字段名与报文顺序，上游改一次
    就全线失真；而摘要列由写侧同源生成，结构变了测试先红。
    """
    try:
        digest = json.loads(row.summary_json or '')
    except (TypeError, ValueError):
        return None
    if not isinstance(digest, dict):
        return None
    upstream = digest.get('upstream') if isinstance(digest.get('upstream'), dict) else {}
    local = digest.get('local') if isinstance(digest.get('local'), dict) else {}
    diff = digest.get('diff') if isinstance(digest.get('diff'), dict) else {}
    return {
        # as_of 取审计行的 created_at：那是「这句话被记下的时刻」，也是上游返回被接收的时刻
        'as_of': _iso(row.created_at),
        'tool': row.tool,
        'confidence': row.confidence,
        'total_asset': _yuan(upstream.get('total_asset_cents')),
        'available_funds': _yuan(upstream.get('available_funds_cents')),
        'total_market_value': _yuan(upstream.get('total_market_value_cents')),
        'total_liability': _yuan(upstream.get('total_liability_cents')),
        'local_market_value': _yuan(local.get('market_value_cents')),
        'local_position_count': local.get('position_count'),
        'diff_market_value': _yuan(diff.get('market_value_cents')),
    }


def _statement_rows(
    user_id: int,
    provider: str,
    ledger_id: int,
    upstream_account_id: str,
    limit: int = COMPARE_ROWS,
) -> List[Tuple[datetime, Dict[str, Any]]]:
    """某账户在某账本上的最近声明（新到旧），返回 ``(created_at, view)``。

    过滤条件三件套缺一不可：``ledger_id`` 定落点、``upstream_account_id`` 定账户
    （一本账可能同时接了证券与基金两个上游账户，混起来会算出假的「较上次变化」）、
    ``summary_json IS NOT NULL`` 排除调用失败与历史行（它们没有声明可读）。

    在 session 内把 ORM 行转成纯字典：``user_session`` 出栈后属性会过期，
    带出去的行对象访问 ``created_at`` 会炸（DetachedInstanceError）。
    """
    with user_session() as db:
        rows = (
            db.query(McpSyncAudit)
            .filter(
                McpSyncAudit.user_id == user_id,
                McpSyncAudit.provider == provider,
                McpSyncAudit.ledger_id == ledger_id,
                McpSyncAudit.upstream_account_id == upstream_account_id,
                McpSyncAudit.summary_json.isnot(None),
            )
            .order_by(McpSyncAudit.created_at.desc(), McpSyncAudit.id.desc())
            .limit(limit)
            .all()
        )
        return [(row.created_at, view) for row in rows if (view := _statement_view(row)) is not None]


def statement_history(
    user_id: int, provider: str, ledger_id: int, upstream_account_id: str, limit: int = COMPARE_ROWS
) -> List[Dict[str, Any]]:
    """某账户的声明历史（新到旧），第一条即「最近一次同步」。"""
    return [view for _, view in _statement_rows(user_id, provider, ledger_id, upstream_account_id, limit)]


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


def _newest_statement(
    user_id: int, ledger_id: int, links: List[Dict[str, Any]]
) -> Tuple[Optional[Dict[str, Any]], List[Dict[str, Any]]]:
    """最近一次声明所属的绑定 + 该账户最近两条声明。

    为什么不是「取第一条绑定」：一本账可能同时接了证券与基金账户，最近同步的
    未必是最近改绑的那个。以**声明时刻**为准，页面才不会拿旧账户的旧数字冒充
    「上次同步」。
    """
    best: Tuple[Optional[datetime], Optional[Dict[str, Any]], List[Dict[str, Any]]] = (None, None, [])
    for link in links:
        rows = _statement_rows(user_id, link['provider'], ledger_id, link['upstream_account_id'])
        if not rows:
            continue
        moment = rows[0][0]
        if best[1] is None or (moment is not None and (best[0] is None or moment > best[0])):
            best = (moment, link, [view for _, view in rows])
    return best[1], best[2]


def ledger_sync_overview(user_id: int, ledger_id: int) -> Optional[Dict[str, Any]]:
    """账本详情页「数据同步」区块的全部数据；账本不属于该用户时返回 None（视图 404）。

    返回结构**给页面直接渲染**：绑定、最近一条上游声明、与上次的差额、能力矩阵。
    刻意不返回 ``last_reconcile_at``：它就是 ``statement.as_of``，同一个事实给两个
    字段，迟早出现「上次同步时间写着 19:20、声明写着 19:18」这种自相矛盾的界面。
    上游失败的尝试（``confidence=error``）没有摘要，天然不出现在这里——那是审计
    语义，要看得去对账结果，不在「账户现在长什么样」这块卡片里混。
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
        'statement': None,
        'change': None,
        'capabilities': [],
    }
    if not links:
        return base

    link, history = _newest_statement(user_id, ledger_id, links)
    if link is None:
        return base
    base['link'] = link
    base['statement'] = history[0]
    if len(history) >= 2:
        current, previous = history[0]['total_asset'], history[1]['total_asset']
        if current is not None and previous is not None:
            # 「较上次同步」：两次声明之间外部资金进出 / 分红到账的直接证据
            base['change'] = {'previous_as_of': history[1]['as_of'], 'total_asset': round(current - previous, 2)}
    base['capabilities'] = capabilities_for(link['provider'], link['group'])
    base['group_label'] = ACCOUNT_GROUPS.get(link['group'], (link['group'], ''))[0]
    base['provider_name'] = provider_display_name(link['provider'])
    return base
