# -*- coding: utf-8 -*-
"""组合（子组合）维度的 agent 工具：组合清单 + 按组合算 XIRR。

为什么需要这一层
----------------
用户问「我的组合收益怎么样」时，旧实现只能给**全账户口径**——`get_portfolio_performance`
的入参只有 ``family_id`` / ``include_cash_equivalents``，没有组合维度；模型自己也如实回答
「按自定义子组合拆开算，目前工具做不到」（2026-12-20 真机会话 58d779f5，用户点踩）。

但引擎其实早已存在（组合详情页在用），本模块只做**参数解析与口径转接**，
绝不重写算账：

- 成员口径唯一真源：``portfolio_service.portfolio_position_conditions``（显式指派
  ``positions.portfolio_id`` 优先，未指派时继承账户默认组合）——持仓页与这里同源，
  这正是 D20「组合成员是持仓、不是账户集合」；
- 收益引擎：``performance.calculators.calculate_portfolio_xirr_by_id``（持仓口径现金流，
  见 ``xirr_engine.generate_portfolio_cashflows`` 的长注释）。

为什么把 ``get_portfolio_performance`` 整段搬到这里（而不是在 tools.py 上加参数）
------------------------------------------------------------------------------
``tools.py`` 被 ``scripts/guard_service_size.py`` 冻结（只减不增）。给一个工具加两个
入参 + 解析 + 可见性门控至少 60 行，只能下沉；顺手把同族的 ``list_portfolios``
放在一起，让「组合名从哪来、口径怎么定」只有一个文件可读。

可见性：**只判本组合触碰到的账户**，不因家庭里有无关的私有账户就禁用组合分析
------------------------------------------------------------------------------
``visibility_gate.partial_visibility_payload`` 的口径是「家庭全量 vs 可见集合」，
服务于「区间收益是全家组合」那一类指标。组合不一样：它的定义域就是**本组合的持仓**，
账户里哪怕有一堆看不见的私有账户，只要不在这个组合里，就与该组合的数无关。
所以这里单独判「组合持仓所在的 ledger 集合 − 可见集合」，命中才不给数（D127 同方向：
算不准就不给，但别把能算的也关掉）。
"""

from typing import Callable, List, Optional

from sqlalchemy import or_

from app.domains.portfolios.models import Portfolio
from app.domains.positions.models import Position
from app.services.ai_recognizer.tool_context import server_family_id, server_visible_ids
from app.services.ai_recognizer.tool_session import tool_session
from app.services.ai_recognizer.visibility_gate import PARTIAL_VISIBILITY_HINT
from app.services.performance.calculators import calculate_portfolio_xirr, calculate_portfolio_xirr_by_id
from app.services.portfolio.portfolio_service import portfolio_ledger_ids, portfolio_position_conditions


def _live_portfolios(db, family_id: int) -> List[Portfolio]:
    """本家庭未删除的组合，按 id 升序（顺序稳定，测试与人工核对都按它读）。"""
    return (
        db.query(Portfolio)
        .filter(Portfolio.family_id == family_id, Portfolio.is_deleted.is_(False))
        .order_by(Portfolio.id)
        .all()
    )


def _brief(portfolio: Portfolio) -> dict:
    return {'portfolio_id': portfolio.id, 'name': portfolio.name}


def _portfolio_not_found(reason: str, portfolios: List[Portfolio]) -> dict:
    """解析不到 / 歧义：**返回不可用载荷而不是抛错**。

    抛错会被 ``ToolExecutor`` 当成工具失败、触发「带错误反馈重试一次」，模型多半只会在
    同一批候选里再猜一遍（白付一次决策调用的钱）。这里直接把候选交给它，它能问用户。
    """
    return {
        'available': False,
        'unavailable_reason': reason,
        'candidates': [_brief(p) for p in portfolios],
        'hint': '未确定是哪个组合。请把 candidates 里的组合名念给用户选一个，不要自己猜，'
        '也不要把全部账户的口径说成是某个组合的。',
    }


