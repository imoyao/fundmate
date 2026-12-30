# -*- coding: utf-8 -*-
"""指数名称别名与消歧（#3802）。

## 解决什么

`index_catalog` 只存指数**正式名称**（如 `931151 光伏产业`），而用户口径常带后缀
或常用叫法（「光伏产业指数」「A500」）。Agent 入参规范化（#3801）在把模糊指数名
改写为显式代码前，需要一个**唯一判据**；本模块提供独立别名表 `index_aliases`
与解析入口 `resolve_index`。

## 消歧顺序（卡面拍板，不可调换）

1. `canonical`：名录正式名称精确命中；
2. `curated`：人工整理的常用叫法精确命中；
3. `derived`：由正式名称机械派生（加 / 去「指数」后缀）精确命中；
4. 前缀**唯一**候选（如只输入正式名前半段）。

同一优先级命中多个 `index_code` ⇒ ``ambiguous`` + ``needs_followup=True``，
返回候选清单让调用方追问，**绝不自动选一个**（`电力设备` 同时是 931932 中证 /
980148 国证，选错比不改写更贵）。

## 读路径边界

- 精确 / 前缀查询都落在唯一索引 `(normalized_alias, index_code)` 的首列上，
  **不对别名表做 `%...%` 全表扫描**；
- 空 / 单字输入直接返回 ``no_match``，不查库；
- 写路径只有 `rebuild_aliases`（名录重建后调用 / 手工脚本），不散装 SQL。
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional, Tuple
from zoneinfo import ZoneInfo

from loguru import logger
from sqlalchemy import insert
from sqlalchemy.orm import Session

from app.domains.indices.models import IndexAlias, IndexCatalog

#: 解析状态（调用方按状态分支，不解析文案）
STATUS_RESOLVED = 'resolved'
STATUS_AMBIGUOUS = 'ambiguous'
STATUS_NO_MATCH = 'no_match'

#: 优先级：精确全名 > 人工别名 > 机械派生
_KIND_PRIORITY = ('canonical', 'curated', 'derived')
#: 候选清单上限（trace / 追问文案只展示前几条）
_MAX_CANDIDATES = 8
#: 单字查询过宽（「光」会命中几十个行业指数），直接判无结果
_MIN_QUERY_LEN = 2
#: 前缀回退的单次行数上限：够判断「是否唯一」，不把整表拉进内存
_PREFIX_SCAN_LIMIT = 50

#: 人工整理的常用叫法（#3802 卡面允许「人工整理」；只收语义明确的映射，
#: 有歧义的叫法（如「白酒」「光伏」）**不收**——那正是要追问的场景）。
CURATED_INDEX_ALIASES: Tuple[Tuple[str, str], ...] = (
    ('创业板', '399006'),  # 创业板指
    ('A500', '000510'),  # 中证A500
    ('科创50', '000688'),
)


@dataclass(frozen=True)
class IndexResolution:
    """一次指数名称解析的结果。

    ``needs_followup`` 对 ``ambiguous`` / ``no_match`` 都为 True：
    两者都不能自动改写，调用方应保持原入参并追问 / 保留原始问句。
    """

    status: str
    index_code: Optional[str] = None
    name: Optional[str] = None
    exchange: Optional[str] = None
    matched_by: Optional[str] = None
    candidates: Tuple[Dict[str, Any], ...] = field(default_factory=tuple)

    @property
    def needs_followup(self) -> bool:
        return self.status != STATUS_RESOLVED

    @property
    def resolved(self) -> bool:
        return self.status == STATUS_RESOLVED


def normalize_alias(name: str) -> str:
    """别名归一化：NFKC（全半角 / 兼容字符）+ 去全部空白 + 大写。

    空白不承载指数身份；NFKC 把全角括号 / 数字折成半角，避免「中证Ａ５００」
    与「中证A500」被当成两条。
    """
    return ''.join(unicodedata.normalize('NFKC', str(name or '')).split()).upper()


def alias_variants(name: str) -> List[Tuple[str, str]]:
    """由名录正式名称派生别名：``[(alias, alias_kind), ...]``。

    只做**机械**派生（去 / 加「指数」后缀），不从 ETF 名称等旁路猜简称——
    简称歧义由人工 ``CURATED_INDEX_ALIASES`` 承担。
    """
    raw = str(name or '').strip()
    if not raw:
        return []
    variants: List[Tuple[str, str]] = [(raw, 'canonical')]
    if raw.endswith('指数'):
        stripped = raw[:-2].strip()
        if stripped:
            variants.append((stripped, 'derived'))
    else:
        variants.append((f'{raw}指数', 'derived'))
    return variants


def _candidates(rows: Iterable[Tuple[IndexAlias, IndexCatalog]]) -> Tuple[Dict[str, Any], ...]:
    """同一优先级下的候选（按代码去重，保持代码升序，输出可复现）。"""
    by_code: Dict[str, Dict[str, Any]] = {}
    for _alias, catalog in rows:
        code = str(catalog.index_code)
        by_code.setdefault(
            code,
            {
                'index_code': code,
                'name': catalog.name,
                'exchange': catalog.exchange,
            },
        )
    return tuple(by_code[code] for code in sorted(by_code))


def _resolve_group(items: Tuple[Dict[str, Any], ...], matched_by: str) -> IndexResolution:
    """把同一优先级的候选集合折叠成解析结果。"""
    if len(items) == 1:
        only = items[0]
        return IndexResolution(
            status=STATUS_RESOLVED,
            index_code=only['index_code'],
            name=only['name'],
            exchange=only['exchange'],
            matched_by=matched_by,
        )
    return IndexResolution(
        status=STATUS_AMBIGUOUS,
        matched_by=matched_by,
        candidates=items[:_MAX_CANDIDATES],
    )


def _resolution_from_rows(rows: Iterable[Tuple[IndexAlias, IndexCatalog]]) -> Optional[IndexResolution]:
    """按 canonical > curated > derived 取最高优先级组，再判唯一 / 歧义。"""
    grouped: Dict[str, List[Tuple[IndexAlias, IndexCatalog]]] = {}
    for alias, catalog in rows:
        grouped.setdefault(alias.alias_kind, []).append((alias, catalog))
    for kind in _KIND_PRIORITY:
        group = grouped.get(kind)
        if group:
            return _resolve_group(_candidates(group), kind)
    return None


def _like_prefix(normalized: str) -> str:
    """把归一化文本转成 LIKE 前缀模式：转义 ``%`` / ``_`` / ``\\``。

    用户输入里的通配符必须当字面量（同 `tool_arg_normalizer._compact` 的边界），
    否则「光%」会退化成全表前缀匹配。
    """
    escaped = normalized.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
    return f'{escaped}%'


def _exact_rows(db: Session, normalized: str) -> List[Tuple[IndexAlias, IndexCatalog]]:
    """精确命中：走唯一索引首列，不扫别名表。"""
    return (
        db.query(IndexAlias, IndexCatalog)
        .join(IndexCatalog, IndexCatalog.index_code == IndexAlias.index_code)
        .filter(IndexAlias.normalized_alias == normalized)
        .order_by(IndexAlias.index_code)
        .limit(_PREFIX_SCAN_LIMIT)
        .all()
    )


def _prefix_rows(db: Session, normalized: str) -> List[Tuple[IndexAlias, IndexCatalog]]:
    """前缀候选：只在精确未命中时回退，仍走索引，不做 ``%...%`` 扫描。"""
    return (
        db.query(IndexAlias, IndexCatalog)
        .join(IndexCatalog, IndexCatalog.index_code == IndexAlias.index_code)
        .filter(IndexAlias.normalized_alias.like(_like_prefix(normalized), escape='\\'))
        .order_by(IndexAlias.index_code)
        .limit(_PREFIX_SCAN_LIMIT)
        .all()
    )


def alias_match_conditions(db: Session, text: str) -> List[Any]:
    """聚合搜索用的别名命中条件（相关 EXISTS）；短查询返回空列表。

    谓词留在本模块，搜索服务只 ``extend``——归一化与索引口径不在两处各写一份。
    """
    normalized = normalize_alias(text)
    if len(normalized) < _MIN_QUERY_LEN:
        return []
    return [
        db.query(IndexAlias.id)
        .filter(
            IndexAlias.index_code == IndexCatalog.index_code,
            IndexAlias.normalized_alias.like(_like_prefix(normalized), escape='\\'),
        )
        .exists()
    ]


def resolve_index(db: Session, text: str) -> IndexResolution:
    """把用户口径的指数名解析为唯一代码，或多候选 / 无结果。

    Args:
        db: market 域会话。
        text: 用户输入（「光伏产业指数」/「A500」/「电力设备」…）。

    Returns:
        ``IndexResolution``：``resolved`` 时带 ``index_code``；``ambiguous`` 时
        ``candidates`` 非空且 ``needs_followup``；``no_match`` 时不猜。
    """
    normalized = normalize_alias(text)
    if len(normalized) < _MIN_QUERY_LEN:
        return IndexResolution(status=STATUS_NO_MATCH)
    exact = _exact_rows(db, normalized)
    if exact:
        resolved = _resolution_from_rows(exact)
        if resolved is not None:
            return resolved
    prefix = _prefix_rows(db, normalized)
    if prefix:
        if len(prefix) >= _PREFIX_SCAN_LIMIT:
            # 命中上限说明前缀过宽 / 无法证明唯一：一律追问，不拿截断后的
            # 「恰好只剩一个代码」当唯一解（截断是读取限制，不是事实）。
            return IndexResolution(
                status=STATUS_AMBIGUOUS,
                matched_by='prefix',
                candidates=_candidates(prefix)[:_MAX_CANDIDATES],
            )
        resolved = _resolution_from_rows(prefix)
        if resolved is not None:
            return resolved
    return IndexResolution(status=STATUS_NO_MATCH)


def rebuild_aliases(db: Session) -> int:
    """按当前 ``index_catalog`` 全量重建别名表，返回写入行数。

    覆盖式重建（与名录 job 同节奏）：名录已删除 / 更名后，旧别名不能残留，
    否则会把用户引到一个已不存在的代码上。``curated`` 来自版本化常量，
    因此也随重建刷新——**不要**手工只往库里塞别名，重建会覆盖。
    """
    catalog = db.query(IndexCatalog.index_code, IndexCatalog.name).all()
    db.query(IndexAlias).delete(synchronize_session=False)

    now = datetime.now(ZoneInfo('Asia/Shanghai'))
    seen: set = set()
    rows: List[Dict[str, Any]] = []

    def add(alias: str, index_code: str, kind: str, source: str) -> None:
        normalized = normalize_alias(alias)
        if not normalized:
            return
        key = (normalized, str(index_code))
        if key in seen:
            return
        seen.add(key)
        rows.append(
            {
                'index_code': str(index_code),
                'alias': alias,
                'normalized_alias': normalized,
                'alias_kind': kind,
                'source': source,
                'created_at': now,
                'updated_at': now,
            }
        )

    for index_code, name in catalog:
        for alias, kind in alias_variants(name):
            add(alias, index_code, kind, 'catalog')

    # 人工叫法只对名录中真实存在的代码落行：指向不存在代码的别名是孤儿数据，
    # 解析时 join 也会被过滤掉，不如不写（宁缺勿错）。
    existing_codes = {str(index_code) for index_code, _name in catalog}
    for alias, index_code in CURATED_INDEX_ALIASES:
        if str(index_code) in existing_codes:
            add(alias, index_code, 'curated', 'curated')

    if rows:
        db.execute(insert(IndexAlias), rows)
    db.commit()
    return len(rows)


def rebuild_aliases_best_effort(db: Session) -> int:
    """名录 job 收尾用：别名重建失败只告警，不回滚已提交的名录。

    名录是主数据、别名是派生加速层：别名重建失败不应把一次成功的名录同步
    标成失败；但必须留日志，否则「搜不到 / 解析不到」会被误判成数据缺失。
    """
    try:
        count = rebuild_aliases(db)
        logger.info(f'指数别名重建完成，共 {count} 条')
        return count
    except Exception as e:  # noqa: BLE001
        db.rollback()
        logger.warning(f'指数别名重建失败（不影响名录）: {e}')
        return 0


__all__ = [
    'CURATED_INDEX_ALIASES',
    'IndexResolution',
    'STATUS_AMBIGUOUS',
    'STATUS_NO_MATCH',
    'STATUS_RESOLVED',
    'alias_match_conditions',
    'alias_variants',
    'normalize_alias',
    'rebuild_aliases',
    'rebuild_aliases_best_effort',
    'resolve_index',
]
