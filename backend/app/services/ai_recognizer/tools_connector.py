# -*- coding: utf-8 -*-
"""账本精灵·天天基金只读分析工具桥（2026-12-16）。

为什么单独一层
--------------
天天基金 skill 走 ``services/connectors`` 体系（``ttskill`` 自建网关协议），不是
MCP JSON-RPC，进不了 ``tools_mcp`` 的「tools/list 采样 → 白名单 → 懒装载」链路。
这里把它包装成 Agent 可调用的只读工具：元数据进 ``TOOLS_METADATA``（模型看得见、
plan 校验认），执行闭包走 ``TtfundConnector.invoke_analysis``。

额度红线（用户反复强调）
------------------------
这些 skill 的配额绑在**用户自己的天天基金账号**（300/500 次每日）。执行闭包从
``server_ctx`` 拿 ``user_id``（由 tools.apply_server_context 权威注入，模型伪造会被
剔除），调 ``invoke_analysis(user_id, ...)`` → ``_credential(user_id)`` 读该用户扫码
凭证。**绝不回退平台凭证、绝不串用他人额度**；未接入时 ConnectorAuthError 转成
明确的「请先接入天天基金」引导，身为工具成功返回让叙事轮转述给用户。

能力范围（用户拍板）
--------------------
只暴露**只读分析类** evaluation skill（单基金分析/股票分析/市场分析等）。账户类
（ACCOUNT_HOLDING / TRADE_QUERY / FAVOR_ZX）是数据同步专用，Agent 不碰。

参数契约来源
------------
2026-12-16 用已接入凭证实测 ``GET /openapi/skill/docs``，从每个 skill 的 markdown
「请求参数说明」表逐条固化（该表是上游对外契约真源）。``skill_id`` / ``_skill_version``
/ ``action`` 由代码注入，不暴露给模型。
"""

import json
from typing import Callable, Dict, List, NamedTuple, Tuple

from loguru import logger

from app.services.ai_recognizer.tool_visibility import ToolVisibility
from app.services.connectors.errors import ConnectorAuthError, ConnectorError

#: 与 tools_mcp 同档：净值历史一次可能数千行，不截断撑爆叙事轮上下文。
RESULT_CAP = 8000
#: 未接入时返回给模型转述的引导文案（不是错误，避免整轮失败）。
_AUTH_HINT = (
    '这项分析需要先接入你自己的天天基金账号（消耗你自己的调用额度）。'
    '请在「账户连接」页用天天基金 App 扫码授权后再问一次。'
)


class ConnectorToolSpec(NamedTuple):
    skill_id: str  # 上游 skill 真名
    label: str  # 能力全景短标签
    summary: str  # 给模型的一句话语义
    properties: Dict[str, dict]  # 业务参数 JSON schema（不含 skill_id/version/action）
    required: Tuple[str, ...]
    one_of: Tuple[str, ...] = ()  # 「至少传一项」的参数组
    # 可见性：新增工具默认 public；敏感的标注 AGENT_ONLY / INTERNAL（判定见 tool_visibility）。
    visibility: ToolVisibility = ToolVisibility.PUBLIC


