# -*- coding: utf-8 -*-
"""指数名录搜索（#3817）：`index_catalog` 的检索 + 相关性定档。

为什么独立成模块（不是留在 `asset_search.py` 里）：
`scripts/guard_service_size.py` 把 services 层的体量/复杂度钉死（存量只减不增），
而 `asset_search.py` 早已贴着基线。本模块把「指数检索」这条职责整体下沉——
`asset_search` 只保留 Provider 注册表与扇出编排，指数侧的实现（码归一化、前缀码、
空白归一、相关性定档）在这里演进，不再顶穿体量闸门。

定档要解决的是「找得到」而不是「给得多」：指数名录 4.2k 条、同名前缀高度重复
（「银行」75 条、「医药」76 条），原先 `ORDER BY is_core, core_rank, index_code`
+ `LIMIT 10` 等于「按代码序取前 10」——用户真正想找的那只经常排在第 11 位之后，
界面上永远看不到。故：**多拉候选 → 按相关性定档 → 截断**。
"""

import re
from typing import Dict, List

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

# 指数源上限（#3817）：10 条会把用户真正想找的那只挤出结果集；30 条是「够翻一屏、
# 又不淹没其他品种」的折中——真正解决「找得到」的是相关性定档，不是把上限拉满。
INDEX_PROVIDER_LIMIT = 30

# 候选拉取量：定档在 Python 侧做（SQL 表达不了「前缀命中优先于包含命中」），
# 只取 30 条再排序等于「在代码序前 30 条里找相关」——多拉 10 倍再截断，
# 让相关性对整批候选生效。代价是一次多读 ~300 行的本地查询。
INDEX_CANDIDATE_LIMIT = INDEX_PROVIDER_LIMIT * 10


def _rank(row, q: str, q_compact: str) -> int:
    """指数相关性档位（越小越相关）。

    档位顺序 = 用户最可能想找哪一个：

    0 名称**完全相等**（搜「沪深300」先给沪深300，而不是「沪深300非银行金融指数」）
    1 代码**完全相等**（粘贴 `SH000300` / `CSI930950` / 裸码都要命中）
    2 名称**前缀**（「银行」→「银行…」，比「中证内地银行主题指数」更贴近）
    3 代码**前缀**
    4 名称**包含**
    5 代码**包含**（兜底：命中了但只有码片段相关）

    空白归一（#2217）：库内名「万得全A」不含空格，用户输入「万得全 A」时原样比较必落空，
    故名称侧同时用去空白的 compact 变体比较。
    """
    name = row.name or ''
    code = row.index_code or ''
    prefixed = f'{row.exchange or ""}{code}'
    name_compact = re.sub(r'\s+', '', name)
    q_upper = q.upper()
    prefixed_upper = prefixed.upper()

    if name == q or (q_compact and name_compact == q_compact):
        return 0
    if code == q or prefixed_upper == q_upper:
        return 1
    if name.startswith(q) or (q_compact and name_compact.startswith(q_compact)):
        return 2
    if code.startswith(q) or prefixed_upper.startswith(q_upper):
        return 3
    if q in name or (q_compact and q_compact in name_compact):
        return 4
    return 5


def _sort_key(row, q: str, q_compact: str) -> tuple:
    """候选排序键：相关性 → 核心白名单（只做同档加权）→ 名称长度 → 代码。

    核心白名单**不能**压过相关性：一条精确命中的普通指数，不该被一条仅「包含」的核心
    指数挤到后面（`is_core` 只在同档内生效）。名称长度是「更短 = 更通用」的启发式
    （「300银行」先于「国证银行行业指数」），最后用代码兜底保证排序稳定。
    """
    return (
        _rank(row, q, q_compact),
        0 if row.is_core else 1,
        row.core_rank if row.core_rank is not None else 999,
        len(row.name or ''),
        row.index_code or '',
    )


def rank_index_rows(rows: List, q: str) -> List:
    """按相关性排序并截断到 `INDEX_PROVIDER_LIMIT`（纯函数，便于单测）。"""
    q_compact = re.sub(r'\s+', '', q)
    return sorted(rows, key=lambda r: _sort_key(r, q, q_compact))[:INDEX_PROVIDER_LIMIT]


