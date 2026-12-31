# -*- coding: utf-8 -*-
"""站内通知 Schema。"""

from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class NotificationOut(BaseModel):
    """站内通知。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    level: str = Field(..., description='P0 强 / P1 中 / P2 弱')
    category: str = Field(..., description='strategy 策略 / watchlist 自选 / system 系统 / rebalance 调仓')
    title: str = Field(..., description='消息标题（客观陈述，不含投资建议措辞）')
    body: Optional[str] = Field(None, description='消息正文')
    source_type: str = Field(..., description='产生来源，如 allocation_deviation')
    source_key: Optional[str] = Field(None, description='来源业务键（多为标的代码）')
    is_read: bool
    created_at: Optional[str] = Field(None, description='创建时间（ISO，东八区）')
    read_at: Optional[str] = Field(None, description='已读时间（ISO，东八区）')
    # 四要素（设计文档 docs/design/notifications-ia.md §3）：前端只读这四个字段，
    # 不再认识任何业务类别。由 `services/notification/notification_presenter.serialize` 派生。
    kind: str = Field('fyi', description='todo 待办（不进全部已读）/ fyi 提醒')
    action_label: str = Field('', description='落地页按钮文案；空串表示无动作')
    action_path: Optional[str] = Field(None, description='落地页路径；None 表示这条没有可去的地方')
    collapse_count: int = Field(1, description='本条代表了几条（同业务键已折叠）')
    expired: bool = Field(False, description='是否已超过 ttl（过期不计未读，仅归档可见）')
    context: Optional[dict] = Field(
        None,
        description='自选提醒附带的规则/自选/持仓上下文（删除确认条与「不再提醒」用），其余消息为 null',
    )


class NotificationListOut(BaseModel):
    """通知列表 + 未读数 + 首页横栏候选。"""

    items: list[NotificationOut] = Field(default_factory=list)
    total: int = 0
    unread_count: int = 0
    watchlist_alert_unread_count: int = Field(
        0,
        description='未读自选提醒触发组数（只读；与 unread_count 同源，折叠/过期口径一致）',
    )
    counts: dict[str, int] = Field(default_factory=dict, description='三段计数：todo / fyi / archive')
    banner: Optional[NotificationOut] = Field(
        None,
        description='首页横栏候选：当前最高优先级的 1 条未读（P0 优先），无则 None',
    )