#: 白名单（准入真源）。增删条目只改这里：域表 / 标签 / 全景都从这里派生。
CONNECTOR_TOOLS: Dict[str, ConnectorToolSpec] = {
    'ttfund_fund_detail': ConnectorToolSpec(
        'TTFUND_BASE_INFOS',
        '天天基金详情',
        '单只基金的核心资料与关键指标（公司/类型/净值/风险等级/费率/阶段收益/最大回撤）',
        {
            'fcode': {'type': 'string', 'description': '基金代码，优先直查，例如 000006'},
            'fund_name': {'type': 'string', 'description': '基金名称，缺少 fcode 时用于模糊搜索解析代码'},
            'nav_range': {
                'type': 'string',
                'description': '净值历史范围：y=近一月/3y=近三月/6y=近六月/n=近一年/2n=近两年/3n=近三年/ln=成立以来，默认 n',
            },
        },
        (),
        ('fcode', 'fund_name'),
    ),
    'ttfund_nav_history': ConnectorToolSpec(
        'TTFUND_NAV_INFO',
        '天天基金净值',
        '单只基金的历史净值序列（单位净值/累计净值/日涨跌）',
        {
            'fund_id': {'type': 'string', 'description': '基金代码或基金名称，例如 018036、华夏核心成长混合C'},
            'range': {
                'type': 'string',
                'description': '净值历史范围：y=近一月/3y=近三月/6y=近六月/n=近一年/2n=近两年/3n=近三年/ln=成立以来，默认 n',
            },
        },
        ('fund_id',),
    ),
    'ttfund_fund_holdings': ConnectorToolSpec(
        'TTFUND_HOLDING_INFO',
        '天天基金重仓',
        '单只基金披露的重仓股/重仓债与资产配置、行业配置',
        {
            'fund_id': {'type': 'string', 'description': '基金代码（6位）或基金名称'},
            'report_period': {'type': 'string', 'description': '指定报告期 YYYY-MM-DD，多个用英文逗号分隔'},
            'period_mode': {'type': 'string', 'description': '报告期模式：latest/specified/recent_5y，默认 latest'},
            'holding_type': {'type': 'string', 'description': '持仓展示类型：stock/bond/all，默认 all'},
        },
        ('fund_id',),
    ),
    'ttfund_manager': ConnectorToolSpec(
        'TTFUND_MANAGER_INFO',
        '天天基金经理',
        '基金经理画像（从业经历/管理规模/代表基金/业绩与风险指标）',
        {
            'manager_id': {'type': 'string', 'description': '基金经理代码，优先直查'},
            'manager_name': {'type': 'string', 'description': '基金经理姓名，缺少 manager_id 时用于解析代码'},
        },
        (),
        ('manager_id', 'manager_name'),
    ),
    'ttfund_stock_quote': ConnectorToolSpec(
        'TTFUND_STOCK_PRICE_QUERY',
        '天天股价',
        '个股当前行情（现价/涨跌/开高低/成交量额/涨跌停价，含风险提示）',
        {
            'query': {'type': 'string', 'description': '股票名称或代码关键词，例如 东方财富、300059'},
        },
        ('query',),
    ),
    'ttfund_search': ConnectorToolSpec(
        'TTFUND_SEARCH',
        '天天统一搜索',
        '按关键词搜索基金/指数/基金经理/投顾策略，用于确定精确标识后再深入分析',
        {
            'query': {'type': 'string', 'description': '搜索关键词：基金/指数/基金经理/投顾策略名称'},
            'search_type': {
                'type': 'string',
                'description': '搜索类型：fund/index/manager/strategy',
                'enum': ['fund', 'index', 'manager', 'strategy'],
            },
            'page_index': {'type': 'integer', 'description': '页码，默认 1'},
            'page_size': {'type': 'integer', 'description': '每页条数，默认 10'},
        },
        ('query', 'search_type'),
    ),
}


def _make_executor(spec: ConnectorToolSpec) -> Callable[[dict], str]:
    """生成工具执行闭包（签名与自有工具一致：merged → data JSON 字符串）。"""

    def run(merged: dict) -> str:
        # 调用时解析 registry：便于测试替换、避免 import 期绑定真实 connector
        from app.services.connectors.registry import get_connector

        user_id = merged.get('user_id')
        if not user_id:
            # 没有服务端注入的身份：绝不猜、绝不回退平台凭证
            raise ConnectorAuthError('无法确定当前用户身份，请重新登录后重试')

        # 「至少传一项」契约：模型两个都没填时给可照做的错误，而不是打上游
        if spec.one_of and not any(merged.get(k) for k in spec.one_of):
            raise ConnectorError(f'至少需要填写一个参数：{" / ".join(spec.one_of)}')

        fields = {k: merged[k] for k in spec.properties if k in merged}
        conn = get_connector('ttfund')
        # 审计留痕：谁（user_id）在何时调了哪个 skill（走自己的配额）。
        # 不落 mcp_call_logs（那张表无 user_id 列且属 MCP 体系）；connector 调用
        # 以结构化日志归属，避免为一列 user_id 引入 migration。
        logger.info('[agent.connector] invoke user_id={} skill={} fields={}', user_id, spec.skill_id, sorted(fields))
        try:
            result = conn.invoke_analysis(int(user_id), spec.skill_id, fields)
        except ConnectorAuthError:
            # 未接入 / 授权过期：作为成功信封返回引导，叙事轮转述给用户
            return json.dumps({'success': False, 'guidance': _AUTH_HINT}, ensure_ascii=False)
        text = json.dumps(result, ensure_ascii=False)
        if len(text) > RESULT_CAP:
            text = text[:RESULT_CAP] + f'\n[结果已截断：完整结果共 {len(text)} 字符]'
        return text

    return run


def install_connector_tools(register: Callable[[str, Callable], None], metadata: List[dict]) -> None:
    """装配：把分析类 skill 的元数据与执行器接进注册表（import 期，不读库、不碰凭证）。"""
    for name, spec in CONNECTOR_TOOLS.items():
        metadata.append(
            {
                'name': name,
                'description': f'{spec.summary}（来源：天天基金，只读分析）',
                'parameters': {'type': 'object', 'properties': dict(spec.properties), 'required': list(spec.required)},
            }
        )
        register(name, _make_executor(spec))


__all__ = [
    'CONNECTOR_TOOLS',
    'RESULT_CAP',
    'ConnectorToolSpec',
    'install_connector_tools',
]
