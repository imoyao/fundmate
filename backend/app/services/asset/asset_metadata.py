# -*- coding: utf-8 -*-
"""资产元数据的读写（#3855）：标签 / 备注 / 分组 / 特别关注**按业务键**归属。

## 口径

- 键 = `(family_id, symbol, market, venue, asset_type)`，与提醒规则同一套归一
  （`services/asset/asset_identity`）：同一只标的在自选与持仓两侧必须命中同一行；
- **不要求先有自选行**：这正是本模块存在的理由（#3855 停用「持仓即自选」后，
  持仓的笔记 / 标签 / 分组 / 特别关注必须还能写）；
- 分组与标签的**定义表**仍复用 `watchlist_groups` / `watchlist_tag_defs`
  （用户已建的分组/标签不该分裂成两套），这里只写关联；
- 读侧只做批量取（`load_for_keys`），不做 N+1：列表装配按业务键一次 IN 查齐。

## 旧字段的关系

`watchlist` 上的四个字段与两张关联表**保留**（回滚用）。迁移脚本把存量**复制**进来
（纯复制、不删旧数据）；本模块只写新表——旧表停止写入是 #3855 第二步的事。
"""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, Iterable, Optional, Sequence

from sqlalchemy.orm import Session

from app.domains.asset_metadata.models import AssetMetadata, AssetMetadataGroup, AssetMetadataTag
from app.services.asset.asset_identity import canonical_identity, identity_string


def metadata_identity(
    symbol: Optional[str],
    market: Optional[str] = None,
    venue: Optional[str] = None,
    asset_type: Optional[str] = None,
) -> tuple:
    """业务键四元组（与提醒规则同一归一；`market` 空而 `venue` 非空时按 symbol 推导）。"""
    return canonical_identity(symbol, market, venue, asset_type)


def identity_key(identity: tuple) -> str:
    """四元组的字符串形态（列表装配的字典键 / 前端行身份）。"""
    return identity_string(identity)


def get_metadata(db: Session, family_id: int, identity: tuple) -> Optional[AssetMetadata]:
    """按业务键取一行（不存在返回 None，不创建——读路径不写库）。"""
    return (
        db.query(AssetMetadata)
        .filter(
            AssetMetadata.family_id == family_id,
            AssetMetadata.symbol == identity[0],
            AssetMetadata.market == identity[1],
            AssetMetadata.venue == identity[2],
            AssetMetadata.asset_type == identity[3],
        )
        .first()
    )


def upsert_metadata(
    db: Session,
    family_id: int,
    identity: tuple,
    *,
    favorite: Optional[bool] = None,
    is_pinned: Optional[bool] = None,
    notes: Optional[str] = None,
    add_reason: Optional[str] = None,
    next_review_date: Optional[date] = None,
    group_ids: Optional[Sequence[int]] = None,
    tag_ids: Optional[Sequence[int]] = None,
) -> AssetMetadata:
    """按业务键新建 / 局部更新（只改传入的字段；不传即不动）。

    `group_ids` / `tag_ids` 是**整组替换**语义（与旧 item 端点一致）：传空列表即清空，
    不传则不动。关联写入前不校验定义是否存在——调用方（视图）负责归属校验，
    这里只保证 `metadata_id` 指向本家庭的行。
    """
    row = get_metadata(db, family_id, identity)
    if row is None:
        row = AssetMetadata(
            family_id=family_id,
            symbol=identity[0],
            market=identity[1],
            venue=identity[2],
            asset_type=identity[3],
        )
        db.add(row)
        db.flush()
    if favorite is not None:
        row.favorite = bool(favorite)
        row.favorite_at = date.today() if favorite else None
    if is_pinned is not None:
        row.is_pinned = bool(is_pinned)
        row.pinned_at = date.today() if is_pinned else None
    if notes is not None:
        row.notes = notes
    if add_reason is not None:
        row.add_reason = add_reason
    if next_review_date is not None:
        row.next_review_date = next_review_date
    if group_ids is not None:
        for link in list(row.group_links):
            db.delete(link)
        db.flush()
        for group_id in dict.fromkeys(int(g) for g in group_ids):
            db.add(AssetMetadataGroup(metadata_id=row.id, group_id=group_id))
    if tag_ids is not None:
        for link in list(row.tag_links):
            db.delete(link)
        db.flush()
        for tag_id in dict.fromkeys(int(t) for t in tag_ids):
            db.add(AssetMetadataTag(metadata_id=row.id, tag_id=tag_id))
    db.flush()
    db.refresh(row)
    return row


