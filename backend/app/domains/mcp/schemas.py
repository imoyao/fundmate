# -*- coding: utf-8 -*-
"""MCP 连接管理请求体（S5c）。

只定义**用户能填的字段**：provider 是代码登记的服务名，绝不接受 URL
（SSRF 红线，见 docs/dev/mcp-connection-management.md §7）。
"""

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, field_validator


class StaticTokenIn(BaseModel):
    """用户粘贴 API Key（静态凭据型 MCP）；IMA 额外需要 Client ID。"""

    provider: str = Field(..., min_length=1, max_length=50)
    api_key: str = Field(..., min_length=1, max_length=500)
    client_id: str = Field(default='', max_length=200)

    @field_validator('provider', 'api_key', 'client_id', mode='before')
    @classmethod
    def _strip(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


class OAuthBeginIn(BaseModel):
    """发起浏览器授权（OAuth2 授权码型 MCP）。"""

    provider: str = Field(..., min_length=1, max_length=50)

    @field_validator('provider', mode='before')
    @classmethod
    def _strip(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


class SyncAccountIn(BaseModel):
    """同步所选的一个账户：组键 + 账户 id（都来自账户发现的真实返回，不收自由文本）。"""

    group: str = Field(..., min_length=1, max_length=30)
    id: str = Field(..., min_length=1, max_length=100)


class SyncIn(BaseModel):
    """发起一次对账（#3304）。``accounts`` 非空由 pydantic 强制——不选账户在
    请求体校验层就被拒，这是「双层校验」的 API 侧第一层；工具由所选账户的组
    在服务层推导（``sync_flow.tool_for_accounts``），前端不传工具名。
    ``ledger_id`` 是比对落点（#3315 阶段②，同时作为绑定）：服务层校验归属。

    没有 ``force`` 了（2026-11-29）：对账**不写账本**，也就不存在「低置信仍要导入」
    这条路。低置信只意味着「需要人确认」，确认动作是去核对，不是强行落库。"""

    accounts: List[SyncAccountIn] = Field(..., min_length=1)
    ledger_id: int = Field(..., gt=0)


class BindLinkIn(BaseModel):
    """绑定/换绑：上游账户 → 本地账本（连接详情抽屉的显式绑定入口）。

    ``group`` 与 ``upstream_account_id`` 都是上游账户发现的真实返回，不收自由文本；
    ``ledger_id`` 在服务层再校验家庭归属（越权 422，不给 403 泄露账本存在）。
    同键再次提交即改绑（服务层唯一键 upsert 覆盖落点与权威方向）。
    """

    group: str = Field(..., min_length=1, max_length=30)
    upstream_account_id: str = Field(..., min_length=1, max_length=100)
    ledger_id: int = Field(..., gt=0)

    @field_validator('group', 'upstream_account_id', mode='before')
    @classmethod
    def _strip(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


class FlowPreviewIn(BaseModel):
    """流水同步预览（#3326）：一个账户 + 一个落点账本 + 一种模式。

    ``account_name`` 只做落库行的「所属账户」文本（用户在交易记录里认得出是哪
    个账户导的）；真正的账户归属判定用 ``account.group/id``，不收自由文本。
    ``mode='opening'`` 时 ``start`` / ``end`` 无意义（期初建仓只有一个日期）。
    """

    account: SyncAccountIn
    account_name: str = Field('', max_length=100)
    ledger_id: int = Field(..., gt=0)
    mode: str = Field('history', pattern='^(history|opening)$')
    as_of: Optional[str] = Field(None, max_length=10)
    start: Optional[str] = Field(None, max_length=10)
    end: Optional[str] = Field(None, max_length=10)


class FlowCommitIn(BaseModel):
    """流水落库（#3326）：用户勾选后的预览行原样回传。

    行内容不做逐字段白名单 —— 但 ``ledger_id`` 必须逐行校验归属（服务层），
    否则用户可以把流水写进别人的账本。
    """

    rows: List[dict] = Field(..., min_length=1)


class FlowDetailRefreshIn(BaseModel):
    """手动重拉单笔流水详情：错误行携带的上游原始字段回传。

    只收上游流水原始字段（``tradeId`` / ``tradeType`` / ``tradeTime`` 等，由预览行
    ``raw`` 原样带回）；重拉走当前用户已连接的凭据，不收凭据本身，也没有账本落点。
    """

    trade: Dict[str, Any] = Field(..., min_length=1)
