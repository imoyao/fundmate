# -*- coding: utf-8 -*-
"""资产元数据（#3855）：标签 / 备注 / 分组 / 特别关注按**业务键**归属。

## 为什么要独立于 `watchlist`

这些字段原先挂在自选行（`WatchlistItem.favorite / is_pinned / notes / add_reason` 与
`WatchlistItemGroup` / `WatchlistItemTag`）上，于是「给持仓打标签」必须先把持仓变成一条自选。
本卡停用「持仓自动入自选」后，那条路没了 ⇒ 元数据必须自己有一个**不依赖自选行**的宿主。

## 归属键（与提醒规则同一套）

`(family_id, symbol, market, venue, asset_type)` —— 四段一律非 NULL（空值落 `''`）：
SQLite / PG 的 UNIQUE 都把 NULL 视为互不相等，留 NULL 会让唯一键静默失效。

## 与旧表的关系

`watchlist` 的四个字段与两张关联表**保留不删**（回滚用）：迁移脚本把存量元数据**复制**到
本表（纯复制、不删旧数据），读取侧与写入侧逐步切到本表（#3855 第二步）。
"""

from sqlalchemy import Boolean, Column, Date, DateTime, ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import relationship, validates

from app.core.asset_types import normalize_asset_type
from app.core.database import Base, FamilyScopedMixin, PrimaryKeyMixin, TimestampMixin


class AssetMetadata(Base, PrimaryKeyMixin, TimestampMixin, FamilyScopedMixin):
    """一只标的的元数据（持仓 / 自选共用一份）。"""

    __tablename__ = 'asset_metadata'

    symbol = Column(String(50), nullable=False)
    market = Column(String(10), nullable=False, default='')
    venue = Column(String(10), nullable=False, default='')
    asset_type = Column(String(20), nullable=False, default='')
    favorite = Column(Boolean, default=False, comment='特别关注')
    favorite_at = Column(Date, comment='设为特别关注的日期')
    is_pinned = Column(Boolean, default=False, comment='是否置顶')
    pinned_at = Column(DateTime, comment='置顶时间')
    add_reason = Column(String(500), comment='添加自选时的关注理由（持仓侧为「关注理由」）')
    notes = Column(String(2000), comment='投资笔记 / 交易手札')
    next_review_date = Column(Date, comment='下次复盘提醒日期')

    group_links = relationship('AssetMetadataGroup', back_populates='asset', cascade='all, delete-orphan')
    tag_links = relationship('AssetMetadataTag', back_populates='asset', cascade='all, delete-orphan')

    @validates('asset_type')
    def _validate_asset_type(self, key: str, value: str | None) -> str:
        # 业务键列不接受 NULL（NULL 会让唯一键静默失效），空值一律落 ''
        if value in (None, ''):
            return ''
        return normalize_asset_type(value) or ''

    __table_args__ = (
        UniqueConstraint('family_id', 'symbol', 'market', 'venue', 'asset_type', name='uq_asset_metadata_business_key'),
        # 读路径按 symbol 批量取（列表装配用），与提醒规则同款
        Index('ix_asset_metadata_symbol', 'family_id', 'symbol'),
    )


class AssetMetadataGroup(Base, PrimaryKeyMixin):
    """元数据 ↔ 自选分组（分组定义仍复用 `watchlist_groups`，不另立一套）。"""

    __tablename__ = 'asset_metadata_groups'

    metadata_id = Column(Integer, ForeignKey('asset_metadata.id', ondelete='CASCADE'), nullable=False)
    group_id = Column(Integer, ForeignKey('watchlist_groups.id', ondelete='CASCADE'), nullable=False)

    # 属性名不能用 `metadata`：Declarative API 已把 `metadata` 保留给 `Base.metadata`
    asset = relationship('AssetMetadata', back_populates='group_links')

    __table_args__ = (UniqueConstraint('metadata_id', 'group_id', name='uk_asset_metadata_group'),)


class AssetMetadataTag(Base, PrimaryKeyMixin):
    """元数据 ↔ 标签（标签定义仍复用 `watchlist_tag_defs`）。"""

    __tablename__ = 'asset_metadata_tags'

    metadata_id = Column(Integer, ForeignKey('asset_metadata.id', ondelete='CASCADE'), nullable=False)
    tag_id = Column(Integer, ForeignKey('watchlist_tag_defs.id', ondelete='CASCADE'), nullable=False)

    asset = relationship('AssetMetadata', back_populates='tag_links')

    __table_args__ = (UniqueConstraint('metadata_id', 'tag_id', name='uk_asset_metadata_tag'),)
