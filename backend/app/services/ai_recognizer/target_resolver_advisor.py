# -*- coding: utf-8 -*-
"""投顾组合名称 → 代码解析（#3831）：market 域 ``advisor_portfolios`` 只读名录。

为什么单独一个模块
------------------
``target_resolver.py`` 的行数被 ``guard_service_size`` 冻结（只减不增）；
投顾组合的查询规则落在本模块，由 ``target_resolver._RESOLVERS[KIND_ADVISOR]``
注册，主模块只多一行映射，零基线增长。

口径
----
- **只读**：只查 market 域 ``AdvisorPortfolio``（含且慢「远足」``ZH012926``）；
  不写库、不出网、不接触用户账本原文（L1 数据真实性）。
- **唯一才算命中**：多候选由 ``target_resolver._finish`` 判 ``ambiguous`` 交回调用方，不猜。
- **平台不按代码前缀判**（#1392）：``note`` 记录 ``AdvisorPortfolio.platform`` 供留痕。
"""

from __future__ import annotations

from typing import Any, Dict, List

from app.services.ai_recognizer.param_slots import KIND_ADVISOR, MAX_CANDIDATES


def _candidate(code: str, name: str, platform: str) -> Dict[str, Any]:
    item: Dict[str, Any] = {
        'code': str(code or '').strip(),
        'name': str(name or '').strip(),
        'kind': KIND_ADVISOR,
    }
    if platform:
        item['note'] = str(platform).strip()
    return item


def resolve_advisor_slot(db: Any, query: str) -> tuple[List[Dict[str, Any]], str]:
    """投顾组合：代码精确 → 名称精确 → 名称模糊（均只读 market 域名录）。"""
    from app.domains.funds.models import AdvisorPortfolio

    by_code = db.query(AdvisorPortfolio).filter(AdvisorPortfolio.code == query).first()
    if by_code is not None:
        return [_candidate(by_code.code, by_code.name, by_code.platform)], 'code'

    exact = db.query(AdvisorPortfolio).filter(AdvisorPortfolio.name == query).limit(MAX_CANDIDATES).all()
    if exact:
        return [_candidate(row.code, row.name, row.platform) for row in exact], 'name'

    rows = db.query(AdvisorPortfolio).filter(AdvisorPortfolio.name.ilike(f'%{query}%')).limit(MAX_CANDIDATES).all()
    return [_candidate(row.code, row.name, row.platform) for row in rows], 'name'


__all__ = ['resolve_advisor_slot']