def _resolve_portfolio(db, family_id: int, params: dict):
    """按 ``portfolio_id`` / ``portfolio``（名称）解析组合；返回 (组合, 错误载荷)。"""
    portfolios = _live_portfolios(db, family_id)
    raw_id = params.get('portfolio_id')
    if raw_id is not None:
        match = next((p for p in portfolios if p.id == int(raw_id)), None)
        if match is None:
            return None, _portfolio_not_found('portfolio_not_found', portfolios)
        return match, None
    raw_name = (params.get('portfolio') or '').strip()
    if not raw_name:
        return None, None
    exact = [p for p in portfolios if p.name == raw_name]
    if len(exact) == 1:
        return exact[0], None
    if len(exact) > 1:  # 正常不会发生（组合名同家庭唯一），防御脏数据
        return None, _portfolio_not_found('portfolio_ambiguous', exact)
    fuzzy = [p for p in portfolios if raw_name.lower() in (p.name or '').lower()]
    if len(fuzzy) == 1:
        return fuzzy[0], None
    return None, _portfolio_not_found('portfolio_ambiguous' if fuzzy else 'portfolio_not_found', fuzzy or portfolios)


def _portfolio_visibility_blocked(db, family_id: int, portfolio: Portfolio, visible_ids) -> Optional[dict]:
    """本组合触碰的账户里有看不见的 ⇒ 不给数（口径说明见模块头）。

    ``visible_ids is None`` = 判定不出主体（MCP / 离线直调）⇒ 不筛，与改造前一致。
    """
    if visible_ids is None:
        return None
    ledger_ids = set(portfolio_ledger_ids(db, family_id, portfolio.id))
    rows = (
        db.query(Position.ledger_id)
        .filter(Position.family_id == family_id, or_(*portfolio_position_conditions(portfolio.id, list(ledger_ids))))
        .all()
    )
    touched = ledger_ids | {row[0] for row in rows if row[0] is not None}
    hidden = touched - set(visible_ids)
    if not hidden:
        return None
    return {
        'available': False,
        'unavailable_reason': 'partial_visibility',
        'hidden_account_count': len(hidden),
        'hint': f'这个组合里有 {len(hidden)} 个你看不见的账户，组合口径不提供这个数。{PARTIAL_VISIBILITY_HINT}',
    }


def _tool_list_portfolios(params: dict) -> dict:
    """列出本家庭的组合（id / 名称 / 描述），组合名的唯一来源。"""
    with tool_session() as db:
        portfolios = _live_portfolios(db, server_family_id(params))
        items = [{'portfolio_id': p.id, 'name': p.name, 'description': p.description or None} for p in portfolios]
    payload = {'items': items, 'count': len(items)}
    if not items:
        payload['hint'] = '用户还没有创建组合。可以按账户或全账户口径分析，别替用户编一个组合名。'
    return payload


def _tool_get_portfolio_performance(params: dict) -> dict:
    """组合年化收益 XIRR：全账户口径，或指定某个组合（持仓口径）。

    三态返回（消费方据此叙述，不要自己补算）：
    - 正常：``scope='family' | 'portfolio'``，数值字段与旧实现逐键一致（只增不改）；
    - 解析不到组合：``available=False`` + ``candidates``（问用户选，不猜）；
    - 本组合碰到不可见账户：``available=False`` + ``unavailable_reason='partial_visibility'``。

    未指定组合时额外下发 ``available_portfolios``：用户有多个组合而问「我的组合」时，
    先让用户选一个，不要把全账户口径说成「你的组合」（旧实现正是在这里误导用户）。
    """
    family_id = server_family_id(params)
    visible_ids = server_visible_ids(params)
    include_cash = bool(params.get('include_cash_equivalents', False))
    with tool_session() as db:
        portfolio, error = _resolve_portfolio(db, family_id, params)
        if error is not None:
            return error
        if portfolio is None:
            data = calculate_portfolio_xirr(
                db,
                family_id=family_id,
                include_cash_equivalents=include_cash,
                visible_ids=visible_ids,
            )
            portfolios = _live_portfolios(db, family_id)
            data.update({'scope': 'family', 'portfolio': None})
            data['available_portfolios'] = [_brief(p) for p in portfolios]
            if portfolios:
                data['hint'] = (
                    '这是全部可见账户汇总的口径。用户有 %d 个组合；若他问的是其中某个组合，'
                    '先念组合名让他选（或调 list_portfolios），再带 portfolio 重查一次。' % len(portfolios)
                )
            return data
        blocked = _portfolio_visibility_blocked(db, family_id, portfolio, visible_ids)
        if blocked is not None:
            return blocked
        data = calculate_portfolio_xirr_by_id(
            db,
            portfolio.id,
            family_id=family_id,
            include_cash_equivalents=include_cash,
        )
    data.update({'scope': 'portfolio', 'portfolio': _brief(portfolio)})
    return data


