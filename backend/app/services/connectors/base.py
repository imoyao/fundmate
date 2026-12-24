# -*- coding: utf-8 -*-
"""连接器适配器契约（Ports & Adapters）。

分三层，互不越界：

- **连接定义（ConnectorAdapter）**：上游是谁、怎么登录、能干什么（声明式能力清单）；
- **认证方式（auth_kind）**：``cli_login``（扫码设备密钥）/ ``oauth2`` / ``static_token``，
  差异封装在各适配器/既有 MCP OAuth 编排里；
- **凭据实例**：统一加密落 ``user_mcp_credentials``，按 ``(user_id, provider)`` 隔离。

新增连接器 = 继承 :class:`ConnectorAdapter` + 在 registry 注册一行；公共取数/解析
能力以 :class:`ConnectorCapability` 数据声明，不在代码里写死「只有某几个只读」。
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, Tuple


@dataclass(frozen=True)
class ConnectorCapability:
    """一个声明式能力（对应上游一个 skill/action 或一组动作）。

    ``read_only=False`` 的能力**默认不暴露**：写操作（下单/撤单）必须有显式策略
    开关才可启用；只读能力默认允许接入，由 ``tier`` 决定第一期启用哪些。
    """

    key: str
    label: str
    summary: str
    read_only: bool = True
    tier: str = 'evaluation'  # core / optional / evaluation / excluded
    skill_id: str = ''
    skill_version: str = ''
    actions: Tuple[str, ...] = field(default_factory=tuple)
    #: 应用市场展示分组 / 能力标签（为空时回退 ``label``）——目录从能力声明派生，不再单独维护
    group: str = ''
    tag: str = ''

    @property
    def enabled(self) -> bool:
        """第一期启用判据：只读且属于核心/可选档。"""
        return self.read_only and self.tier in ('core', 'optional')


class ConnectorAdapter(ABC):
    """一家连接器的协议适配器。"""

    provider: str = ''
    name: str = ''
    description: str = ''
    auth_kind: str = ''
    icon_key: str = ''
    capabilities: Tuple[ConnectorCapability, ...] = ()

    @abstractmethod
    def start_login(self, user_id: int, *, callback_url: str = '') -> Dict[str, Any]:
        """发起登录（生成设备密钥/上游会话），返回给前端展示的二维码会话信息。"""

    @abstractmethod
    def poll_login(self, user_id: int, session_id: str) -> Dict[str, Any]:
        """轮询并尝试完成登录（批准后换 token + 加密落凭据）。"""

    @abstractmethod
    def verify(self, user_id: int) -> Dict[str, Any]:
        """校验当前用户连接可用性，返回能力清单摘要。"""
