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
from typing import Callable, List

from loguru import logger

from app.services.mcp.errors import McpUserTokenMissing

#: 与 tools_mcp / tools_connector 同档：结果上限，防撑爆叙事轮上下文。
RESULT_CAP = 8000
_AUTH_HINT = '这项分析需要先接入对应的数据服务（消耗你自己的调用额度）。请在「数据连接」页连接相应服务后，再问一次。'

# Agent 工具的业务参数 schema（按能力 key 索引；口径以各家 SKILL.md 为准）。
# 只列高频只读分析能力，参数尽量宽松（string/integer），具体口径由上游校验。
_TOOL_PARAMS = {
    'htbr_pcf': {
        'fundCode': {'type': 'string', 'description': 'ETF 代码（6位），如 581090'},
        'beginDate': {'type': 'string', 'description': '区间起点 yyyy-MM-dd（可选）'},
        'endDate': {'type': 'string', 'description': '区间终点 yyyy-MM-dd（可选）'},
    },
    'htbr_index_valuation': {
        'indexObject': {'type': 'string', 'description': '指数内码（如 3145=沪深300，先解析）'},
        'beginDate': {'type': 'string', 'description': '近几个交易日起点，收窄区间取最新估值'},
        'endDate': {'type': 'string', 'description': '近几个交易日终点'},
    },
    'htbr_manager_image': {
        'typeCodes': {'type': 'string', 'description': '管理类型代码，默认 999=全部基金'},
        'personalCodes': {'type': 'string', 'description': '基金经理代码（正整数）'},
    },
    'htbr_manager_viewpoint': {
        'personalCodes': {'type': 'string', 'description': '基金经理代码（正整数）'},
    },
    'efund_etf_screen': {
        'keyword': {'type': 'string', 'description': '关键词（可选）'},
        'sortField': {
            'type': 'string',
            'description': '排序字段：fundScale/changeRate/PETtm/dividendYield/netInflow1M 等',
        },
        'sortOrder': {'type': 'string', 'description': 'asc / desc'},
        'pageSize': {'type': 'integer', 'description': '条数，默认 10'},
    },
    'efund_stock_to_etf': {
        'stockCodes': {'type': 'string', 'description': '重仓股代码，逗号分隔，如 601398,601939'},
    },
    'etfirst_realtime': {
        'type': {'type': 'string', 'description': '列表类型（如 2=ETF）'},
        'pageNo': {'type': 'integer', 'description': '页码，默认 1'},
        'pageSize': {'type': 'integer', 'description': '每页条数，默认 10'},
    },
    'etfirst_market_heat': {},
    'fsfund_list_apis': {},
    'fsfund_schema': {
        'path': {'type': 'string', 'description': '接口名（如 INF_FUND_INFO），先 list_apis'},
    },
}


def _make_executor(capability: str, provider: str) -> Callable[[dict], str]:
    def run(merged: dict) -> str:
        from app.services.etf_connectors.service import invoke_etf

        user_id = merged.get('user_id')
        if not user_id:
            raise McpUserTokenMissing('无法确定当前用户身份，请重新登录后重试', provider=provider)
        params = {k: v for k, v in merged.items() if k in _TOOL_PARAMS.get(capability, {})}
        logger.info('[agent.etf] invoke user_id={} capability={} params={}', user_id, capability, sorted(params))
        try:
            result = invoke_etf(capability, params, user_id=str(user_id))
        except McpUserTokenMissing:
            return json.dumps({'success': False, 'guidance': _AUTH_HINT}, ensure_ascii=False)
        text = json.dumps(result, ensure_ascii=False)
        if len(text) > RESULT_CAP:
            text = text[:RESULT_CAP] + f'\n[结果已截断：完整结果共 {len(text)} 字符]'
        return text

    return run


def install_etf_tools(register: Callable[[str, Callable], None], metadata: List[dict]) -> None:
    """装配：把分析型 ETF 能力的元数据与执行器接进注册表（import 期，不读库）。"""
    from app.services.etf_connectors.service import CAPABILITIES
    from app.services.mcp.token_policy import card_name

    for cap in CAPABILITIES:
        if cap.batchable or cap.key not in _TOOL_PARAMS:
            continue
        props = _TOOL_PARAMS[cap.key]
        metadata.append(
            {
                'name': cap.key,
                'description': f'{cap.summary}（来源：{card_name(cap.provider)}，只读分析）',
                'parameters': {'type': 'object', 'properties': dict(props), 'required': []},
            }
        )
        register(cap.key, _make_executor(cap.key, cap.provider))


__all__ = ['RESULT_CAP', 'install_etf_tools']