# ── 工具元数据（模型据此选工具；校验参数也读这里）────────────────────────────
_PORTFOLIO_ID_SCHEMA = {
    'type': 'integer',
    'description': '组合 id（list_portfolios 返回的 portfolio_id）。与 portfolio 二选一，本项优先。',
}
_PORTFOLIO_NAME_SCHEMA = {
    'type': 'string',
    'description': '组合名称（先调 list_portfolios 取准确名字，不要凭记忆写）。与 portfolio_id 二选一。',
}


def install_portfolio_tools(register: Callable[[str, Callable], None], metadata: List[dict]) -> None:
    """把组合域工具接进注册表与元数据（装配顺序见 ``tools_domain``）。"""
    register('list_portfolios', _tool_list_portfolios)
    register('get_portfolio_performance', _tool_get_portfolio_performance)
    metadata.extend(
        [
            {
                'name': 'list_portfolios',
                'description': '列出用户自己创建的投资组合（组合名 / id / 描述）。'
                '问「我有哪几个组合」「我的XX组合」、或需要按组合分析前先调它取准确名称；'
                '**组合名只能来自这里**，不要凭用户记忆或猜测编一个。',
                'parameters': {
                    'type': 'object',
                    'properties': {
                        'family_id': {
                            'type': 'integer',
                            'description': '家庭 id（服务端自动注入，调用方无需提供）',
                        },
                    },
                },
            },
            {
                'name': 'get_portfolio_performance',
                'description': '计算组合的**全期**年化收益率 XIRR（累计投入/当前市值/累计收益）。'
                '问「赚了多少」「年化多少」「总共赚了多少」时使用。**本工具不接受日期区间**，只算全期；'
                '问「近 3 个月 / 近半年 / 今年以来」的区间收益用 get_portfolio_vs_benchmark。'
                '问「有多少资产 / 净资产」用 get_assets_overview。'
                '**按组合分析**：用户说「我的组合」而他有多个组合时，先调 list_portfolios（或读本工具返回的 '
                'available_portfolios）把组合名念给用户选，再带 portfolio / portfolio_id 重查；'
                '不要默认用全账户口径冒充他的某个组合。返回 available=false 时按 unavailable_reason 与 hint '
                '如实告知（候选组合念给用户 / 组合内有不可见账户），不要自己补算或换口径。',
                'parameters': {
                    'type': 'object',
                    'properties': {
                        'family_id': {
                            'type': 'integer',
                            'description': '家庭 id（服务端自动注入，调用方无需提供）',
                        },
                        'include_cash_equivalents': {
                            'type': 'boolean',
                            'description': '是否把现金/货基/逆回购并入分母，默认 false（仅投资类资产）',
                        },
                        'portfolio_id': _PORTFOLIO_ID_SCHEMA,
                        'portfolio': _PORTFOLIO_NAME_SCHEMA,
                    },
                },
            },
        ]
    )


__all__ = ['install_portfolio_tools']
