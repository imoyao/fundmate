# -*- coding: utf-8 -*-
"""在管基金两两相关性（「在管基金同质性」）的口径与份额去重。

## 与「持仓相关性」的关系

两者都是**本地自算的净值日收益 Pearson 相关系数**，只是样本池不同：
- 本块：经理名下在管 + 曾管基金（最多 20 只），共同交易日阈值 250；
- 投资复盘「持仓相关性」：用户持仓基金，共同交易日阈值 60。

## 为什么必须排除同基金不同份额（A/C 等）

同一只基金的 A/C 份额共享同一投资组合，日收益只差销售服务费计提，
相关系数天然接近 1。把它当成「两只产品高度同质」是**份额结构事实**，
不是投资结论。实库马牧青名下 004683/016352（建信高端医疗股票 A/C）
与 008923/008924（建信医疗健康行业股票 A/C）正是截图里的 0.94 与「—」。

识别口径：基金简称剥离结尾份额类别后缀（单个大写字母 + 可选「类/份额」），
同公司 + 同基础名 + **至少两个不同份额字母**才视为同一只基金；
只保留一只代表（优先 A 类，其次净值点数多者，再次代码升序），
并在 `share_class_groups` 如实披露排除项。

`basis` 与展示名随响应下发，前端不再显示裸 6 位代码。
"""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import date
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from sqlalchemy.orm import Session

from app.domains.funds.models import Fund
from app.services.manager.manager_returns import (
    MIN_SAMPLE_DAYS,
    build_return_series,
    correlation_matrix,
)

#: 结尾份额类别后缀：前面不是 ASCII 字母/数字，避免把 ETF / LOF / FOF / MOM 的尾字母切掉。
_SHARE_SUFFIX_RE = re.compile(r'(?<![A-Za-z0-9])\s*[（(]?\s*([A-Z])\s*(?:类|份额)?\s*[）)]?\s*$')

#: 与 `manager_deep_analysis.MAX_CORR_FUNDS` 同值；由调用方传入，避免循环导入。
DEFAULT_MAX_CORR_FUNDS = 20

CORR_BASIS = (
    '近 1 年累计净值日收益两两 Pearson 相关；同一基金不同份额（A/C 等）不互相比对；'
    '共同交易日 < 250 标「样本不足」但数值照给'
)


def parse_share_class(name: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
    """`(基础名, 份额字母)`；没有可识别的份额后缀时返回 `(None, None)`。"""
    if not name:
        return None, None
    match = _SHARE_SUFFIX_RE.search(name.strip())
    if not match:
        return None, None
    base = name.strip()[: match.start()].strip()
    return (base or None), match.group(1)


def dedup_share_classes(
    db: Session,
    fund_codes: Sequence[str],
    nav_points_count: Dict[str, int],
) -> Tuple[List[str], List[Dict[str, Any]], Dict[str, str]]:
    """排除同基金 A/C 份额，返回 `(代表代码列表, 排除分组, 代码→名称)`。"""
    unique_codes = sorted(set(fund_codes))
    if not unique_codes:
        return [], [], {}
    rows = db.query(Fund.fund_code, Fund.name, Fund.company_id).filter(Fund.fund_code.in_(unique_codes)).all()
    names = {code: (name or code) for code, name, _company in rows}
    company_of = {code: company for code, _name, company in rows}

    groups: Dict[Tuple[Optional[int], str], List[Tuple[str, str]]] = defaultdict(list)
    for code in unique_codes:
        base, share = parse_share_class(names.get(code))
        if base and share:
            groups[(company_of.get(code), base)].append((code, share))

    excluded: List[Dict[str, Any]] = []
    dropped: set[str] = set()
    for (company, base), members in sorted(groups.items(), key=lambda item: (item[0][1], item[0][0] or 0)):
        # 至少两个不同份额字母才算同基金多份额；单个 A 不构成排除证据
        if len({share for _code, share in members}) < 2:
            continue
        ordered = sorted(
            members,
            key=lambda item: (
                item[1] != 'A',
                -nav_points_count.get(item[0], 0),
                item[0],
            ),
        )
        kept, kept_share = ordered[0]
        excluded_codes = [c for c, _s in ordered[1:]]
        dropped.update(excluded_codes)
        excluded.append(
            {
                'base_name': base,
                'kept_code': kept,
                'kept_share': kept_share,
                'excluded_codes': excluded_codes,
                'company_id': company,
            }
        )
    return [c for c in unique_codes if c not in dropped], excluded, names


def build_correlation_block(
    db: Session,
    fund_codes: Sequence[str],
    since: date,
    *,
    load_nav_points: Callable[[Session, str, date], List[Tuple[date, Any]]],
    max_funds: int = DEFAULT_MAX_CORR_FUNDS,
    today: Optional[date] = None,
) -> Dict[str, Any]:
    """组装经理页「在管基金同质性」块（含名称、份额去重披露）。"""
    candidates = list(fund_codes)[:max_funds]
    series: Dict[str, Dict[date, float]] = {}
    nav_counts: Dict[str, int] = {}
    for code in candidates:
        points = load_nav_points(db, code, since)
        nav_counts[code] = len(points)
        if len(points) >= 2:
            series[code] = build_return_series(points).series

    kept_codes, share_groups, names = dedup_share_classes(db, list(series.keys()), nav_counts)
    if len(kept_codes) < 2:
        return {
            'available': False,
            'reason': '可算净值的在管基金不足 2 只（同基金 A/C 份额不互相比对）',
            'funds': [{'code': c, 'name': names.get(c, c)} for c in series if c in kept_codes],
            'share_class_groups': share_groups,
            'basis': CORR_BASIS,
        }

    matrix = correlation_matrix({c: series[c] for c in kept_codes})
    return {
        'available': True,
        'window': {'start': since.isoformat(), 'end': (today or date.today()).isoformat()},
        'codes': matrix.codes,
        'funds': [{'code': c, 'name': names.get(c, c)} for c in matrix.codes],
        'pairs': [
            {
                'a': p.a,
                'b': p.b,
                'corr': None if p.corr is None else round(p.corr, 4),
                'days': p.days,
                'sample_short': p.sample_short,
            }
            for p in matrix.pairs
        ],
        'insufficient': matrix.insufficient,
        'min_sample_days': MIN_SAMPLE_DAYS,
        'truncated_funds': max(0, len(fund_codes) - max_funds),
        'share_class_groups': share_groups,
        'basis': CORR_BASIS,
    }


__all__ = [
    'CORR_BASIS',
    'DEFAULT_MAX_CORR_FUNDS',
    'build_correlation_block',
    'dedup_share_classes',
    'parse_share_class',
]
