# -*- coding: utf-8 -*-
"""跨渠道关联的关系类型元数据（#2504 · 设计 §3.8 层 3/4 + A/C 份额）。

`channel_links` 一条记录只有 `link_type` + 有向的 from/to（都是裸代码，股票端例外）。
**两端的品类不在表里，由本模块统一推导**——读侧三处（详情页 `related_symbols` /
自选批量 `watchlist_display.batch` / `fields`）共用，禁止各自写一份。

为什么必须有「品类维度」：

- 裸代码跨品类重叠（实测：指数 `000001`=上证指数 vs 基金 `000001` vs 股票 `000001`=平安银行；
  同口径下 1147 只被基金持有的股票里 195 只与基金代码撞车）——没有品类就会把
  股票 `000001` 的持股基金挂到基金 `000001` 的详情页上；
- **股票端存带交易所前缀的完整 symbol**（`SH600519`）：股票代码是唯一需要与基金裸码
  硬隔离的品类（同一 6 位数字空间且大量重叠），把隔离做进存储形态，比在查询里猜更可靠。

新增一种 link_type 只需在 `LINK_TYPE_SIDES` 登记一行，读侧三处自动生效。
"""

from __future__ import annotations

from typing import Iterable, List, Optional, Tuple

from app.core.symbol_utils import bare_code

#: link_type → (from 端品类, to 端品类)
LINK_TYPE_SIDES = {
    'index_etf': ('index', 'etf'),
    'etf_feeder': ('etf', 'fund'),
    'index_otc': ('index', 'fund'),
    'share_class': ('fund', 'fund'),
    'stock_fund': ('stock', 'fund'),
}

#: 只在 from 端展示的关系：stock_fund 的反向是「基金重仓股票」，不是同义标的——
#: 在基金页展示会把一只基金几十只重仓股全倒进「关联标的」区块。
FROM_ONLY_TYPES = frozenset({'stock_fund'})

#: 未传 asset_type（旧调用方 / 旧前端）时的兼容口径：只按裸代码双向查这两类。
LEGACY_TYPES = ('index_etf', 'etf_feeder')

#: 场外指数基金的细分标签（match_type 由建链 job 写入）
_OTC_LABELS = {
    'otc_passive_core': '场外指数基金',
    'otc_enhanced_core': '指数增强基金',
}


def self_role(link_type: str, is_from: bool) -> Optional[str]:
    """本标的在该关系里的角色（`index` / `etf` / `fund` / `stock`）。未知类型返回 None。"""
    sides = LINK_TYPE_SIDES.get(link_type)
    if sides is None:
        return None
    return sides[0] if is_from else sides[1]


def peer_role(link_type: str, is_from: bool) -> Optional[str]:
    """对端在该关系里的角色（`index` / `etf` / `fund` / `stock`）。"""
    sides = LINK_TYPE_SIDES.get(link_type)
    if sides is None:
        return None
    return sides[1] if is_from else sides[0]


def label_for(link_type: str, role: Optional[str], match_type: Optional[str] = None) -> str:
    """按「本标的角色」给出分组标签（同一关系站在两端称呼不同）。"""
    if link_type == 'index_etf':
        return '同标的 ETF' if role == 'index' else '跟踪指数'
    if link_type == 'etf_feeder':
        return '场外联接' if role == 'etf' else '场内 ETF'
    if link_type == 'index_otc':
        return _OTC_LABELS.get(match_type or '', '场外指数基金') if role == 'index' else '跟踪指数'
    if link_type == 'share_class':
        return '同基金其他份额'
    if link_type == 'stock_fund':
        return '持股基金（前 20）'
    return ''


#: 自选/详情页的 asset_type 别名 → 关系里的品类
_ASSET_TYPE_ALIASES = {'money_fund': 'fund'}


def side_rules(asset_type: Optional[str]) -> Tuple[Tuple[str, str], ...]:
    """某品类作为「本标的」时，哪些 `(link_type, side)` 命中它。

    `asset_type` 缺省、或品类本身不参与关联（债 / 经理 / 组合…）时退回旧口径
    （仅 `LEGACY_TYPES` 双向按裸码查），保证旧调用方与这些品类的行为不变。
    """
    legacy = tuple((t, side) for t in LEGACY_TYPES for side in ('from', 'to'))
    at = _ASSET_TYPE_ALIASES.get((asset_type or '').strip().lower(), (asset_type or '').strip().lower())
    if not at:
        return legacy
    rules = []
    for link_type, (from_type, to_type) in LINK_TYPE_SIDES.items():
        if from_type == at:
            rules.append((link_type, 'from'))
        if to_type == at and link_type not in FROM_ONLY_TYPES:
            rules.append((link_type, 'to'))
    return tuple(rules) if rules else legacy


#: 指数 / 场内 symbol 的命名空间前缀（`CSI930950` / `CNI000001` / `SH000906` …）
_LINK_PREFIXES = ('CSI', 'CNI', 'SH', 'SZ', 'BJ', 'HK')


def code_variants(symbol: str) -> set:
    """入参 symbol → 可能落库的代码形态集合（原样 / 去命名空间前缀 / 裸数字）。

    为什么不能只用 `bare_code`：`index_catalog` 有 896 个**含字母**的指数代码
    （`H30182` / `NDX` / `SPX` / `FTSE`）——旧实现把字母剥掉（`H30182`→`30182`）或
    整型丢弃（`NDX`→空），既错配又让含字母的指数永远查不到关联。
    """
    s = (symbol or '').strip().upper()
    out = {s} if s else set()
    for prefix in _LINK_PREFIXES:
        if s.startswith(prefix) and len(s) > len(prefix):
            out.add(s[len(prefix) :])
    bare = bare_code(s)
    if bare:
        out.add(bare)
    return out


