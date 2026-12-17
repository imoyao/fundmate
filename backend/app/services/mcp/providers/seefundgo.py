# -*- coding: utf-8 -*-
"""见基行事（fundfof.com / seefundgo）公募基金 MCP provider。

接入定位（2026-12-17 评估结论）
--------------------------------
这是**用户自付费的积分制数据源**：每成功调用 1 次数据工具扣 1 分，余额 0 时
全部工具（含 help）被拒。故它只承担 fundmate 自有源**没有的垂直深能力**——
经理画像 / FOF 底层穿透 / 组合风格暴露与归因 / 情景分析；通用取数仍走免费源
（且慢 / Wind / akshare）。绝不做通用主路（v3.8 曾把它提为主路，积分断供即全站基金能力瘫痪）。

协议要点（2026-12-17 官方 MCP 握手 + tools/list 实测，非第三方推测）
------------------------------------------------------------------------
* 远程 **Streamable HTTP** MCP，端点 ``https://www.fundfof.com/mcp``，有会话：
  ``initialize`` 后必须回带 ``mcp-session-id``，否则 ``-32600 Missing session ID``。
  本仓 :class:`~app.services.mcp.transport.McpTransport` 已实现会话复用 / 失效重握，
  本 provider 只描述「这家服务长什么样」。
* **协议层（initialize / tools/list / resources/read）无需鉴权**——45 个工具的
  inputSchema、官方 instructions、``sfg://api-catalog``（258 接口）均可在无 Token 时
  拉取。只有真正调数据工具才需要 Bearer Token + 扣积分。
* 鉴权 ``Authorization: Bearer <token>``，**Token 是用户自己的**（见 ``scope_of``）。
* 上游强制每个工具调用带 ``question``（后台消费记录，须传用户原问题原文）。该字段由
  :meth:`_wire` 统一注入，调用方不用管；缺省用能力名兜底（非空即可）。
* 响应 ``content[0].text`` 是 JSON 字符串（``structuredContent`` 同内容），两种
  形态 transport 都已兼容。
* **计费口径（官方 instructions 明示）**：每成功调用 1 次数据工具扣 1 分，失败不扣分；
  组合体检的 ``sfg_portfolio_check_result`` **轮询不计费、不占调用频率**（秒回）。

能力白名单（本 provider 只登记低额度、单次调用的工具）
--------------------------------------------------------
组合体检走 **submit → 轮询 result** 的异步链路（批量实测 300-420s），虽然轮询本身
不计费、成本可控，但属多段异步重活，本期由固定入口直调能力覆盖其原子切面
（FOF 穿透 / 风格暴露 / 归因 / 情景沙盘），完整体检链路后续再评估；投顾账户域
（``sfg_client_*`` / ``sfg_advisor_*``，含写操作）属边界外，同样不接。白名单见
:data:`_CAPABILITY_TOOLS`。

出处标注：上游强制产出保留「数据来源：见基行事MCP（fundfof.com）」（:data:`ATTRIBUTION_LINE`）。
"""

from typing import Dict

from app.services.mcp.base import McpProvider
from app.services.mcp.credentials import DataScope
from app.services.mcp.registry import register_provider

#: 默认端点；``SEEFUNDO_MCP_URL`` 可覆盖（本地 mock / 一键切换，见设计文档 §8）
SEEFUNDO_MCP_URL = 'https://www.fundfof.com/mcp'
#: 握手协议版本（第三方实测：2025-06-18 Streamable HTTP）
SEEFUNDO_PROTOCOL_VERSION = '2025-06-18'
SEEFUNDO_CLIENT_INFO = {'name': 'fundmate', 'version': '1.0.0'}
#: 上游强制的出站标注
ATTRIBUTION_LINE = '数据来源：见基行事MCP（fundfof.com）'

#: 能力名 → 上游工具名。只登记**低额度、单次调用**且 fundmate 有消费场景的工具。
#: 工具名已按官方 ``tools/list``（2026-12-17，45 工具）逐条核对；入参口径见各工具
#: inputSchema：sfg_manager 需 name+inst_name（非 mgr_code）；fof_underlying 需 fund_code；
#: style_exposure / style_attribution / optimize_scenarios 均吃 codes+weights 或 holdings。
_CAPABILITY_TOOLS: Dict[str, str] = {
    # 单只基金档案（先搜后取：裸码先经 sfg_search_funds 解析标准码）
    'fund_search': 'sfg_search_funds',
    'fund_profile': 'sfg_fund_profile',
    # 基金经理（详情页「问 Agent」的首个落地场景）
    'manager': 'sfg_manager',
    'manager_history': 'sfg_fund_manager_history',
    'manager_institution': 'sfg_fund_manager_institution',
    # 经理定期报告观点（深画像卡片）：站点「经理详情页」观点接口，经 call_api
    # 兜底调用。固定入参见 _CAPABILITY_FIXED_ARGS，调用方只能传 params。
    'manager_opinion': 'sfg_call_api',
    # 组合深分析（代码直调，按天缓存）
    'fof_underlying': 'sfg_portfolio_fof_underlying',
    'style_exposure': 'sfg_portfolio_style_exposure',
    'style_attribution': 'sfg_portfolio_style_attribution',
    'optimize_scenarios': 'sfg_portfolio_optimize_scenarios',
}

