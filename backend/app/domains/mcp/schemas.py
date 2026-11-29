# -*- coding: utf-8 -*-
"""MCP 连接管理请求体（S5c）。

只定义**用户能填的字段**：provider 是代码登记的服务名，绝不接受 URL
（SSRF 红线，见 docs/dev/mcp-connection-management.md §7）。
"""

from typing import List

from pydantic import BaseModel, Field, field_validator


class StaticTokenIn(BaseModel):
    """用户粘贴 API Key（静态凭据型 MCP）。"""

    provider: str = Field(..., min_length=1, max_length=50)
    api_key: str = Field(..., min_length=1, max_length=500)

    @field_validator('provider', 'api_key', mode='before')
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
