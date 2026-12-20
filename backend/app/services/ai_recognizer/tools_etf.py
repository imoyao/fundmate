# -*- coding: utf-8 -*-
"""账本精灵·ETF/指数数据只读工具桥（2026-12-18）。

与 ``tools_connector``（天天基金扫码连接器）同构，但走 ``etf_connectors`` 的
REST + 静态 Key。能力白名单从 ``CAPABILITIES`` 派生：只暴露 ``batchable=False``
的**分析型**能力给 Agent（批量入库型留给后台 job，不进 Agent 工具面）。

额度红线：用户上下文调用（``user_id`` 由 tools.apply_server_context 权威注入）
走 ``resolve_token`` → 用户自己的 Key，烧用户额度；没接就抛 McpUserTokenMissing，
转「请先连接对应服务」引导，绝不回退系统 Key。
"""

import json
from typing import Callable, Dict, List, NamedTuple, Tuple

from loguru import logger

from app.services.ai_recognizer.tool_visibility import ToolVisibility
from app.services.ai_recognizer.tools_mcp_support import user_guidance
from app.services.mcp.errors import McpAuthError, McpUserTokenMissing

#: 与 tools_mcp / tools_connector 同档：结果上限，防撑爆叙事轮上下文。
RESULT_CAP = 8000


class EtfToolSpec(NamedTuple):
    label: str  # 能力全景短标签（与 CONNECTOR_TOOLS 同款派生）
    properties: Dict[str, dict]  # 业务参数 JSON schema（口径以各家 SKILL.md 为准）
    # 可见性：新增工具默认 public；敏感的标注 AGENT_ONLY / INTERNAL（判定见 tool_visibility）。
    visibility: ToolVisibility = ToolVisibility.PUBLIC
    required: Tuple[str, ...] = ()  # 必填参数名（空 = 与既有工具一样全部可选）

    def json_schema(self) -> dict:
        return {
            'type': 'object',
            'properties': dict(self.properties),
            'required': list(self.required),
        }


#: Agent 工具准入真源（key = CAPABILITIES.key，只列非 batchable 的分析型能力）。
#: 工具名/标签/参数的唯一真源：域表、能力全景、评估覆盖都从这里派生，避免多处手抄漂移。
ETF_TOOLS: Dict[str, EtfToolSpec] = {
    'htbr_manager_resolve': EtfToolSpec(
        '华泰经理解析',
        {
            'managerName': {'type': 'string', 'description': '基金经理中文姓名（精确匹配，如 张坤）'},
            'company': {'type': 'string', 'description': '现任公司简称（可选，重名时消歧用，如 易方达基金）'},
        },
        required=('managerName',),
    ),
    'htbr_manager_image': EtfToolSpec(
        '华泰经理评分',
        {
            'typeCodes': {'type': 'string', 'description': '管理类型代码，默认 999=全部基金'},
            'personalCodes': {
                'type': 'string',
                'description': '华泰基金经理代码（正整数，先用 htbr_manager_resolve 按姓名解析；禁用其他平台经理 ID）',
            },
        },
        ToolVisibility.AGENT_ONLY,  # 需华泰 personalCodes，裸点必失败
    ),
    'htbr_manager_viewpoint': EtfToolSpec(
        '华泰经理观点',
        {
            'personalCodes': {
                'type': 'string',
                'description': '华泰基金经理代码（正整数，先用 htbr_manager_resolve 按姓名解析；禁用其他平台经理 ID）',
            }
        },
        ToolVisibility.AGENT_ONLY,  # 同上
    ),
    'efund_etf_screen': EtfToolSpec(
        '易方达ETF筛选',
        {
            'keyword': {'type': 'string', 'description': '关键词（可选）'},
            'sortField': {
                'type': 'string',
                'description': '排序字段：fundScale/changeRate/PETtm/dividendYield/netInflow1M 等',
            },
            'sortOrder': {'type': 'string', 'description': 'asc / desc'},
            'pageSize': {'type': 'integer', 'description': '条数，默认 10'},
        },
    ),
    'efund_stock_to_etf': EtfToolSpec(
        '易方达个股反查ETF',
        {'stockCodes': {'type': 'string', 'description': '重仓股代码，逗号分隔，如 601398,601939'}},
    ),
    'etfirst_realtime': EtfToolSpec(
        '南方实时行情',
        {
            'type': {'type': 'string', 'description': '列表类型（如 2=ETF）'},
            'pageNo': {'type': 'integer', 'description': '页码，默认 1'},
            'pageSize': {'type': 'integer', 'description': '每页条数，默认 10'},
        },
    ),
    'etfirst_market_heat': EtfToolSpec('南方市场热点', {}),
    'fsfund_list_apis': EtfToolSpec('华宝接口清单', {}, ToolVisibility.INTERNAL),  # 连接器自发现元工具
    'fsfund_schema': EtfToolSpec(
        '华宝接口Schema',
        {'path': {'type': 'string', 'description': '接口名（如 INF_FUND_INFO），先 list_apis'}},
        ToolVisibility.INTERNAL,  # 连接器自发现元工具
    ),
}