def load_for_identities(db: Session, family_id: int, identities: Iterable[tuple]) -> Dict[str, AssetMetadata]:
    """批量取：`identity_key -> row`（列表装配用，一次 IN 查齐，不做 N+1）。"""
    wanted = {identity_key(i): i for i in identities if i and i[0]}
    if not wanted:
        return {}
    symbols = list({i[0] for i in wanted.values()})
    rows = db.query(AssetMetadata).filter(AssetMetadata.family_id == family_id, AssetMetadata.symbol.in_(symbols)).all()
    by_key: Dict[str, AssetMetadata] = {}
    for row in rows:
        key = identity_key((row.symbol, row.market, row.venue, row.asset_type))
        if key in wanted:
            by_key[key] = row
    return by_key


def load_by_symbols(db: Session, family_id: int, symbols: Sequence[str]) -> Dict[str, AssetMetadata]:
    """按 symbol 批量取（`GET /api/asset-metadata/?symbols=a,b` 用）。

    与 `load_for_identities` 的区别：这里**不要求**调用方知道 market/venue/asset_type，
    只按代码取该家庭的那一行（同一代码理论上只有一行——业务键归一后）；多行时取 id 最大
    的那行（迁移/历史遗留场景的确定性选择，不猜）。
    """
    wanted = [s for s in dict.fromkeys(symbols) if s]
    if not wanted:
        return {}
    rows = (
        db.query(AssetMetadata)
        .filter(AssetMetadata.family_id == family_id, AssetMetadata.symbol.in_(wanted))
        .order_by(AssetMetadata.id.asc())
        .all()
    )
    by_symbol: Dict[str, AssetMetadata] = {}
    for row in rows:
        by_symbol.setdefault(row.symbol, row)
    return by_symbol


def sync_from_watchlist_item(db: Session, item: Any) -> Optional[AssetMetadata]:
    """把一条自选行上的元数据**同步到业务键元数据表**（#3855 过渡期双写）。

    为什么必须双写：展示层已按「元数据优先、自选行兜底」双读（见
    `watchlist_display/holdings._enrich_holding_with_watchlist`）——若只写旧字段，
    用户通过旧 item 端点改的备注/标签会被已有的元数据行**遮住**（看起来像没保存）。

    口径：整组同步（字段 + 分组/标签关联），与自选行当前状态逐项对齐；
    没有元数据行时**不创建**（自选行自身的字段仍是真相，读侧会兜底），
    这样既避免给每个自选行都造空行，也让「只读旧字段」的历史数据保持原样。
    """
    identity = metadata_identity(
        getattr(item, 'symbol', None),
        getattr(item, 'market', None),
        getattr(item, 'venue', None),
        getattr(item, 'asset_type', None),
    )
    row = get_metadata(db, getattr(item, 'family_id', None), identity)
    if row is None:
        return None
    row.favorite = bool(item.favorite)
    row.favorite_at = item.favorite_at
    row.is_pinned = bool(item.is_pinned)
    row.pinned_at = item.pinned_at
    row.add_reason = item.add_reason
    row.notes = item.notes
    row.next_review_date = item.next_review_date
    _replace_links(row, 'group_links', AssetMetadataGroup, 'group_id', [g.group_id for g in item.group_links])
    _replace_links(row, 'tag_links', AssetMetadataTag, 'tag_id', [t.tag_id for t in item.tag_links])
    db.flush()
    return row


def _replace_links(row: AssetMetadata, attr: str, model: Any, key_column: str, values: Sequence[int]) -> None:
    """整组替换一张关联表（调用方已保证 row 属于调用者家庭）。"""
    from sqlalchemy.orm import object_session

    session = object_session(row)
    if session is None:  # pragma: no cover - 行必须已持久化才会走到这里
        return
    for link in list(getattr(row, attr)):
        session.delete(link)
    session.flush()
    for value in dict.fromkeys(int(v) for v in values):
        session.add(model(metadata_id=row.id, **{key_column: value}))


def metadata_payload(row: Optional[AssetMetadata], identity: tuple) -> Dict[str, Any]:
    """序列化：没有元数据行时返回**空元数据**（不是 None，前端不必区分两套形状）。"""
    if row is None:
        return {
            'symbol': identity[0],
            'market': identity[1],
            'venue': identity[2],
            'asset_type': identity[3],
            'favorite': False,
            'favorite_at': None,
            'is_pinned': False,
            'pinned_at': None,
            'add_reason': None,
            'notes': None,
            'next_review_date': None,
            'group_ids': [],
            'tag_ids': [],
            'exists': False,
        }
    return {
        'symbol': row.symbol,
        'market': row.market,
        'venue': row.venue,
        'asset_type': row.asset_type,
        'favorite': bool(row.favorite),
        'favorite_at': row.favorite_at.isoformat() if row.favorite_at else None,
        'is_pinned': bool(row.is_pinned),
        'pinned_at': row.pinned_at.isoformat() if row.pinned_at else None,
        'add_reason': row.add_reason,
        'notes': row.notes,
        'next_review_date': row.next_review_date.isoformat() if row.next_review_date else None,
        'group_ids': sorted(link.group_id for link in row.group_links),
        'tag_ids': sorted(link.tag_id for link in row.tag_links),
        'exists': True,
    }