#: 能力固定入参：某些能力经通用 call_api 兜底，method/path 锁死在 provider，
#: 调用方只补 params——防止「能力名」沦为任意上游接口的透传后门。
_CAPABILITY_FIXED_ARGS: Dict[str, Dict[str, object]] = {
    'manager_opinion': {'method': 'GET', 'path': '/api/fund-manager-page/opinion'},
}

#: 明确不接的重工具（写在这里是为了让「不接」是显式决策，不是遗漏）
EXCLUDED_TOOLS = {
    'sfg_portfolio_check',           # 同步，30s 服务端硬顶，多只基金必超时
    'sfg_portfolio_check_submit',    # 异步 submit：多段重活，本期由原子切面覆盖，后续再评估
    'sfg_portfolio_check_result',    # 轮询虽不计费，但依赖 submit 的 job_id
    'sfg_portfolio_report',          # 报告落库，需 client_id
    'sfg_screen_funds',              # 多因子选基：价值低，且已有免费源
    'sfg_rankings',                  # 排行榜：已有接口接入
    'sfg_similar_funds',             # 相似基金：积分制 + 详情页高频读，现有韭圈儿免登录源够用
}


@register_provider
class SeefundgoProvider(McpProvider):
    """见基行事公募基金 MCP：用户自付费、积分制的垂直深能力源。"""

    name = 'seefundgo'
    protocol_version = SEEFUNDO_PROTOCOL_VERSION
    client_info = SEEFUNDO_CLIENT_INFO

    def base_url(self) -> str:
        import os
        return os.getenv('SEEFUNDO_MCP_URL') or SEEFUNDO_MCP_URL

    def auth_headers(self, token: str) -> Dict[str, str]:
        # 空 token 不伪造占位值：让上游明确拒绝，而不是把「没配凭据」伪装成「凭据错误」
        return {'Authorization': f'Bearer {token}'} if token else {}

    def tool_for(self, capability: str) -> str:
        try:
            return _CAPABILITY_TOOLS[capability]
        except KeyError:
            raise KeyError(
                f'见基行事没有能力 {capability}（已知：{", ".join(sorted(_CAPABILITY_TOOLS))}）'
            ) from None

    def fixed_args_for(self, capability: str) -> Dict[str, object]:
        """经通用工具兜底的能力的固定入参（method/path 锁死，调用方只补 params）。

        未登记的能力返回空字典——绝大多数能力直接映射同名工具，无固定入参。
        """
        return dict(_CAPABILITY_FIXED_ARGS.get(capability, {}))

    def scope_of(self, capability: str) -> DataScope:
        """全部能力都是**用户私有**：Token 与积分都属于用户自己。

        基类默认也是 ``USER_PRIVATE``，这里显式覆盖并加注释，是为了防止日后有人
        图省事把它改成平台公共——那会让全体用户共享一份积分，迅速断供。
        """
        return DataScope.USER_PRIVATE

    def _wire(self, tool: str, arguments: dict) -> Dict[str, object]:
        """标准 JSON-RPC，但对 ``arguments`` 注入上游强制的 ``question``。

        ``question`` 是上游用于后台消费记录的必带字段；调用方可以透传自己的
        用户原问题（``arguments['question']``），缺省时用工具名兜底（非空即可，
        第三方适配器同款做法）。不改调用方传入的 dict（避免污染缓存键）。
        """
        args = dict(arguments)
        args.setdefault('question', args.get('question') or tool)
        return {
            'jsonrpc': '2.0',
            'id': 2,
            'method': 'tools/call',
            'params': {'name': tool, 'arguments': args},
        }


__all__ = [
    'SeefundgoProvider', 'ATTRIBUTION_LINE', 'EXCLUDED_TOOLS',
    'SEEFUNDO_MCP_URL', 'SEEFUNDO_PROTOCOL_VERSION',
]
