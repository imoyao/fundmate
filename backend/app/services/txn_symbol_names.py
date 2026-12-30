# -*- coding: utf-8 -*-
"""同一标的（身份键）在流水列表里的**名称收敛**。

## WHY

`transactions.position_name` 是**写入时刻的持仓名快照**，而同一只产品可能在不同账户
里被录成不同写法。真库实测（2026-12-19）：`017772` 在账户 13 是「大成景阳领先混合C」、
在账户 20 是「大成景阳领先混合型证券投资基金C」；全库共 29 个身份键存在 2~3 种写法
（转债「中装转2 / 中装发债」、ETF「养殖ETF / 养殖ETF国泰」、货基「兴银现金增利货币 /
兴银现金增利」同款）。流水页按交易日倒序把它们排在一起，用户看到的就是
「同一个代码、两个标题」——对账页最忌讳的正是这种「同一标的到底叫什么」的不确定。

## 口径

- **只在同一身份键出现多个名称时收敛**：单名不动，用户的叫法原样保留（不拿名录
  去统一改写全库展示名，那会把「隆基股份」这类历史叫法一次性全换掉）；
- 收敛目标优先取**产品名录**（证券 / 可转债 / 基金）里的权威名，但**只认「名录名
  恰好等于某个候选写法」**——命中的是「同一产品的另一种写法」，而不是拿名录去覆盖
  用户自定义的名称；名录名不在候选里时（同码跨表、名录缺行）退到**最新一笔流水**的
  快照（有效日 + id 倒序，与列表排序同源），跨页稳定；
- 身份键与悬空流水判据同源（`symbol_norm`，见 `dangling_identity.identity_key`），
  不再按字面量比 `symbol`（`SZ011341` 与 `011341` 是同一只基金）；
- **纯读**：不改任何快照。写入侧的自愈回填仍归 #2372（`position_service`）与各导入
  路径，两处分工明确，不在这里顺手写库；
- 资金流水（`__CASH__`：真库同一身份键有「账户现金 / 银行转证券 / 证券转银行…」
  七种叫法，它们是**不同业务动作**而非同一标的的别名）不参与收敛。

## 与 `txn_name_resolver` 的分工

`txn_name_resolver` 回答「快照缺失时按 ID / 代码回解析出什么」（#2372 / #2712）；
本模块回答「同一标的的多个名字该显示哪一个」。前者是**兜底**，后者是**收敛**，
两者都进最终的 `position_name`，故调用顺序是：先回解析，再收敛。
"""

from __future__ import annotations

from typing import Dict, Iterable, Optional

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core.constants import CASH_SYMBOL
from app.core.symbol_utils import strip_exchange_prefix
from app.domains.funds.models import Fund
from app.domains.securities.models import ConvertibleBondTerm, Security
from app.domains.transactions.models import Transaction
from app.services.dangling.dangling_identity import identity_key

#: 名录三张表的 `(代码列, 名称列)`——「证券 / 可转债」按带前缀形态存，基金按裸码存。
_PREFIXED_TABLES = ((Security.symbol, Security.name), (ConvertibleBondTerm.symbol, ConvertibleBondTerm.name))


def _split_identity(key: str) -> tuple[str, str]:
    """``EXCHANGE:SZ159915`` → ``('EXCHANGE', 'SZ159915')``；无冒号时按裸码处理。"""
    venue, _, code = (key or '').partition(':')
    if not code:
        return '', (key or '').strip()
    return venue, code.strip()


def _is_cash(key: str) -> bool:
    """资金流水的哨兵代码（``NO_VENUE:__CASH__``）：它们是不同业务动作，不收敛。"""
    return _split_identity(key)[1] == CASH_SYMBOL


def _lookup_prefixed_names(db: Session, codes: list[str]) -> Dict[str, str]:
    """带市场前缀形态的代码 → 名称（证券 / 可转债两张表）。"""
    by_symbol: Dict[str, str] = {}
    if not codes:
        return by_symbol
    for code_col, name_col in _PREFIXED_TABLES:
        for symbol, name in db.query(code_col, name_col).filter(code_col.in_(codes)).all():
            if name:
                by_symbol.setdefault(symbol, name)
    return by_symbol


def _lookup_fund_names(db: Session, codes: list[str]) -> Dict[str, str]:
    """裸码 → 基金名（场外只认这张表：裸码在证券 / 指数表里可能撞到另一只标的）。"""
    if not codes:
        return {}
    return {
        code: name for code, name in db.query(Fund.fund_code, Fund.name).filter(Fund.fund_code.in_(codes)).all() if name
    }


def _catalog_names(db: Session, keys: Iterable[str]) -> Dict[str, str]:
    """身份键 → 名录里的权威名（证券 / 可转债 / 基金三张表，各一条 IN 查询）。

    只取名字、不做推断：查不到就不出现在映射里，由调用方回退到「最新一笔快照」。
    三张表都是 market 域**单表**查询——`_RoutingSessionMaker` 按表路由，双库安全
    （跨域 join 的禁令见 `scripts/check_cross_domain_query.py`）。
    """
    wanted = [key for key in keys if not _is_cash(key)]
    exchange_codes = sorted({_split_identity(k)[1] for k in wanted if _split_identity(k)[0] == 'EXCHANGE'})
    bare_codes = sorted({strip_exchange_prefix(_split_identity(k)[1]) for k in wanted} - {''})
    by_symbol = _lookup_prefixed_names(db, exchange_codes)
    by_symbol.update(_lookup_fund_names(db, bare_codes))

    resolved: Dict[str, str] = {}
    for key in wanted:
        venue, code = _split_identity(key)
        name = (by_symbol.get(code) if venue == 'EXCHANGE' else None) or by_symbol.get(strip_exchange_prefix(code))
        if name:
            resolved[key] = name
    return resolved


