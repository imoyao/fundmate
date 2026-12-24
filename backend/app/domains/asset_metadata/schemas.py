# -*- coding: utf-8 -*-
"""资产元数据入参（#3855）。字段全部可选：**只改传入的**，不传即不动。"""

from datetime import date
from typing import List, Optional

from pydantic import BaseModel, Field


class AssetMetadataUpsert(BaseModel):
    """按业务键写元数据：`PUT /api/asset-metadata/`。

    业务键四段由调用方给出（与提醒规则同一套），**不要求存在自选行**；
    `group_ids` / `tag_ids` 是整组替换语义（传空列表即清空，不传则不动）。
    """

    symbol: str = Field(..., min_length=1, description='标准化代码')
    market: str = Field('', description='市场命名空间（无市场实体给空串）')
    venue: str = Field('', description='EXCHANGE(场内) / OTC(场外)（无实体给空串）')
    asset_type: Optional[str] = Field(None, description='资产类型（小写；服务层归一）')
    favorite: Optional[bool] = Field(None, description='特别关注')
    is_pinned: Optional[bool] = Field(None, description='是否置顶')
    notes: Optional[str] = Field(None, max_length=2000, description='投资笔记 / 交易手札')
    add_reason: Optional[str] = Field(None, max_length=500, description='关注理由')
    next_review_date: Optional[date] = Field(None, description='下次复盘提醒日期')
    group_ids: Optional[List[int]] = Field(None, description='分组 id（整组替换；空数组即清空）')
    tag_ids: Optional[List[int]] = Field(None, description='标签 id（整组替换；空数组即清空）')
