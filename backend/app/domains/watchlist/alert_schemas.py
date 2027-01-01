# -*- coding: utf-8 -*-
"""自选提醒的入参 Schema。

边界值只在**服务层**校验一次（`watchlist_alert_rules.validate_threshold`），这里只做
「类型 + 明显非法的数」这一层，避免两处各写一套上下限后漂移。`Literal` 让非法类型
在 422 阶段就被拦住，不进业务逻辑。
"""

from typing import Annotated, List, Literal, Optional, Union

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


# ── 批量操作（`POST /api/alerts/batch/`，一次请求 + 一个事务）──
#
# 为什么要有它：抽屉保存此前是 4 个串行 POST，卡片级「全部停用 / 全部启用 / 全部删除」
# 逐条发请求则是 N 次往返（每次都要鉴权）。三种 op 用 `op` 字段做判别联合：
# 非法 `op` / 字段缺失在 schema 层就整批 422，**不静默忽略某条**。


class AlertBatchUpsert(BaseModel):
    """批量 upsert：按业务键新建 / 覆盖一条规则（语义同 `POST /api/alerts/`）。"""

    op: Literal['upsert']
    symbol: str = Field(..., min_length=1, description='标准化代码')
    market: str = Field('', description='市场命名空间（无市场实体给空串）')
    venue: str = Field('', description='EXCHANGE(场内) / OTC(场外)（无实体给空串）')
    asset_type: Optional[str] = Field(None, description='资产类型（小写；服务层归一）')
    alert_type: AlertType
    threshold_value: float = Field(..., gt=0, description='到价：价格（元）；幅度/持有收益率：百分比正数')
    is_active: bool = Field(True, description='是否启用')
    step_pct: Optional[float] = Field(None, gt=0, description='再次提醒步进（百分点，仅持有收益率类）')


class AlertBatchPatch(BaseModel):
    """批量 patch：改阈值 / 启停 / 步进（语义同 `PATCH /api/alerts/<id>/`）。"""

    op: Literal['patch']
    id: int
    threshold_value: Optional[float] = Field(None, gt=0)
    is_active: Optional[bool] = None
    step_pct: Optional[float] = Field(None, gt=0)


class AlertBatchDelete(BaseModel):
    """批量 delete：删除一条规则（语义同 `DELETE /api/alerts/<id>/`）。"""

    op: Literal['delete']
    id: int


#: 判别联合：`op` 决定按哪个模型解析（friendly 的 422 错误也来自这里）。
AlertBatchOperation = Annotated[
    Union[AlertBatchUpsert, AlertBatchPatch, AlertBatchDelete],
    Field(discriminator='op'),
]


class AlertBatchRequest(BaseModel):
    """提醒规则批量操作（一次请求 + 一个事务）。

    上限 64 条：卡片级「全部」与抽屉保存都在个位数量级，64 是「批量但不至于慢」的边界；
    再大就该拆成任务而不是塞进一个请求的事务。
    """

    operations: List[AlertBatchOperation] = Field(..., min_length=1, max_length=64)


# ── 事件提醒（#3982：基金经理变更）──
#
# 与阈值类规则分表分端点：事件**没有阈值也没有窗口**，塞进 `threshold_value` 只会让
# 「阈值这一列真的有业务含义」这个前提失效（见 `services/alerts/events.py`）。

EventType = Literal['MANAGER_CHANGE']


class AlertEventSettingsItem(BaseModel):
    """家庭事件默认开关的一项（按事件类型）。"""

    event_type: EventType
    is_enabled: bool = Field(False, description='该事件是否默认对全部已关注标的生效')


class AlertEventSettingsUpdate(BaseModel):
    items: List[AlertEventSettingsItem] = Field(..., min_length=1, description='要更新的事件类型')


class AlertEventTargetUpdate(BaseModel):
    """逐标的的事件订阅（速览抽屉里那个开关）。

    业务键四段与 `FamilyAlertCreate` 同形；`asset_type` **允许 manager**
    ——「跟的是经理本人」正是事件提醒的目标场景，它不需要报价。
    """

    symbol: str = Field(
        ...,
        min_length=1,
        description='标准化代码（经理为 MGR_<mgr_code>）',  # mgr-prefix-allow: 字段说明文本，非前缀判据
    )
    market: str = Field('', description='市场命名空间（无市场实体给空串）')
    venue: str = Field('', description='EXCHANGE(场内) / OTC(场外)（无实体给空串）')
    asset_type: Optional[str] = Field(None, description='资产类型（小写；服务层归一）')
    event_type: EventType = 'MANAGER_CHANGE'
    is_active: bool = Field(True, description='是否启用（覆盖家庭默认）')
