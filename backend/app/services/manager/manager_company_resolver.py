# -*- coding: utf-8 -*-
"""历任基金 → 基金公司归属解析（#4197）。

F10 表 B 的 9 列里**没有公司列**，而「职业生涯按公司分段」必须有它。解析顺序：

1. **``funds.company_id`` 本地准值**（仅 12% 的基金有值，但一旦有就是权威）；
2. **基金名称前缀匹配 ``fund_companies.name``**——去掉「基金 / 基金管理 / 资产管理」
   等后缀后的简称作为前缀（如「易方达基金」→「易方达」），最长前缀命中者胜出；
   这样连**未入本地 funds 的新份额码 / ETF** 也能归属（实测表 B 约 1/3 属此类）；
3. 都不中 → ``unknown``，**留 NULL 不猜**（宁可让该段缺席，也不把基金挂错公司）。

实测（10 只热基金表 B，200 行）：规则 1+2 覆盖 133/200；其余多为名称与公司简称
对不上的情况（如 QDII 联接、ETF），交由后续数据源（F10 管理人缓存 / 人工确认）补。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.domains.funds.models import Fund, FundCompany

_SUFFIXES = ('基金管理', '资产管理', '基金', '资产', '管理')


@dataclass(frozen=True)
class CompanyRef:
    company_id: Optional[int]
    company_name: Optional[str]
    source: str  # funds_company_id / name_match / unknown


def _short_prefix(name: str) -> str:
    """公司名 → 用于前缀匹配的简称（去尾部通用词；至少保留 2 字）。"""
    text = (name or '').strip()
    changed = True
    while changed:
        changed = False
        for suffix in _SUFFIXES:
            if text.endswith(suffix) and len(text) - len(suffix) >= 2:
                text = text[: -len(suffix)]
                changed = True
                break
    return text


class CompanyResolver:
    """批量解析上下文：一次加载公司名录 + 已归属基金，随后逐行 O(log n) 命中。"""

    def __init__(self, db: Session):
        self.db = db
        self._companies: Dict[int, str] = {}
        self._name_to_id: Dict[str, int] = {}
        self._prefixes: List[Tuple[str, int, str]] = []
        self._fund_company: Dict[str, int] = {}
        self._load()

    def _load(self) -> None:
        rows = self.db.query(FundCompany.id, FundCompany.name, FundCompany.full_name).all()
        prefixes: List[Tuple[str, int, str]] = []
        for cid, name, full_name in rows:
            display = (name or full_name or '').strip()
            if not display:
                continue
            self._companies[cid] = display
            for alias in {display, (name or '').strip(), (full_name or '').strip()}:
                if alias:
                    self._name_to_id.setdefault(alias, cid)
            candidates = {display, full_name or ''}
            for raw in candidates:
                prefix = _short_prefix(raw)
                if len(prefix) >= 2:
                    prefixes.append((prefix, cid, display))
        # 最长前缀优先；同长度按公司 id 稳定排序
        prefixes.sort(key=lambda item: (-len(item[0]), item[1]))
        self._prefixes = prefixes

        for code, company_id in (
            self.db.query(Fund.fund_code, Fund.company_id).filter(Fund.company_id.isnot(None)).all()
        ):
            if code and company_id in self._companies:
                self._fund_company[str(code)] = int(company_id)

    def by_id(self, company_id: Optional[int]) -> Optional[str]:
        return self._companies.get(company_id) if company_id else None

    def name_to_id(self) -> Dict[str, int]:
        """公司简称 / 全称 → id 的只读映射（写入器定位 source_company_id 用）。"""
        return dict(self._name_to_id)

    def by_name(self, name: Optional[str]) -> Optional[int]:
        """公司名（简称或全称）→ id；匹配不上返回 None。"""
        target = (name or '').strip()
        if not target:
            return None
        exact = self._name_to_id.get(target)
        if exact is not None:
            return exact
        # 全称 / 带后缀的变体：按去后缀简称比对
        short_target = _short_prefix(target)
        for prefix, cid, _display in self._prefixes:
            if prefix == short_target:
                return cid
        return None

    def resolve(self, fund_code: Optional[str], fund_name: Optional[str]) -> CompanyRef:
        code = (fund_code or '').strip()
        cid = self._fund_company.get(code)
        if cid is not None:
            return CompanyRef(cid, self._companies.get(cid), 'funds_company_id')
        name = (fund_name or '').strip()
        if name:
            for prefix, cid, display in self._prefixes:
                if name.startswith(prefix):
                    return CompanyRef(cid, display, 'name_match')
        return CompanyRef(None, None, 'unknown')


def resolve_history_companies(db: Session, rows: List[dict]) -> List[CompanyRef]:
    """便捷入口：按 ``fund_code`` / ``fund_name`` 逐行解析（一次建索引）。"""
    resolver = CompanyResolver(db)
    return [resolver.resolve(r.get('fund_code'), r.get('fund_name')) for r in rows]


__all__ = ['CompanyRef', 'CompanyResolver', 'resolve_history_companies']