def search_indices(db: Session, q: str) -> List[Dict]:
    """指数名录（index_catalog 表，三源合并：sina/中证/国证 #1365 + 万得系静态名录 #2217）。

    code 归一化：exchange 作为命名空间前缀——SH000300 / SZ399001（交易所）、
    CSI930950（中证）、CNI399303（国证），与场内证券 SH600519 形态同构；
    万得系（881001 万得全A 等）无交易所/命名空间前缀 → 返回裸码
    （exchange 为 NULL 时 market 落回 CN_A，venue 为空串，与加入自选的约定一致）。
    """
    from app.domains.indices.models import INDEX_PUBLISHER_LABELS, IndexCatalog
    from app.services.index_alias import alias_match_conditions

    # 同时匹配「裸码」「名称」与「命名空间前缀码」：聚合搜索返回的 code 是
    # 前缀形态（SH000300 / CSI930950），用户若直接搜前缀码也能命中（#1362 评审 #5）。
    # exchange 可能为空串/None，用 COALESCE 兜底再拼接 index_code。
    prefixed_code = func.coalesce(IndexCatalog.exchange, '').concat(IndexCatalog.index_code)
    conditions = [
        IndexCatalog.index_code.ilike(f'%{q}%'),
        IndexCatalog.name.ilike(f'%{q}%'),
        prefixed_code.ilike(f'%{q}%'),
    ]
    # 指数别名命中（#3802）：用户嘴里的是「人工智能」「中证A500」，名录里是「931151 光伏产业」。
    # 别名表（index_aliases）由 index_alias 模块独占维护，本处只 extend 一行——判据不重复实现。
    conditions.extend(alias_match_conditions(db, q))
    # 查询空白归一化（#2217）：库内名「万得全A」无空格，用户输入「万得全 A」（带空格）
    # 时原样 ilike 必落空。补一条「去空白」变体，原样与 compact 双路任一命中即返回。
    # 只压查询侧即可覆盖该场景：库内名取各源公示简称为准、普遍不含空格。
    q_compact = re.sub(r'\s+', '', q)
    if q_compact and q_compact != q:
        conditions.extend(
            [
                IndexCatalog.index_code.ilike(f'%{q_compact}%'),
                IndexCatalog.name.ilike(f'%{q_compact}%'),
                prefixed_code.ilike(f'%{q_compact}%'),
            ]
        )
    rows = (
        db.query(IndexCatalog)
        .filter(or_(*conditions))
        # SQL 侧只负责「稳定地取一批候选」；展示顺序由 rank_index_rows 定档（#3817）。
        .order_by(IndexCatalog.is_core.desc(), func.coalesce(IndexCatalog.core_rank, 999), IndexCatalog.index_code)
        .limit(INDEX_CANDIDATE_LIMIT)
        .all()
    )
    out = []
    for r in rank_index_rows(rows, q):
        prefix = r.exchange if r.exchange in ('SH', 'SZ', 'CSI', 'CNI') else ''
        market = 'CN_A' if prefix in ('SH', 'SZ') else (r.exchange or 'CN_A')
        # 编制/发布机构（#1425）：读名录表存储的机构代码（三源作业按来源回填，
        # 万得系静态行 #2217 直接写 WIND），映射为中文展示名下发；未知/未回填（NULL）
        # 时不下发该字段——前端据「字段缺失」降级不展示，与「错误的发布方比没有更糟」
        # 的取舍一致。
        publisher = INDEX_PUBLISHER_LABELS.get(r.publisher)
        extra = {
            'exchange': r.exchange,
            'is_core': r.is_core,
            'core_rank': r.core_rank,
        }
        if publisher:
            extra['publisher'] = publisher
        out.append(
            {
                'code': f'{prefix}{r.index_code}',
                'name': r.name,
                'asset_type': 'index',
                'market': market,
                'venue': 'EXCHANGE' if prefix in ('SH', 'SZ') else '',
                'extra': extra,
            }
        )
    return out
