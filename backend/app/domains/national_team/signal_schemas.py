# -*- coding: utf-8 -*-
"""国家队信号订阅的入参 Schema。

边界只在服务层校验一次（`services/nt_signal/derive.normalize_config`），这里只做
「类型 + 明显非法值」这一层，避免两处各写一套取值域后漂移。
"""

from typing import List, Literal

from pydantic import BaseModel, Field

NtLevel = Literal['P1', 'P2']
NtDirection = Literal['buy', 'sell']


class NtSignalSubscriptionUpdate(BaseModel):
    """更新订阅配置：全量覆盖（缺字段回落默认值）。"""

    is_enabled: bool = Field(False, description='总开关')
    levels: List[NtLevel] = Field(default_factory=lambda: ['P1', 'P2'], description='订阅档位')
    directions: List[NtDirection] = Field(default_factory=lambda: ['buy', 'sell'], description='订阅方向')
    category_ids: List[str] = Field(default_factory=list, description='订阅类别 id；空数组=全部核心类')