def _day_key(day, txn_id: Optional[int]) -> tuple[str, int]:
    """排序键：有效日按 ``YYYY-MM-DD`` 文本比（datetime / date 混存时也能比），再按 id。"""
    return (str(day)[:10] if day else '', txn_id or 0)


def _family_candidates(
    db: Session, family_id: Optional[int], wanted: set[str]
) -> Dict[str, Dict[str, tuple[str, int]]]:
    """家庭内**每个身份键的全部写法**及其「最新一次出现」的排序键。

    必须按家庭全量取、而不是只看本页：只按本页收敛会让同一标的在第 1 页叫 A、
    第 2 页叫 B——那正是用户报的「一个标题显示成两个」。
    """
    if family_id is None or not wanted:
        return {}
    rows = (
        db.query(
            Transaction.symbol_norm,
            Transaction.symbol,
            Transaction.asset_type,
            Transaction.position_name,
            Transaction.trade_date,
            Transaction.confirm_date,
            Transaction.id,
        )
        .filter(
            Transaction.family_id == family_id,
            or_(
                Transaction.symbol_norm.in_(sorted(wanted)),
                Transaction.symbol_norm == '',
                Transaction.symbol_norm.is_(None),
            ),
            Transaction.position_name.isnot(None),
            Transaction.position_name != '',
        )
        .all()
    )
    candidates: Dict[str, Dict[str, tuple[str, int]]] = {}
    for symbol_norm, symbol, asset_type, name, trade_date, confirm_date, txn_id in rows:
        key = identity_key(symbol, asset_type, symbol_norm)
        if key in wanted:
            bucket = candidates.setdefault(key, {})
            bucket[name] = max(bucket.get(name, ('', 0)), _day_key(trade_date or confirm_date, txn_id))
    return candidates


def _pick_canonical(key: str, bucket: Dict[str, tuple[str, int]], catalog: Dict[str, str]) -> str:
    """一个身份键最终显示哪个名字：名录名是候选之一则用它，否则取最新一笔的写法。"""
    name = catalog.get(key)
    if name and name in bucket:
        return name
    return max(bucket.items(), key=lambda kv: kv[1])[0]


def _row_names(rows: list[Transaction], resolved: Dict[int, str]) -> tuple[Dict[int, Optional[str]], Dict[int, str]]:
    """每行的「快照 → 回解析名」与身份键（收敛前的原值）。"""
    names: Dict[int, Optional[str]] = {}
    keys: Dict[int, str] = {}
    for t in rows:
        keys[t.id] = identity_key(t.symbol, t.asset_type, t.symbol_norm)
        names[t.id] = (t.position_name or '').strip() or resolved.get(t.id)
    return names, keys


def _merge_page_names(
    rows: list[Transaction],
    keys: Dict[int, str],
    names: Dict[int, Optional[str]],
    wanted: set[str],
    candidates: Dict[str, Dict[str, tuple[str, int]]],
) -> None:
    """把本页的回解析名（快照为空的行）并进候选——它们本来就会显示在列表里。"""
    for t in rows:
        key, name = keys[t.id], names[t.id]
        if key in wanted and name:
            bucket = candidates.setdefault(key, {})
            bucket[name] = max(bucket.get(name, ('', 0)), _day_key(t.trade_date or t.confirm_date, t.id))


def unified_display_names(
    db: Session,
    txns: Iterable[Transaction],
    resolved_names: Optional[Dict[int, str]] = None,
) -> Dict[int, Optional[str]]:
    """每一行的最终展示名：快照 → 回解析名 → 同一标的多名时收敛。

    Args:
        db: 路由会话（按表分发到 market / user 引擎）。
        txns: 本页 / 本批的 Transaction ORM 行（通常已按家庭过滤）。
        resolved_names: `resolve_transaction_display_names` 的结果（快照缺失时的回解析名）。

    Returns:
        ``{txn_id: 名称或 None}``——**每行都有一项**；None 表示连名称都没有，
        交给调用方的 `display_asset_name` 做「资产类型 + 收益种类」兜底。
    """
    rows = list(txns)
    if not rows:
        return {}
    names, keys = _row_names(rows, resolved_names or {})

    wanted = {key for key in keys.values() if key and not _is_cash(key)}
    if not wanted:
        return names

    family_id = next((t.family_id for t in rows if getattr(t, 'family_id', None) is not None), None)
    candidates = _family_candidates(db, family_id, wanted)
    _merge_page_names(rows, keys, names, wanted, candidates)

    conflicts = {key: bucket for key, bucket in candidates.items() if len(bucket) > 1}
    if not conflicts:
        return names

    catalog = _catalog_names(db, conflicts)
    canonical = {key: _pick_canonical(key, bucket, catalog) for key, bucket in conflicts.items()}
    for t in rows:
        if keys[t.id] in canonical:
            names[t.id] = canonical[keys[t.id]]
    return names


def apply_unified_names(
    db: Session,
    txns: Iterable[Transaction],
    rows: list[dict],
    resolved_names: Optional[Dict[int, str]] = None,
) -> None:
    """把收敛后的名称写回**已组装好的行**（`position_name` 就地替换）。

    给列表装配的收尾用：调用方照旧用 `display_asset_name` 兜底，最后一行调用本函数，
    同名多写法的行就统一了。`names` 里没有的行（连名称都没有）保持调用方的兜底文案。
    """
    names = unified_display_names(db, txns, resolved_names)
    for row in rows:
        name = names.get(row.get('id'))
        if name:
            row['position_name'] = name
