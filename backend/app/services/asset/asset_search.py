# -*- coding: utf-8 -*-
"""资产统一聚合搜索（#1286）。

设计要点（决策留档见 issue #1286 2026-09-08 评论）：
- 前端全局搜索唯一后端入口 `GET /api/search/assets/`，六类源扇出：
  场内证券 / 场外基金 / 指数名录 / 投顾组合 / 基金经理 / 银行理财（用户已录入产品，#931）。
- Provider 注册表模式：新增品种 = 在 SEARCH_PROVIDERS 注册一个函数即可，
  响应信封与前端消费方零改动（未来「组合购买」记账录入复用同一端点）。
- 单源失败不阻断整体（Partial failure 容忍，与 useAssetSearch 既有语义一致）。
- 基金源是唯一带外部兜底（akshare）的源：兜底准入受 #2218 条件跳过约束——
  其它本地源已有命中即不打外部（见 _search_funds / _other_local_providers_hit）。
- 统一信封 {code, name, asset_type, market, venue, extra}：
  - code 即 watchlist.symbol 的取值（经理 MGR_ 前缀、组合平台原生码）；market/venue 为 '' 表示无市场实体（经理/组合，SQLite UNIQUE 空串约定）；
  - extra 为品种差异化展示字段（#1285 消费），可选。
"""

from typing import Callable, Dict, List

from loguru import logger
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core.constants import MANAGER_SYMBOL_PREFIX
from app.services.bank.bank_wealth_catalog import search_catalog_provider
from app.services.bank.bank_wealth_search import search_bank_wealth
from app.services.common.api import is_manager_symbol, manager_symbol
from app.services.importer.name_alias import search_alias_provider
from app.services.index.index_search import search_indices as _search_indices

# 单源返回条数上限（避免单源刷屏淹没其他品种）
_PER_PROVIDER_LIMIT = 10


def _search_securities(db: Session, q: str) -> List[Dict]:
    """场内证券（股票/ETF/可转债/美股/港股等，securities 表）。"""
    from app.core.symbol_utils import get_normalizer
    from app.domains.securities.models import Security

    normalizer = get_normalizer()
    normalized_q, _, _ = normalizer.normalize(q)
    conditions = []
    if normalized_q:
        conditions.append(Security.symbol == normalized_q)
    conditions.append(Security.symbol.ilike(f'%{q}%'))
    conditions.append(Security.name.ilike(f'%{q}%'))
    rows = db.query(Security).filter(or_(*conditions)).limit(_PER_PROVIDER_LIMIT).all()
    return [
        {
            'code': s.symbol,
            'name': s.name,
            'asset_type': s.type,
            'market': s.market,
            'venue': 'EXCHANGE',
        }
        for s in rows
    ]


def _search_funds(db: Session, q: str) -> List[Dict]:
    """场外基金（funds 表，FundService 内含 akshare 外部兜底）。

    外部兜底带准入判定（#2218）：只有「本地 funds 零命中 **且** 其它本地源也全空」才打
    3MB/14s 的 akshare fund_name_em；用户搜的是股票 / 指数 / 组合 / 经理时其它本地源必先命中，直接跳过外部源。
    """
    from app.services.fund.fund_service import FundService

    rows = FundService.search_funds(
        db,
        q,
        # 延迟求值：search_funds 仅在本地零命中、即将打外部源时才调用本回调，
        # 本地命中路径零额外开销（判据实现见 _other_local_providers_hit）。
        external_gate=lambda: not _other_local_providers_hit(db, q),
    )
    return [
        {
            'code': r.get('code') or r.get('fund_code'),
            'name': r.get('name'),
            'asset_type': 'fund',
            'market': 'CN_A',
            'venue': 'OTC',
        }
        for r in rows[:_PER_PROVIDER_LIMIT]
        if r.get('code') or r.get('fund_code')
    ]


def _search_advisor_portfolios(db: Session, q: str) -> List[Dict]:
    """投顾组合（advisor_portfolios 表，#1167）。平台原生码（tgcode/ZHxxxx）直接作为 code。"""
    from app.domains.funds.models import AdvisorPortfolio

    rows = (
        db.query(AdvisorPortfolio)
        .filter(
            AdvisorPortfolio.is_active.is_(True),
            or_(AdvisorPortfolio.code.ilike(f'%{q}%'), AdvisorPortfolio.name.ilike(f'%{q}%')),
        )
        .limit(_PER_PROVIDER_LIMIT)
        .all()
    )
    return [
        {
            'code': p.code,
            'name': p.name,
            'asset_type': 'portfolio',
            'market': '',
            'venue': '',
            'extra': {'platform': p.platform, 'risk_level': p.risk_level, 'host': p.host},
        }
        for p in rows
    ]


