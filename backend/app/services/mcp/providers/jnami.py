# -*- coding: utf-8 -*-
"""金牛银行理财数据 MCP provider（#3410；设计见 ``docs/working-notes/bank-wealth-valuation-design-2026-12-03.md`` §10）。

## 这家服务是什么

``open.jnami.cn`` 的金牛银行理财数据：全市场 **10 万+ 存续理财产品**的产品要素与费率、
历史净值与区间年化、最大回撤、存续规模、同类排名与星级评价。数据来自金牛资产管理研究中心，
**不是**中国理财网官网抓取——后者无授权、无 SLA、DOM 改版即静默少数据，仍然不做（§7）。

它解决两个一期绕不过的缺口：

1. 一期搜索是「用户自己录过的产品库」⇒ 首次录入必须手填 18 位登记编码，多数用户走不到底；
2. 一期强制 ``valuation_mode='balance'``（拿不到净值）⇒ 净值型产品的市值只能停在成本。

## 为什么走 ``PUBLIC_MARKET`` 而不是 ``USER_PRIVATE``

产品目录与净值是**公开市场数据**，不涉用户账户与个人额度，与 ``wind_fund``
（基金净值 / 档案）同档，按 ``credentials._TOKEN_ENV`` 取系统 Token。若落到
``USER_PRIVATE``，每个用户都要自己去金牛注册、充值、粘贴 Key——等于把功能做成极客专用。

## 能力表只登记**有下游消费方**的（照 ``wind_fund_data.py`` 的纪律）

上游有 13 个工具，但「能调」不等于「该接」。这里只登记二期有明确落点的三个：

- ``product_search`` / ``product_detail`` → ``query_product``：首次录入搜索 + 详情页；
- ``product_nav`` → ``query_product_nav``：净值序列（nav 估值，J4）。

``query_product_rating`` / ``query_announcements`` / ``query_wide_daily`` 等留白：
等 J3 的详情页或批量 job 真的读它们时再登记，不要把「能调」当成「该接」。

## 地址与鉴权：不猜（#2516 的教训）

- ``JNAMI_MCP_URL`` 未设置 ⇒ :class:`JnamiEndpointMissing` **当场抛出并点名变量**，
  不写「看起来像」的默认值。猜错的失效形态是 DNS / WAF 报错，而现场会去查网络与鉴权，
  真正原因却是「地址没配」——这类「拿不到输入却给一个像样的结论」在本仓被反复拉黑。
- 鉴权头按 MCP 生态最常见形态写 ``Authorization: Bearer``。**头名尚未经真机确认**
  （平台公开页只给了 URL，没给安装配置示例）：若上游要求 ``X-API-Key: <key>``，
  只需改 :meth:`auth_headers` 一处 + 对应单测，不牵动传输层。

## 两步调用（成本约束，接之前必须知道）

``query_product_nav`` 只认金牛内部 ``F_ID``（整数），登记编码到 ``F_ID`` 的映射只能由
``query_product`` 给。故**每次净值同步至少 2 次计费调用**（0.1 分/次）；
缓存键必须同时存 ``reg_code`` 与 ``F_ID``，否则每次都要重新换码。
"""

import os
from typing import Any, Dict, Tuple

from app.services.mcp.base import McpProvider
from app.services.mcp.credentials import DataScope
from app.services.mcp.errors import McpBadResponse
from app.services.mcp.registry import register_provider

#: 服务地址（必填，无默认值；理由见模块 docstring「不猜」）
JNAMI_MCP_URL_ENV = 'JNAMI_MCP_URL'

#: MCP 协议版本（保守取 2024-11-05：当前生态覆盖最广）。平台若只支持 2025-03-26，
#: 真机握手会直接暴露，届时改这一处即可——不在没有证据时先写成新版本。
JNAMI_PROTOCOL_VERSION = '2024-11-05'

#: 能力名 → 上游工具名（只登记**有下游消费方**的，理由见模块 docstring）
_CAPABILITY_TOOLS: Dict[str, str] = {
    # 首次录入搜索 + 产品详情（同一个工具：名称模糊 / 登记编码精确）
    'product_search': 'query_product',
    'product_detail': 'query_product',
    # 净值序列（按 F_ID 取；F_ID 需先用 query_product 换）
    'product_nav': 'query_product_nav',
}


class JnamiEndpointMissing(McpBadResponse):
    """未配置 ``JNAMI_MCP_URL``（本地配置缺失，不是服务故障）。

    继承 :class:`McpBadResponse` 而不是新增 ``McpErrorKind``：错误种类是
    ``mcp_call_logs.error_kind`` 的落库契约（8 类），加第 9 类会破坏存量数据可读性
    （与 ``WindEndpointMissing`` 同一取舍）。
    """


@register_provider
class JnamiProvider(McpProvider):
    """金牛银行理财数据：公开市场数据（产品目录 / 要素 / 净值）。"""

    name = 'jnami'
    protocol_version = JNAMI_PROTOCOL_VERSION
    client_info = {'name': 'fundmate', 'version': '1.0.0'}

    def base_url(self) -> str:
        url = (os.getenv(JNAMI_MCP_URL_ENV) or '').strip()
        if not url:
            raise JnamiEndpointMissing(f'未设置环境变量 {JNAMI_MCP_URL_ENV}', provider=self.name)
        return url

    def auth_headers(self, token: str) -> Dict[str, str]:
        """空 token 不发 ``Authorization`` 头（不把「没配凭据」伪装成「凭据错误」）。

        头名待真机确认，理由见模块 docstring；改的时候连单测一起改。
        """
        return {'Authorization': f'Bearer {token}'} if token else {}

    def tool_for(self, capability: str) -> str:
        try:
            return _CAPABILITY_TOOLS[capability]
        except KeyError:
            known = ', '.join(sorted(_CAPABILITY_TOOLS))
            raise KeyError(f'金牛银行理财没有能力 {capability}（已知：{known}）') from None

    def scope_of(self, capability: str) -> DataScope:
        """已登记能力一律公开市场数据，用系统 Token。

        未知能力落到基类默认 ``USER_PRIVATE``（响亮失败：抛 ``McpUserTokenMissing``），
        而不是悄悄烧系统额度（设计文档 §5.1）。
        """
        return DataScope.PUBLIC_MARKET if capability in _CAPABILITY_TOOLS else DataScope.USER_PRIVATE

    def _wire(self, tool: str, arguments: dict) -> Dict[str, Any]:
        """标准 JSON-RPC ``tools/call``：本服务直连工具，**没有**二级网关。"""
        return McpProvider._wire(self, tool, arguments)

    # ── 能力清单（探针与报错文案的读者）──
    @classmethod
    def capabilities(cls) -> Tuple[str, ...]:
        return tuple(sorted(_CAPABILITY_TOOLS))

    @classmethod
    def read_only_tool_names(cls) -> Tuple[str, ...]:
        """本 provider 允许被人工探针调用的工具集合（全是只读查询，无写接口）。"""
        return tuple(sorted(set(_CAPABILITY_TOOLS.values())))
