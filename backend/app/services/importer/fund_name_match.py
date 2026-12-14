# -*- coding: utf-8 -*-
"""导入侧：按名称批量反查基金代码（N+1 治理）。

WHY
---
理财通 / 支付宝等账单导出没有基金代码，只能靠产品名反查。旧实现
`ParsingMixin._match_fund_by_name` 对**每条**无代码记录单独跑一轮查询：
持仓 symbol 全表 + 自选 symbol 全表 + 全库 ilike（3 条 SQL），且逐条 `@show_time`
打印。理财通实测 21 次调用 ≈ 0.7s，行数一多就撞穿 axios 10s 超时——预览页
直接报 `timeout of 10000ms exceeded`（截图 #3611）。旧代码的 `match_cache`
只挡住同名重复行，账单里基金名各不相同，缓存几乎不命中。

本模块把匹配收敛成**固定 3 条 SQL，与记录数 / 名称数无关**：
1. 持仓 symbol 集合（user 域，一次全表）；
2. 自选 symbol 集合（user 域，一次全表）；
3. 候选基金 `(code, name)`（market 域，用 `or_(ilike...)` 一次取回所有名称的候选）。

三级优先级与相似度算法与逐条版**逐字等价**，由两个回归网锁定：
- `tests/services/importer/test_cross_domain_fund_match.py`（#1605 零 join + 行为口径）；
- `tests/services/importer/test_fund_name_match_batch.py`（本卡：SQL 次数与批量等价）。

跨域约束（#1605）：Fund 属 market 域，Position / WatchlistItem 属 user 域，双库
不在同一库 —— 查询仍走「两步法」：先取 user 域 symbol 集合，再回 market 域用
`in_` / `ilike` 查。本模块三条语句各自只碰一个域，不产生跨库 join。
"""

import re
from typing import Dict, List, Optional, Sequence, Set, Tuple

from sqlalchemy import or_

from app.domains.funds.models import Fund
from app.domains.positions.models import Position
from app.domains.watchlist.models import WatchlistItem

#: 相似度算法沿用逐条版（仅长度差），SequenceMatcher 会改变既有导入结果，不动。
Scored = List[Tuple[int, str]]


def clean_fund_name(name: str) -> str:
    """基金名归一化：去噪词 / 全角括号归一 / 去所有空白。口径与 ParsingMixin 原私有方法一致。"""
    for word in ('LOF', 'ETF', '联接', '发起', '指数'):
        name = name.replace(word, '')
    name = name.replace('（', '(').replace('）', ')')
    return re.sub(r'\s+', '', name)


def _matches(name: str, needle: str) -> bool:
    """Python 侧复刻 SQL `ilike('%needle%')` 语义：大小写不敏感的子串命中。

    基金名里不含 `%` / `_`，故此处普通子串判定与 SQL 通配符等价（原实现口径）。
    """
    return needle.lower() in name.lower()


def _first_in(symbols: Set[str], candidates: Sequence[Tuple[str, str]], needle: str) -> Optional[str]:
    """在候选里按原表顺序取第一个「code ∈ symbols 且名称命中 needle」的代码。"""
    if not symbols:
        return None
    return next((code for code, name in candidates if code in symbols and name and _matches(name, needle)), None)


def match_funds_by_names(db, fund_names: Sequence[str]) -> Dict[str, Optional[str]]:
    """一次性把多个基金名匹配成代码。

    Args:
        db: 路由会话（`_RoutingSessionMaker`），按表把查询发往 market / user 引擎。
        fund_names: 待匹配的产品名（可含重复，内部去重保序）。

    Returns:
        `{原始名称: 基金代码 或 None}`。None 表示三级都没命中 / 多个最佳并列放弃。
    """
    unique_names = list(dict.fromkeys(n for n in fund_names if n))
    if not unique_names:
        return {}

    # 清洗后可能为空串（纯噪词名），此时 pattern='%%' 全命中——与原实现一致。
    cleaned = [(name, clean_fund_name(name)) for name in unique_names]
    patterns = [f'%{c}%' for _, c in cleaned]

    # 1 + 2. user 域 symbol 集合各取一次（旧实现是每条名称各取一次全表）
    holding: Set[str] = {s for (s,) in db.query(Position.symbol).filter(Position.symbol.isnot(None)).all()}
    watchlist: Set[str] = {s for (s,) in db.query(WatchlistItem.symbol).filter(WatchlistItem.symbol.isnot(None)).all()}

    # 3. market 域：一次 or_ 查回所有名称的候选（旧实现每条名称单独 limit(10)）
    candidates: List[Tuple[str, str]] = (
        db.query(Fund.fund_code, Fund.name).filter(or_(*[Fund.name.ilike(p) for p in patterns])).all()
    )

    result: Dict[str, Optional[str]] = {}
    for name, clean_input in cleaned:
        # 1. 持仓优先
        matched = _first_in(holding, candidates, clean_input)
        # 2. 自选
        if not matched:
            matched = _first_in(watchlist, candidates, clean_input)
        # 3. 全库：like 命中的前 10 条（候选已按原表顺序）按长度差选最佳
        if not matched:
            scored: Scored = []
            for code, raw_name in candidates:
                if raw_name and _matches(raw_name, clean_input):
                    scored.append((abs(len(clean_input) - len(clean_fund_name(raw_name))), code))
                if len(scored) == 10:
                    break
            if scored:
                scored.sort(key=lambda x: x[0])
                # 多个最佳匹配并列（长度差相同）→ 放弃自动匹配，口径不变。
                if not (len(scored) > 1 and scored[0][0] == scored[1][0]):
                    matched = scored[0][1]

        result[name] = matched

    return result
