# -*- coding: utf-8 -*-
"""自选提醒的入参 Schema。

边界值只在**服务层**校验一次（`watchlist_alert_rules.validate_threshold`），这里只做
「类型 + 明显非法的数」这一层，避免两处各写一套上下限后漂移。`Literal` 让非法类型
在 422 阶段就被拦住，不进业务逻辑。
"""

from typing import List, Literal, Optional

from pydantic import BaseModel, Field

AlertType = Literal[
    'PRICE_UP',
    'PRICE_DOWN',
    'CHANGE_PCT',
    'CHANGE_UP',
    'DRAWDOWN',
    'HOLDING_RETURN_UP',
    'HOLDING_RETURN_DOWN',
]
MagnitudeType = Literal['CHANGE_PCT', 'CHANGE_UP', 'DRAWDOWN']


class AlertSettingsItem(BaseModel):
    """家庭默认口径的一项（按类型）。

    到价提醒不在此列：到价线逐标的设，「家庭默认到价」没有语义。
    """

    alert_type: MagnitudeType
    is_enabled: bool = Field(False, description='是否默认对全部自选生效')
    threshold_value: float = Field(..., gt=0, description='默认阈值（百分比正数，5 表示 5%）')
    window_days: Optional[int] = Field(None, ge=5, le=250, description='回看窗口天数（仅回撤类）')


class AlertSettingsUpdate(BaseModel):
    items: List[AlertSettingsItem] = Field(..., min_length=1, description='要更新的类型（按 alert_type 覆盖）')


class WatchlistAlertCreate(BaseModel):
    alert_type: AlertType
    threshold_value: float = Field(..., gt=0, description='到价：价格（元）；幅度/持有收益率：百分比正数')
    is_active: bool = Field(True, description='是否立即启用')
    step_pct: Optional[float] = Field(None, gt=0, description='再次提醒步进（百分点，仅持有收益率类）')


class FamilyAlertCreate(BaseModel):
    """业务键建规则（#3854）：`POST /api/alerts/`。

    业务键四段（symbol / market / venue / asset_type）由调用方给出，**不要求存在自选行**；
    `asset_type` 可空（历史行有无类型的），但经理 / 投顾组合 / 指数会被服务层拒绝
    （它们一辈子取不到报价）。
    """

    symbol: str = Field(..., min_length=1, description='标准化代码')
    market: str = Field('', description='市场命名空间（无市场实体给空串）')
    venue: str = Field('', description='EXCHANGE(场内) / OTC(场外)（无实体给空串）')
    asset_type: Optional[str] = Field(None, description='资产类型（小写；服务层归一）')
    alert_type: AlertType
    threshold_value: float = Field(..., gt=0, description='到价：价格（元）；幅度/持有收益率：百分比正数')
    is_active: bool = Field(True, description='是否立即启用')
    step_pct: Optional[float] = Field(None, gt=0, description='再次提醒步进（百分点，仅持有收益率类）')


class PresetTarget(BaseModel):
    """套用预设模板要套的一只标的（业务键四段，`asset_type` 可空）。"""

    symbol: str = Field(..., min_length=1, description='标准化代码')
    market: str = Field('', description='市场命名空间')
    venue: str = Field('', description='EXCHANGE(场内) / OTC(场外)')
    asset_type: Optional[str] = Field(None, description='资产类型（小写）')


class PresetRule(BaseModel):
    """模板里的一条规则（只有类型与阈值；模板阈值是只读的，不接受覆盖语义）。"""

    alert_type: AlertType
    threshold_value: float = Field(..., gt=0)


class PresetApplyRequest(BaseModel):
    """批量套用预设模板（源 CNB #1877：一次请求 + 一个事务）。

    边界：**只补空缺**——已有同类规则的标的会被跳过（服务层判），前端弹窗提前告知。
    上限 200 只 / 20 条规则：超过就该分批（一次事务里塞几千行是另一种慢）。
    """

    targets: List[PresetTarget] = Field(..., min_length=1, max_length=200)
    rules: List[PresetRule] = Field(..., min_length=1, max_length=20)


class WatchlistAlertUpdate(BaseModel):
    threshold_value: Optional[float] = Field(None, gt=0)
    is_active: Optional[bool] = None
    step_pct: Optional[float] = Field(None, gt=0)