def _search_managers(db: Session, q: str) -> List[Dict]:
    """基金经理（managers 表）。code 带 MGR_ 前缀（#1286 约定；判 / 剥 / 拼走 common.manager_symbol）。"""
    from app.domains.funds.models import FundCompany, Manager

    # 支持按带前缀码搜索（#1491 评审）：先剥前缀再匹配 mgr_code（剥除走 is_manager_symbol /
    # manager_symbol，不手写 MGR_ 字面量），否则用户粘贴 'MGR_xxx' 永远搜不到。
    mgr_code_q = manager_symbol(q)[len(MANAGER_SYMBOL_PREFIX) :] if is_manager_symbol(q) else q
    rows = (
        db.query(Manager)
        .filter(or_(Manager.mgr_code.ilike(f'%{mgr_code_q}%'), Manager.name.ilike(f'%{q}%')))
        .limit(_PER_PROVIDER_LIMIT)
        .all()
    )
    # Manager 无 company relationship（仅 company_id 列），公司名走一次批量两步查询
    company_ids = {m.company_id for m in rows if m.company_id}
    company_map = {}
    if company_ids:
        company_map = {c.id: c.name for c in db.query(FundCompany).filter(FundCompany.id.in_(company_ids)).all()}
    return [
        {
            'code': manager_symbol(m.mgr_code),
            'name': m.name,
            'asset_type': 'manager',
            'market': '',
            'venue': '',
            'extra': {'company': company_map.get(m.company_id)},
        }
        for m in rows
    ]


# 除 funds 外的六类**本地**源（#2218）：均为本地表查询，供外部兜底的有条件跳过判定复用
# name_alias（#3643 补码记忆层）也算本地源：别名命中就不该再打外部兜底
_OTHER_LOCAL_PROVIDERS: List[Callable[[Session, str], List[Dict]]] = [
    _search_securities,
    _search_indices,
    _search_advisor_portfolios,
    _search_managers,
    search_bank_wealth,
    search_alias_provider,
]


def _other_local_providers_hit(db: Session, q: str) -> bool:
    """其它五类本地源是否已有命中（#2218「有条件跳过外部兜底」的判据）。

    直接复用 Provider 本体，而非另写一份等价快查：判据与实际返回若分两处实现必然漂移。
    仅在本地 funds 零命中时才被求值（search_funds 的 external_gate 延迟求值），命中即短路；
    每次最多 6 条带 limit 的本地查询，代价可忽略——对比它拦掉的 3MB / 14s akshare 全量拉取。

    单源异常**按未命中处理**：预检失败宁可多打一次外部源，也不能把真正的基金名检索拦在门外。
    """
    for provider in _OTHER_LOCAL_PROVIDERS:
        try:
            if provider(db, q):
                return True
        except Exception as e:  # 预检失败不阻断兜底准入（保守放行）
            logger.warning(f'外部兜底预检源 {provider.__name__} 失败（按未命中处理）: {e}')
    return False


SEARCH_PROVIDERS: List[Callable[[Session, str], List[Dict]]] = [
    _search_securities,
    _search_funds,
    _search_indices,
    _search_advisor_portfolios,
    _search_managers,
    search_bank_wealth,
    # 全市场理财目录（金牛 MCP，外部源 #3407）：本地方案搜不到的首次录入产品靠它
    search_catalog_provider,
    # 产品名称别名（#3643 补码记忆层）：历史导入确认过的映射，抽屉搜索直出「历史匹配」
    search_alias_provider,
]


def search_assets_aggregate(db: Session, q: str, page: int = 1) -> List[Dict]:
    """聚合搜索入口：扇出全部 Provider，单源失败仅记日志不阻断（#3817：`page` 只切指数源）。"""
    results: List[Dict] = []
    for provider in SEARCH_PROVIDERS:
        try:
            if provider is _search_indices:
                results.extend(provider(db, q, page))
            else:
                results.extend(provider(db, q))
        except Exception as e:  # noqa: BLE001 单源失败不阻断其他品种搜索
            logger.warning(f'聚合搜索源 {provider.__name__} 失败: {e}')
    return results