def _truncate(text: str) -> str:
    if len(text) > RESULT_CAP:
        return text[:RESULT_CAP] + f'\n[结果已截断：完整结果共 {len(text)} 字符]'
    return text


def _make_executor(capability: str, provider: str) -> Callable[[dict], str]:
    def run(merged: dict) -> str:
        from app.services.etf_connectors.base import EtfConnectorAuthError
        from app.services.etf_connectors.service import invoke_etf

        user_id = merged.get('user_id')
        if not user_id:
            raise McpUserTokenMissing('无法确定当前用户身份，请重新登录后重试', provider=provider)
        params = {k: v for k, v in merged.items() if k in ETF_TOOLS.get(capability, EtfToolSpec('', {})).properties}
        logger.info('[agent.etf] invoke user_id={} capability={} params={}', user_id, capability, sorted(params))
        try:
            result = invoke_etf(capability, params, user_id=str(user_id))
        except (McpUserTokenMissing, McpAuthError, EtfConnectorAuthError):
            return user_guidance(provider)
        return _truncate(json.dumps(result, ensure_ascii=False))

    return run


def _make_resolve_executor(provider: str) -> Callable[[dict], str]:
    """华泰经理解析（姓名→personalCode）：缓存优先，未命中调上游并仅对唯一命中落库。"""

    def run(merged: dict) -> str:
        from app.services.ai_recognizer.tool_session import tool_session
        from app.services.etf_connectors import external_id
        from app.services.etf_connectors.base import EtfConnectorAuthError
        from app.services.etf_connectors.service import invoke_etf

        user_id = merged.get('user_id')
        if not user_id:
            raise McpUserTokenMissing('无法确定当前用户身份，请重新登录后重试', provider=provider)
        name = external_id.norm_text(merged.get('managerName'))
        company = external_id.norm_text(merged.get('company'))
        if not name:
            raise ValueError('缺少必填参数: managerName')
        logger.info('[agent.etf] invoke user_id={} capability=htbr_manager_resolve company={}', user_id, company or '-')
        with tool_session() as db:
            cached = external_id.lookup_manager_cache(db, name, company)
        if cached is not None:
            return _truncate(json.dumps(cached, ensure_ascii=False))
        try:
            data = invoke_etf('htbr_manager_resolve', {'managerName': name}, user_id=str(user_id))
        except (McpUserTokenMissing, McpAuthError, EtfConnectorAuthError):
            return user_guidance(provider)
        result = external_id.interpret_manager_resolve(data, name, company)
        if result.get('resolved'):
            with tool_session() as db:
                external_id.store_manager_result(db, result)
        return _truncate(json.dumps(result, ensure_ascii=False))

    return run


def install_etf_tools(register: Callable[[str, Callable], None], metadata: List[dict]) -> None:
    """装配：把分析型 ETF 能力的元数据与执行器接进注册表（import 期，不读库）。"""
    from app.services.etf_connectors.service import CAPABILITIES
    from app.services.mcp.token_policy import card_name

    for cap in CAPABILITIES:
        spec = ETF_TOOLS.get(cap.key)
        if spec is None:
            continue
        # internal 工具（华宝 list_apis/schema）仍进注册表，保持「注册表 → 域表/标签/预算」
        # 派生链完整；它在「模型 prompt 渲染」与「执行入口」两处边界被拦（见 tool_visibility），
        # 不在装配期剔除——否则派生测试断链，且可见性分散在装配处不成单一真源。
        description = f'{cap.summary}（来源：{card_name(cap.provider)}，只读分析）'
        if cap.key == 'htbr_manager_resolve':
            # #3829：模型曾按中文标签编工具名、又猜错引用字段，让「解析成功」的内码喂不进下一步。
            description += (
                '；唯一命中时返回 personalCode 字段，续调 htbr_manager_image / viewpoint 时'
                '在 plan 里写 {"$from_step":0,"path":"personalCode"}，不要猜其他字段名'
            )
        metadata.append(
            {
                'name': cap.key,
                'description': description,
                'parameters': spec.json_schema(),
            }
        )
        runner = (
            _make_resolve_executor(cap.provider)
            if cap.key == 'htbr_manager_resolve'
            else _make_executor(cap.key, cap.provider)
        )
        register(cap.key, runner)


__all__ = ['RESULT_CAP', 'ETF_TOOLS', 'install_etf_tools']