def _stock_side_matches(stored: str, symbol: str) -> bool:
    """股票端存完整 symbol（`SH600519`）；入参带前缀精确比，裸码按去前缀后比。"""
    s = (symbol or '').strip().upper()
    if not stored or not s:
        return False
    if stored == s:
        return True
    bare = bare_code(s)
    return s == bare and bool(bare) and stored[2:] == bare


def row_matches(row, symbol: str, asset_type: Optional[str]) -> Optional[Tuple[str, str, str]]:
    """判定一行是否命中本标的；命中返回 `(link_type, side, self_role)`，否则 None。

    side 指**本标的**在关系里的那一端（`'from'` / `'to'`）。
    """
    variants = code_variants(symbol)
    if not variants:
        return None
    for link_type, side in side_rules(asset_type):
        if row.link_type != link_type:
            continue
        from_type = LINK_TYPE_SIDES[link_type][0]
        if side == 'from':
            hit = _stock_side_matches(row.from_symbol, symbol) if from_type == 'stock' else row.from_symbol in variants
            role = from_type
        else:
            hit = row.to_symbol in variants
            role = LINK_TYPE_SIDES[link_type][1]
        if hit:
            return link_type, side, role
    return None


def select_rows(rows: Iterable, symbol: str, asset_type: Optional[str]) -> List[Tuple[object, str, str]]:
    """从候选行里筛出命中本标的的行，返回 `[(row, side, self_role), ...]`（`row.id` 去重）。"""
    out: List[Tuple[object, str, str]] = []
    seen = set()
    for row in rows:
        hit = row_matches(row, symbol, asset_type)
        if hit is None:
            continue
        key = getattr(row, 'id', id(row))
        if key in seen:
            continue
        seen.add(key)
        out.append((row, hit[1], hit[2]))
    return out


def link_fields(row, side: str, peer_role_value: str, label: str) -> dict:
    """把命中的一行组装成读侧 link dict（详情页 / 自选共用同一形状）。"""
    other_code, other_name = (row.to_symbol, row.to_name) if side == 'from' else (row.from_symbol, row.from_name)
    return {
        'code': other_code,
        'name': other_name or None,
        'link_type': row.link_type,
        'label': label,
        'peer_role': peer_role_value,
    }


def candidate_rows(db, symbol: str, asset_type: Optional[str]):
    """按品类侧别粗筛候选行（SQL）；精确命中仍交给 `select_rows`（Python）。"""
    from sqlalchemy import or_

    from app.domains.funds.models import ChannelLink

    code = bare_code(symbol)
    variants = sorted(code_variants(symbol))
    rules = side_rules(asset_type)
    if not variants or not rules:
        return []
    allowed = sorted({link_type for link_type, _side in rules})
    from_conds = [ChannelLink.from_symbol.in_(variants)]
    if code and any(LINK_TYPE_SIDES[lt][0] == 'stock' for lt in allowed):
        from_conds.append(ChannelLink.from_symbol.like(f'%{code}'))
    return (
        db.query(ChannelLink)
        .filter(
            ChannelLink.link_type.in_(allowed),
            or_(ChannelLink.to_symbol.in_(variants), *from_conds),
        )
        .order_by(ChannelLink.id)
        .all()
    )


def collect_links(rows: Iterable, symbol: str, asset_type: Optional[str]) -> List[dict]:
    """自选列用的轻量 link dict（`{code, name, link_type}`，不含 label / peer_role）。"""
    out: List[dict] = []
    for row, side, _role in select_rows(rows, symbol, asset_type):
        other_code, other_name = (row.to_symbol, row.to_name) if side == 'from' else (row.from_symbol, row.from_name)
        out.append({'code': other_code, 'name': other_name, 'link_type': row.link_type})
    return out


def _peer_role_for(row, side: str, etf_codes) -> str:
    if row.link_type == 'stock_fund':
        other = row.to_symbol if side == 'from' else row.from_symbol
        return 'etf' if other in etf_codes else 'fund'
    pr = peer_role(row.link_type, side == 'from') or 'fund'
    # 旧契约（#1974）：etf_feeder 对端（联接基金）的 peer_role 是 `feeder`，前端据此跳 /fund/；保留不变
    return 'feeder' if row.link_type == 'etf_feeder' and pr == 'fund' else pr


def build_link_dicts(db, picked) -> List[dict]:
    """把 `select_rows` 的结果组装成详情页 link dict 并排序（稳定顺序，不闪烁）。

    stock_fund 保持写入序（按持股市值降序），故其排序键里的代码位留空。
    """
    peers = [row.to_symbol for row, side, _role in picked if row.link_type == 'stock_fund']
    etf_codes = set()
    if peers:
        from app.services.stock.stock_fund_links import etf_peer_codes

        etf_codes = etf_peer_codes(db, peers)
    out: List[dict] = []
    for row, side, role in picked:
        pr = _peer_role_for(row, side, etf_codes)
        out.append(link_fields(row, side, pr, label_for(row.link_type, role, row.match_type)))
    out.sort(key=lambda x: (x['link_type'], '' if x['link_type'] == 'stock_fund' else x['code']))
    return out


def fetch_rows_for_symbols(db, symbols: Iterable[str], bare_codes: Iterable[str]) -> list:
    """批量预取：按裸码与完整 symbol 两套键一次 IN 查完（股票端存完整 symbol，见模块 docstring）。"""
    from sqlalchemy import or_

    from app.domains.funds.models import ChannelLink

    keys = sorted({k for s in symbols for k in code_variants(s)} | {k for k in bare_codes if k})
    if not keys:
        return []
    return db.query(ChannelLink).filter(or_(ChannelLink.from_symbol.in_(keys), ChannelLink.to_symbol.in_(keys))).all()
