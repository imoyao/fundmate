# -*- coding: utf-8 -*-
"""标的解析层：把「用户说的名字」换成「工具要的代码」，一处实现、三处复用。

谁在用
------
1. ``param_slots``（工具执行前规范化）：模型给了名称时自动换码；
2. ``tools_resolve``（常驻工具 ``resolve_target``）：模型自己决定先解析；
3. ``GET /api/agent/targets/``（能力卡搜索框，P2）。

口径
----
- **只读**：不写库、不调用上游、不消耗外部额度。
- **唯一才算命中**：多个候选一律 ``ambiguous`` 交回调用方（A/C 份额费率与净值不同，
  取第一个就是把「易方达蓝筹 C」当成 A 回答）。
- **两跳**：``fund`` 槽收到人名时，先按基金经理解析，再取其管理的基金作为候选
  （``via='manager'``）——这是「张坤管理过哪些基金」这类提问的唯一入口；
  ``manager`` 槽收到基金名/代码时反向返回该基金历任经理。
- **上下文优先**：调用方给了 ``ctx={'held_symbols','watch_symbols'}`` 时，
  候选与持仓/自交集的唯一项直接升为 ``unique``（``via='held'|'watch'``）。

为什么基金搜索复用 ``FundService.search_funds``
-----------------------------------------------
它已经是代码/名称/拼音三路模糊检索的唯一实现（``/api/funds/search/`` 在用），
自带 ``limit(20)`` 与 ``external_gate`` 开关——本层传 ``external_gate=lambda: False``
即可「只查本地库」，既不打 3MB 的 akshare 兜底，也不另写一份 SQL 匹配规则。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from app.services.ai_recognizer.param_slots import (
    KIND_ADVISOR,
    KIND_FUND,
    KIND_INDEX,
    KIND_MANAGER,
    KIND_STOCK,
    MAX_CANDIDATES,
)

STATUS_EXACT = 'exact'
STATUS_UNIQUE = 'unique'
STATUS_AMBIGUOUS = 'ambiguous'
STATUS_NONE = 'none'


@dataclass(frozen=True)
class Resolution:
    """一次解析的结论。``candidates`` 最多 ``MAX_CANDIDATES`` 条。"""

    kind: str
    query: str
    status: str
    candidates: List[Dict[str, Any]] = field(default_factory=list)
    via: Optional[str] = None


def _candidate(code: str, name: str, kind: str = '', note: str = '') -> Dict[str, Any]:
    item: Dict[str, Any] = {'code': str(code or '').strip(), 'name': str(name or '').strip(), 'kind': kind or 'fund'}
    if note:
        item['note'] = note
    return item


def _dedupe(candidates: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """按 code 去重保序（同一只基金可能同时被名称与拼音命中）。"""
    seen: set = set()
    out: List[Dict[str, Any]] = []
    for item in candidates:
        code = item.get('code')
        if not code or code in seen:
            continue
        seen.add(code)
        out.append(item)
    return out


def _from_context(candidates: List[Dict[str, Any]], ctx: Optional[dict]) -> Optional[str]:
    """候选与持仓/自选交集的唯一项 → 返回来源标记；否则 None（不猜）。"""
    if not ctx or len(candidates) < 2:
        return None
    codes = {item['code'] for item in candidates}
    hits = {
        'held': codes & set(ctx.get('held_symbols') or ()),
        'watch': codes & set(ctx.get('watch_symbols') or ()),
    }
    for source, matched in hits.items():
        if len(matched) == 1:
            return source
    return None


def _finish(kind: str, query: str, candidates: List[Dict[str, Any]], via: str, ctx: Optional[dict]) -> Resolution:
    """统一收口：去重、截断、判状态（唯一才算命中，上下文唯一优先）。"""
    unique = _dedupe(candidates)[:MAX_CANDIDATES]
    if not unique:
        return Resolution(kind=kind, query=query, status=STATUS_NONE)
    if len(unique) == 1:
        same = str(unique[0]['code']).strip().lower() == query.strip().lower()
        return Resolution(kind, query, STATUS_EXACT if same else STATUS_UNIQUE, unique, via)
    source = _from_context(unique, ctx)
    if source:
        picked = next(item for item in unique if item['code'] in set(ctx.get(source + '_symbols') or ()))
        return Resolution(kind, query, STATUS_UNIQUE, [picked], source)
    return Resolution(kind, query, STATUS_AMBIGUOUS, unique, via)


def _fund_by_manager(db: Any, query: str) -> List[Dict[str, Any]]:
    """两跳：人名 → 该经理管理的基金。多个同名经理时返回空（不猜是哪一位）。"""
    from app.domains.funds.models import Manager

    managers = db.query(Manager).filter(Manager.name == query).limit(3).all()
    if len(managers) != 1:
        return []
    return [_candidate(f.fund_code, f.name, KIND_FUND) for f in list(managers[0].funds or [])[:MAX_CANDIDATES]]


def _resolve_fund(db: Any, query: str) -> tuple:
    """基金：代码 → 名称 → 拼音（复用 FundService）→ 经理两跳。"""
    from app.domains.funds.models import Fund

    by_code = db.query(Fund).filter(Fund.fund_code == query).first()
    if by_code is not None:
        return [_candidate(by_code.fund_code, by_code.name, KIND_FUND)], 'code'

    from app.services.fund.fund_service import FundService

    rows = FundService.search_funds(db, query, external_gate=lambda: False) or []
    candidates = [_candidate(row.get('code'), row.get('name'), KIND_FUND) for row in rows]
    if candidates:
        return candidates, 'name'

    managed = _fund_by_manager(db, query)
    if managed:
        return managed, 'manager'
    return [], 'name'


def _resolve_manager(db: Any, query: str) -> tuple:
    """经理：先基金反查（给基金名/代码时返回其历任经理），再按姓名/代码查名录。"""
    from app.domains.funds.models import Fund, Manager

    fund = db.query(Fund).filter(Fund.fund_code == query).first()
    if fund is None:
        fund = db.query(Fund).filter(Fund.name == query).first()
    if fund is not None:
        return [_candidate(m.mgr_code, m.name, KIND_MANAGER) for m in list(fund.managers or [])], 'fund'

    by_code = db.query(Manager).filter(Manager.mgr_code == query).first()
    if by_code is not None:
        return [_candidate(by_code.mgr_code, by_code.name, KIND_MANAGER)], 'code'
    rows = db.query(Manager).filter(Manager.name == query).limit(MAX_CANDIDATES).all()
    via = 'name'
    if not rows:
        rows = db.query(Manager).filter(Manager.name.ilike(f'%{query}%')).limit(MAX_CANDIDATES).all()
    return [_candidate(m.mgr_code, m.name, KIND_MANAGER) for m in rows], via


def _resolve_index(db: Any, query: str) -> tuple:
    """指数：名录名称/代码 + ETF 全称（channel_links.index_etf 反查跟踪指数）。"""
    from app.domains.funds.models import ChannelLink
    from app.domains.indices.models import IndexCatalog

    by_code = db.query(IndexCatalog).filter(IndexCatalog.index_code == query).first()
    if by_code is not None:
        return [_candidate(by_code.index_code, by_code.name, KIND_INDEX)], 'code'
    rows = db.query(IndexCatalog).filter(IndexCatalog.name.ilike(f'%{query}%')).limit(MAX_CANDIDATES).all()
    candidates = [_candidate(row.index_code, row.name, KIND_INDEX) for row in rows]
    if candidates:
        return candidates, 'name'
    links = (
        db.query(ChannelLink)
        .filter(ChannelLink.link_type == 'index_etf')
        .filter(ChannelLink.to_name.ilike(f'%{query}%'))
        .limit(MAX_CANDIDATES)
        .all()
    )
    return [_candidate(link.from_symbol, link.to_name, KIND_INDEX) for link in links], 'etf_name'


def _resolve_stock(db: Any, query: str) -> tuple:
    """证券：代码精确优先，其次名称模糊（与基金共用 6 位数字空间，故不混查）。"""
    from app.domains.securities.models import Security

    by_symbol = db.query(Security).filter(Security.symbol == query).first()
    if by_symbol is not None:
        return [_candidate(by_symbol.symbol, by_symbol.name, KIND_STOCK)], 'code'
    rows = db.query(Security).filter(Security.name.ilike(f'%{query}%')).limit(MAX_CANDIDATES).all()
    return [_candidate(row.symbol, row.name, KIND_STOCK) for row in rows], 'name'


def _resolve_advisor(db: Any, query: str) -> tuple:
    """投顾组合：复用独立模块（本文件行数被 guard_service_size 冻结）。"""
    from app.services.ai_recognizer.target_resolver_advisor import resolve_advisor_slot

    return resolve_advisor_slot(db, query)


_RESOLVERS = {
    KIND_FUND: _resolve_fund,
    KIND_MANAGER: _resolve_manager,
    KIND_INDEX: _resolve_index,
    KIND_STOCK: _resolve_stock,
    KIND_ADVISOR: _resolve_advisor,
}


def resolve_slot(kind: str, query: str, *, db: Any = None, ctx: Optional[dict] = None) -> Resolution:
    """解析一个槽位的取值。

    Args:
        kind: ``param_slots.PARAM_SLOTS`` 里的种类（fund/manager/index/stock/advisor）。
        query: 用户或模型给的原话（名称、拼音、代码均可）。
        db: 已有会话（执行层传入）；None 时自开只读会话。
        ctx: 可选上下文 ``{'held_symbols': set, 'watch_symbols': set}``。
    """
    text = str(query or '').strip()
    if not text:
        return Resolution(kind=kind, query='', status=STATUS_NONE)
    resolver = _RESOLVERS.get(kind)
    if resolver is None:  # 未知种类：本地无权威名录，交回调用方
        return Resolution(kind=kind, query=text, status=STATUS_NONE)
    if db is None:
        from app.core import database

        # market 域会话：基金/经理/指数/证券名录都在 market 库（双库模式下应用库读不到）。
        with database.market_session() as session:
            candidates, via = resolver(session, text)
            return _finish(kind, text, candidates, via, ctx)
    candidates, via = resolver(db, text)
    return _finish(kind, text, candidates, via, ctx)


__all__ = ['Resolution', 'resolve_slot']
