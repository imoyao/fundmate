# -*- coding: utf-8 -*-
"""自选同步（S1）：把外部平台「关注的产品」拉进本地自选，带来源标记与容量闸门。

三条口径都是产品规则，**不要在调用点各自重写**：

1. **解除同步 ≠ 删除**。``detach()`` 默认只把 ``sync_state`` 置 ``detached``——数据留在
   自选里、用户继续可用，只是「不再跟随上游」。只有显式 ``purge=True`` 才删，且**只删该
   来源**的行，绝不碰手工条目（``source='manual'``）。
2. **容量按「家庭自选总数」算，不按单次导入数算**。超限在**预览阶段**就返回
   ``need_selection`` / ``limit_reached``，**一行都不写**——不允许「取前 N 条」这种静默截断
   （上游返回顺序无语义保证，截断等于随机丢数据，用户还以为同步完了）。
3. **批量写入**：一次 ``SELECT`` 去重 + 一次 ``bulk_insert_mappings``，禁止逐条
   ``query`` / ``flush``（N+1）。

分层：总量上限只对**免费家庭**生效（通过 ``entitlement_check`` 的
``pro-watchlist-capacity`` 权益判定）；Pro 家庭不限量。另有 ``HARD_UPSTREAM_CEILING``
技术硬顶，超了报「上游数据异常」，**不得**说成「额度不够」——两者成因完全不同。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from loguru import logger
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.time_utils import now_shanghai
from app.domains.watchlist.models import WatchlistItem

#: 免费家庭自选总条数上限（付费家庭不限）。口径见模块 docstring 第 2 条。
FREE_TOTAL_LIMIT = 500
#: 技术硬顶：上游一次返回超过它一律判「上游异常」，避免异常响应把库灌满。
HARD_UPSTREAM_CEILING = 1000
#: Pro 权益键（须同时登记进 ``entitlement_check.PRO_FEATURES`` 白名单，否则 check 会抛）
PRO_FEATURE = 'pro-watchlist-capacity'

#: provider → 落库的 source 值（也是「解除同步」的作用域键）
SOURCE_BY_PROVIDER: Dict[str, str] = {
    'qieman': 'mcp:qieman',
    'ttfund': 'connector:ttfund',
}

SYNC_ACTIVE = 'active'
SYNC_DETACHED = 'detached'


class WatchlistSyncError(ValueError):
    """同步前置条件不满足（provider 未登记 / 上游返回异常 / 额度不足）。"""


@dataclass(frozen=True)
class FollowItem:
    """上游「关注的产品」一条。"""

    code: str
    name: str
    asset_type: str  # portfolio / fund
    market: str
    venue: str

    @property
    def key(self) -> Tuple[str, str, str]:
        """与 ``uk_watchlist_family_symbol_market_venue`` 同口径的去重键。"""
        return (self.code, self.market, self.venue)


def source_of(provider: str) -> str:
    try:
        return SOURCE_BY_PROVIDER[provider]
    except KeyError:
        raise WatchlistSyncError(
            f'不支持从 {provider} 同步自选（已登记：{", ".join(sorted(SOURCE_BY_PROVIDER))}）'
        ) from None


# ── 容量 ──────────────────────────────────────────────────────────────


def total_limit(db: Session, family_id: int) -> Tuple[Optional[int], str]:
    """(上限, 档位)。``None`` = 不限（Pro）。"""
    from app.services.entitlements.check import check_entitlement  # 函数级导入：启动序安全

    if check_entitlement(db, family_id, PRO_FEATURE).granted:
        return None, 'pro'
    return FREE_TOTAL_LIMIT, 'free'


def count_items(db: Session, family_id: int) -> int:
    return int(db.query(func.count(WatchlistItem.id)).filter(WatchlistItem.family_id == family_id).scalar() or 0)


# ── 上游取数（且慢）────────────────────────────────────────────────────


def parse_follows_payload(text: str) -> List[FollowItem]:
    """``GetUserFollowProductCodes`` 的文本载荷 → FollowItem 列表。

    实测形态（2026-12-23）：``{"content": [{"code": "ZH013136", "name": "...",
    "prodType": "PO"}], "totalElements": 9}``。``PO`` = 组合/策略（平台原生码，
    自选里 market/venue 留空），``FUND`` = 场外基金（六位码、venue=OTC）。
    """
    try:
        payload = json.loads(text)
    except ValueError:
        raise WatchlistSyncError('上游返回不是 JSON，无法识别自选清单') from None
    rows = payload.get('content') if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        raise WatchlistSyncError('上游返回缺少 content 列表')
    items: List[FollowItem] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        code = str(row.get('code') or '').strip()
        if not code:
            continue
        prod_type = str(row.get('prodType') or '').upper()
        name = str(row.get('name') or '')
        if prod_type == 'PO':
            items.append(FollowItem(code=code, name=name, asset_type='portfolio', market='', venue=''))
        elif prod_type == 'FUND':
            items.append(FollowItem(code=code, name=name, asset_type='fund', market='', venue='OTC'))
        else:
            # 未登记的产品类型不静默丢弃：让调用方在日志里看得见
            logger.warning('[watchlist.sync] 跳过未登记的上游产品类型 prodType={} code={}', prod_type, code)
    return items


def fetch_qieman_follows(user_id: int, follow_type: str = 'PO') -> List[FollowItem]:
    """调且慢 ``GetUserFollowProductCodes``（需 level2 账户授权）。"""
    from app.services.mcp import get_provider
    from app.services.mcp.connection_check import _post_factory, _tools_from_response  # noqa: F401
    from app.services.mcp.credentials import DataScope, resolve_token
    from app.services.mcp.oauth_connection_routes import resolve_user_route

    provider = get_provider('qieman')
    token = resolve_token('qieman', DataScope.USER_PRIVATE, user_id=user_id)
    route = resolve_user_route('qieman', user_id, token)
    transport = provider.build_transport(_post_factory(provider, token, route))
    sid = transport._ensure_session(token)
    resp = transport._post(
        {
            'jsonrpc': '2.0',
            'id': 11,
            'method': 'tools/call',
            'params': {'name': 'GetUserFollowProductCodes', 'arguments': {'type': follow_type}},
        },
        sid,
    )
    text = _tool_text(resp)
    return parse_follows_payload(text)


def _tool_text(resp: Any) -> str:
    """从 MCP 响应里取工具文本载荷；协议/上游错误按原有分类抛出。"""
    from app.services.mcp.errors import McpBadResponse, classify_payload
    from app.services.mcp.transport import _response_text

    if getattr(resp, 'status_code', 200) != 200:
        raise WatchlistSyncError(f'上游 HTTP {resp.status_code}，未能取到自选清单')
    body = _response_text(resp)
    for line in body.splitlines():
        line = line.strip()
        if line.startswith('data:'):
            line = line[5:].strip()
        if not line.startswith('{'):
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        if 'error' in msg:
            raise WatchlistSyncError(f'上游返回错误：{classify_payload(msg["error"], provider="qieman").user_message}')
        result = msg.get('result') or {}
        if result.get('isError'):
            raise WatchlistSyncError('上游工具返回 isError（账户数据不可用或授权档位不足）')
        for chunk in result.get('content') or []:
            if chunk.get('type') == 'text':
                return str(chunk.get('text') or '')
    raise McpBadResponse('上游未返回可解析的工具结果', provider='qieman')


def _guard_upstream_volume(items: Sequence[FollowItem]) -> None:
    if len(items) > HARD_UPSTREAM_CEILING:
        raise WatchlistSyncError(
            f'上游一次返回 {len(items)} 条，超过技术上限 {HARD_UPSTREAM_CEILING}，判为上游数据异常，已拒绝'
        )


# ── 预览 / 应用 / 解除 ────────────────────────────────────────────────

Fetcher = Callable[..., List[FollowItem]]


def _load_existing(
    db: Session, family_id: int, items: Iterable[FollowItem]
) -> Dict[Tuple[str, str, str], WatchlistItem]:
    """一次查询把候选键的已存在行全部取回（禁止逐条查）。"""
    keys = [item.key for item in items]
    symbols = {k[0] for k in keys}
    if not symbols:
        return {}
    rows = db.query(WatchlistItem).filter(WatchlistItem.family_id == family_id, WatchlistItem.symbol.in_(symbols)).all()
    return {((r.symbol or ''), (r.market or ''), (r.venue or '')): r for r in rows}


def preview(
    db: Session,
    family_id: int,
    provider: str,
    *,
    user_id: Optional[int] = None,
    fetch: Optional[Fetcher] = None,
    follow_type: str = 'PO',
) -> Dict[str, Any]:
    """只读预览：上游有什么、本地已有什么、还剩多少名额。"""
    src = source_of(provider)
    items = _dedupe(_fetch(fetch, provider, user_id, follow_type, db=db))
    _guard_upstream_volume(items)
    existing = _load_existing(db, family_id, items)
    current = count_items(db, family_id)
    limit, tier = total_limit(db, family_id)
    would_add = [i for i in items if i.key not in existing]
    remaining = None if limit is None else max(limit - current, 0)
    if limit is None:
        decision = 'ok'
    elif remaining == 0:
        decision = 'limit_reached'
    elif current + len(would_add) > limit:
        decision = 'need_selection'
    else:
        decision = 'ok'
    return {
        'provider': provider,
        'source': src,
        'tier': tier,
        'limit_total': limit,
        'current_total': current,
        'remaining_slots': remaining,
        'upstream_total': len(items),
        'would_add': len(would_add),
        'overflow': 0 if limit is None else max(current + len(would_add) - limit, 0),
        'decision': decision,
        'items': [
            {
                'code': item.code,
                'name': item.name,
                'asset_type': item.asset_type,
                'market': item.market,
                'venue': item.venue,
                'exists': item.key in existing,
                'sync_state': (existing[item.key].sync_state if item.key in existing else None),
            }
            for item in items
        ],
    }


def apply(
    db: Session,
    family_id: int,
    provider: str,
    *,
    selected: Optional[Sequence[str]] = None,
    user_id: Optional[int] = None,
    fetch: Optional[Fetcher] = None,
    follow_type: str = 'PO',
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    """把上游关注列表写入自选（批量）。``selected`` 给定时只写这些 code。"""
    src = source_of(provider)
    items = _dedupe(_fetch(fetch, provider, user_id, follow_type, db=db))
    _guard_upstream_volume(items)
    existing = _load_existing(db, family_id, items)
    candidates = [i for i in items if i.key not in existing]
    if selected is not None:
        wanted: Set[str] = {str(c) for c in selected}
        candidates = [i for i in candidates if i.code in wanted]

    current = count_items(db, family_id)
    limit, tier = total_limit(db, family_id)
    if limit is not None and current + len(candidates) > limit:
        # 不写半截：要么整批在额度内，要么让调用方显式指定子集（selected）后重试
        return {
            'provider': provider,
            'source': src,
            'tier': tier,
            'applied': 0,
            'decision': 'need_selection',
            'current_total': current,
            'limit_total': limit,
            'remaining_slots': max(limit - current, 0),
            'requested': len(candidates),
            'skipped_existing': len(items) - len([i for i in items if i.key not in existing]),
        }

    stamp = now or now_shanghai().replace(tzinfo=None)
    if candidates:
        try:
            db.bulk_insert_mappings(
                WatchlistItem,
                [
                    {
                        'family_id': family_id,
                        'symbol': item.code,
                        'name': item.name,
                        'market': item.market,
                        'venue': item.venue,
                        'asset_type': item.asset_type,
                        'status': 'WATCHING',
                        'source': src,
                        'sync_state': SYNC_ACTIVE,
                        'external_code': item.code,
                        'synced_at': stamp,
                    }
                    for item in candidates
                ],
            )
        except IntegrityError:
            # 去重已按唯一键做过；仍撞冲突只可能是并发写入（同一家庭两个请求同时同步）。
            # 必须回滚并给出可理解的说明，不能让会话带着 needs-rollback 继续跑。
            db.rollback()
            raise WatchlistSyncError('另一个同步操作正在进行，请稍后重试') from None
    # 已在跟踪的同步行：只刷「最近同步时间」，不覆盖用户可能改过的字段（一次 UPDATE）
    if existing:
        tracked = [k[0] for k, row in existing.items() if row.source == src and row.sync_state == SYNC_ACTIVE]
        if tracked:
            db.query(WatchlistItem).filter(
                WatchlistItem.family_id == family_id,
                WatchlistItem.source == src,
                WatchlistItem.sync_state == SYNC_ACTIVE,
                WatchlistItem.symbol.in_(tracked),
            ).update({WatchlistItem.synced_at: stamp}, synchronize_session=False)
    db.commit()
    # 存量自愈：补名模块上线前同步的天天投顾行 name 为空、展示退化为编码。
    # 主同步提交后单独补名回填（本地目录优先，不重复打外网；独立 commit 不牵连主同步）。
    from app.services.watchlist.watchlist_sync_advisor_names import heal_empty_advisor_names_on_apply

    heal_empty_advisor_names_on_apply(db, family_id, src)
    return {
        'provider': provider,
        'source': src,
        'tier': tier,
        'applied': len(candidates),
        'decision': 'ok',
        'current_total': current,
        'limit_total': limit,
    }


def detach(
    db: Session,
    family_id: int,
    provider: str,
    *,
    purge: bool = False,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    """解除同步：默认**只停止跟随**（数据保留），``purge=True`` 才删该来源的行。"""
    src = source_of(provider)
    query = db.query(WatchlistItem).filter(WatchlistItem.family_id == family_id, WatchlistItem.source == src)
    stamp = (now or now_shanghai()).replace(tzinfo=None)
    if purge:
        affected = query.delete(synchronize_session=False)
    else:
        affected = query.update(
            {WatchlistItem.sync_state: SYNC_DETACHED, WatchlistItem.detached_at: stamp},
            synchronize_session=False,
        )
    db.commit()
    return {'provider': provider, 'source': src, 'purged': purge, 'affected': int(affected or 0)}


def fetch_ttfund_follows(user_id: int, db=None) -> List[FollowItem]:
    """调天天基金 ``TTFUND_FAVOR_ZX`` 的自选查询（``zx_query`` 基金 / ``tg_query`` 投顾）。

    上游 skill 网关的入参是**动词**而不是 ``action``（2026-12-23 实测：只给 skill_id
    会报「缺少以下参数之一: zx_query、zx_add、zx_del、zx_groups、tg_query、tg_add、
    tg_del」）。故这里传 ``fields={'zx_query': {}}`` / ``{'tg_query': {}}``。

    ``tg_query`` 只给投顾码不给名称，取回后统一走
    :func:`watchlist_sync_advisor_names.resolve_ttfund_advisor_names` 补名，确保
    预览与落库的 ``FollowItem.name`` 是名称而不是编码。
    """
    from app.services.connectors.registry import get_connector
    from app.services.watchlist.watchlist_sync_advisor_names import resolve_ttfund_advisor_names

    connector = get_connector('ttfund')
    zx = connector.invoke(user_id, 'TTFUND_FAVOR_ZX', 'query', fields={'zx_query': {}})
    tg = connector.invoke(user_id, 'TTFUND_FAVOR_ZX', 'query', fields={'tg_query': {}})
    follows = [*parse_ttfund_zx(zx), *parse_ttfund_tg(tg)]

    missing = [i.code for i in follows if i.asset_type == 'portfolio' and not i.name]
    if not missing:
        return follows
    if db is None:
        from app.core.database import get_db

        with get_db() as session:
            names = resolve_ttfund_advisor_names(session, missing)
    else:
        names = resolve_ttfund_advisor_names(db, missing)
    return [replace(item, name=names[item.code]) if item.code in names else item for item in follows]


def _body_of(payload: Any) -> Dict[str, Any]:
    """从连接器返回里取出上游 ``body``（容错：不同层级的包装都试一遍）。"""
    if not isinstance(payload, dict):
        return {}
    raw = payload.get('raw_result') if isinstance(payload.get('raw_result'), dict) else payload
    body = raw.get('body') if isinstance(raw, dict) else None
    return body if isinstance(body, dict) else raw


def parse_ttfund_zx(payload: Any) -> List[FollowItem]:
    """``zx_query`` → 自选基金（``fcode`` 六位码 / ``shortname``）。

    实测路径：``body.query_result.data.zxActionResponse.zxlist[]``，每项含
    ``fcode`` / ``shortname`` / ``groupid`` / ``setTop`` 等；这里只取代码与名称。
    """
    body = _body_of(payload)
    node = ((body.get('query_result') or {}).get('data') or {}).get('zxActionResponse') or {}
    rows = node.get('zxlist') or []
    items: List[FollowItem] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        code = str(row.get('fcode') or '').strip()
        if not code:
            continue
        items.append(
            FollowItem(
                code=code,
                name=str(row.get('shortname') or ''),
                asset_type='fund',
                market='',
                venue='OTC',
            )
        )
    return items


def parse_ttfund_tg(payload: Any) -> List[FollowItem]:
    """``tg_query`` → 自选**投顾**（上游原生码，如 ``FP14LGN``，即天天 ``TGCODE``）。

    实测路径：``body.tg_query_result.data.tgList[]``，只有 ``fcode`` / ``ordernum`` /
    ``eitTime`` / ``setTop``——**没有名称**，故 ``name`` 默认留空，由
    :func:`fetch_ttfund_follows` 走投顾目录 / 公开接口补齐；若上游某日带了名称字段
    （``name`` / ``shortname`` / ``tgName`` / ``TGNAME``）则直接用，不再补查。
    """
    body = _body_of(payload)
    node = (body.get('tg_query_result') or {}).get('data') or {}
    rows = node.get('tgList') or []
    items: List[FollowItem] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        code = str(row.get('fcode') or '').strip()
        if not code:
            continue
        name = next(
            (str(row[k]).strip() for k in ('name', 'shortname', 'tgName', 'TGNAME') if row.get(k)),
            '',
        )
        items.append(FollowItem(code=code, name=name, asset_type='portfolio', market='', venue=''))
    return items


def _dedupe(items: Sequence[FollowItem]) -> List[FollowItem]:
    """按唯一键去重（首次出现优先）。

    **上游会给重复项**：天天基金 ``zx_query`` 按分组返回，同一只基金可出现在多个分组里
    （2026-12-23 真机 377 条里就撞了 UNIQUE constraint）。批量 INSERT 不像逐条 add 那样
    能忽略冲突，所以必须在写入前按 ``uk_watchlist_family_symbol_market_venue`` 的键去重。
    """
    seen: Set[Tuple[str, str, str]] = set()
    unique: List[FollowItem] = []
    for item in items:
        if item.key in seen:
            continue
        seen.add(item.key)
        unique.append(item)
    return unique


def _fetch(
    fetch: Optional[Fetcher],
    provider: str,
    user_id: Optional[int],
    follow_type: str,
    *,
    db=None,
) -> List[FollowItem]:
    source_of(provider)  # 先校验 provider，避免走到网络才发现拼错
    if fetch is not None:
        return list(fetch(provider, user_id, follow_type))
    if provider == 'qieman':
        if user_id is None:
            raise WatchlistSyncError('缺少用户上下文，无法读取且慢授权')
        return fetch_qieman_follows(user_id, follow_type)
    if provider == 'ttfund':
        if user_id is None:
            raise WatchlistSyncError('请先登录天天基金，再同步自选')
        return fetch_ttfund_follows(user_id, db=db)
    raise WatchlistSyncError(f'{provider} 的自选取数尚未接入')
