# -*- coding: utf-8 -*-
"""MCP 服务 / 动作元数据的代码目录与读写（应用市场的数据源）。

两张表都是服务级共享数据（无 ``user_id``）：``mcp_providers`` 描述一家服务，
``mcp_provider_actions`` 描述它给用户看的能力动作。``auth_types`` 用 JSON 数组
文本存储：一个服务可以同时声明 OAuth 与 API Key，一个动作可以声明自己是其中
哪几种方式可用（空表示继承服务）。取值集合由本模块收口，seed 保证合法。

``mcp_provider_tools`` 是 tools/list 的采样事实，**不是**动作清单；这里只按
``tool_name`` 给动作打「已采样」标记，界面据此区分产品定义与上游现状。
"""

import json
from typing import Any, Dict, List

from app.core.db_factory import user_session_factory
from app.models.mcp_provider import McpProvider
from app.models.mcp_provider_action import McpProviderAction
from app.services.mcp.tools_catalog import list_tools

AUTH_TYPES = ('oauth2', 'static_token', 'cli_login')
_VALID_AUTH_TYPES = frozenset(AUTH_TYPES)

#: 产品维护的目录常量；启动时幂等写入两张表。新增服务 / 动作只动这里。
PROVIDER_CATALOG: List[Dict[str, Any]] = [
    {
        'provider': 'tzzb',
        'name': '同花顺投资账本',
        'description': '账户、持仓、盈亏与资金流水（只读）',
        'icon_key': 'tzzb',
        'auth_types': ['oauth2'],
        'preferred_auth_type': 'oauth2',
        'supports_sync': True,
        'sort_order': 10,
        'actions': [
            {
                'action_key': 'promptAccountSelection',
                'name': '选择同步账户',
                'summary': '拉取你在同花顺的账户清单，数据同步前先在这里选账户',
                'capability_group': '账户与持仓',
                'capability_tag': '账户管理',
                'tool_name': 'promptAccountSelection',
            },
            {
                'action_key': 'queryStockPosition',
                'name': '股票持仓',
                'summary': '股票账户的持仓明细与总资产',
                'capability_group': '账户与持仓',
                'capability_tag': '持仓对账',
                'tool_name': 'queryStockPosition',
            },
            {
                'action_key': 'queryClearedPosition',
                'name': '已清仓记录',
                'summary': '股票账户的历史清仓记录',
                'capability_group': '账户与持仓',
                'capability_tag': '清仓周期',
                'tool_name': 'queryClearedPosition',
            },
            {
                'action_key': 'queryFundAccount',
                'name': '基金账户持仓',
                'summary': '基金账户的汇总资产与持仓明细',
                'capability_group': '账户与持仓',
                'capability_tag': '账户管理',
                'tool_name': 'queryFundAccount',
            },
            {
                'action_key': 'queryFundHoldingReturns',
                'name': '基金持有收益',
                'summary': '基金持仓的日、周、月、年与累计收益',
                'capability_group': '盈亏分析',
                'capability_tag': '收益分析',
                'tool_name': 'queryFundHoldingReturns',
            },
            {
                'action_key': 'queryPnlSummary',
                'name': '盈亏汇总',
                'summary': '一段时间内的资产变化、总盈亏和收益率，可对比大盘',
                'capability_group': '盈亏分析',
                'capability_tag': '盈亏分析',
                'tool_name': 'queryPnlSummary',
            },
            {
                'action_key': 'queryDayProfitSummary',
                'name': '当日盈亏明细',
                'summary': '某个交易日里每只股票、基金的盈亏',
                'capability_group': '盈亏分析',
                'capability_tag': '每日收益',
                'tool_name': 'queryDayProfitSummary',
            },
            {
                'action_key': 'queryDayCalendarSummary',
                'name': '每日盈亏日历',
                'summary': '按月查看每天的盈亏走势和品种明细',
                'capability_group': '盈亏分析',
                'capability_tag': '收益日历',
                'tool_name': 'queryDayCalendarSummary',
            },
            {
                'action_key': 'queryMonthCalendarSummary',
                'name': '月度盈亏日历',
                'summary': '按年查看每个月的盈亏走势和品种明细',
                'capability_group': '盈亏分析',
                'capability_tag': '收益日历',
                'tool_name': 'queryMonthCalendarSummary',
            },
            {
                'action_key': 'queryMoneyHistory',
                'name': '资金流水',
                'summary': '股票账户的资金交易流水明细',
                'capability_group': '资金流水',
                'capability_tag': '交易对账',
                'tool_name': 'queryMoneyHistory',
            },
            {
                'action_key': 'queryFundSummaryHistory',
                'name': '基金交易流水',
                'summary': '基金账户的历史交易流水',
                'capability_group': '资金流水',
                'capability_tag': '交易对账',
                'tool_name': 'queryFundSummaryHistory',
            },
            {
                'action_key': 'queryAssetChangeSummary',
                'name': '资金变动',
                'summary': '某段时间内股票、基金账户的资金进出汇总',
                'capability_group': '资金流水',
                'capability_tag': '交易对账',
                'tool_name': 'queryAssetChangeSummary',
            },
            {
                'action_key': 'queryFundFeeRate',
                'name': '基金费率',
                'summary': '基金申购、赎回的费率查询',
                'capability_group': '行情辅助',
                'capability_tag': '行情辅助',
                'tool_name': 'queryFundFeeRate',
            },
            {
                'action_key': 'queryFundConfirmNav',
                'name': '基金确认净值',
                'summary': '申购、赎回确认日的基金单位净值',
                'capability_group': '行情辅助',
                'capability_tag': '行情辅助',
                'tool_name': 'queryFundConfirmNav',
            },
            {
                'action_key': 'queryStockMarketRemark',
                'name': '行情备注',
                'summary': '你在同花顺里记录的股票行情备注',
                'capability_group': '行情辅助',
                'capability_tag': '行情辅助',
                'tool_name': 'queryStockMarketRemark',
            },
        ],
    },
    {
        'provider': 'qieman',
        'name': '且慢',
        'description': '市场温度与投顾组合数据',
        'icon_key': 'qieman',
        # 两种认证并存：OAuth 走浏览器授权，API Key 是显式次入口
        'auth_types': ['oauth2', 'static_token'],
        'preferred_auth_type': 'oauth2',
        'supports_sync': False,
        'sort_order': 20,
        'actions': [
            {
                'action_key': 'latestQuotations',
                'name': '市场温度',
                'summary': '且慢平台公开的市场温度数据',
                'capability_group': '行情辅助',
                'capability_tag': '',
                'tool_name': 'GetLatestQuotations',
            },
            {
                'action_key': 'strategyDetails',
                'name': '投顾组合概览',
                'summary': '组合概览与风险收益指标',
                'capability_group': '投顾组合',
                'capability_tag': '',
                'tool_name': 'GetStrategyDetails',
            },
            {
                'action_key': 'strategyComposition',
                'name': '投顾组合持仓',
                'summary': '组合当前的基金级持仓',
                'capability_group': '投顾组合',
                'capability_tag': '',
                'tool_name': 'BatchGetStrategiesComposition',
            },
            {
                'action_key': 'portfolioNav',
                'name': '组合净值走势',
                'summary': '组合成立以来的日频净值序列',
                'capability_group': '投顾组合',
                'capability_tag': '',
                'tool_name': 'GetPortfolioNavHistoryV2',
            },
        ],
    },
    {
        # 万得（2026-12-18，源 issue #1679）：**用户自带 Token** 的服务。
        # 同一张 Bearer 对各 vserver 都有效（见 credentials._TOKEN_ENV 注释），
        # 但连接页只上架 ``wind`` 一张卡（分域别名由 token_policy.credential_key 折叠）。
        # auth 只支持粘贴 API Key：万得没有浏览器 OAuth 授权端点，不伪造一个。
        'provider': 'wind',
        'name': '万得',
        'description': 'Wind 行情与基金/指数/股票数据（用你自己的 Wind Token）',
        'icon_key': 'wind',
        'auth_types': ['static_token'],
        'preferred_auth_type': 'static_token',
        'supports_sync': False,
        'sort_order': 40,
        'actions': [
            {
                'action_key': 'index_valuation',
                'name': '指数估值',
                'summary': '指数成份股加权 PE/PB/股息率与历史分位',
                'capability_group': '指数数据',
                'capability_tag': '',
                'tool_name': 'get_index_fundamentals',
            },
            {
                'action_key': 'index_kline',
                'name': '指数日K',
                'summary': '指数区间日K点位序列（宽基/行业指数）',
                'capability_group': '指数数据',
                'capability_tag': '',
                'tool_name': 'get_index_kline',
            },
            {
                'action_key': 'fund_holdings',
                'name': '基金持仓',
                'summary': '基金披露持仓与资产类别构成（重仓股/重仓债/FOF）',
                'capability_group': '基金数据',
                'capability_tag': '',
                'tool_name': 'get_fund_holdings',
            },
            {
                'action_key': 'fund_info',
                'name': '基金档案',
                'summary': '基金产品档案（类型风格/跟踪指数/费率/经理）',
                'capability_group': '基金数据',
                'capability_tag': '',
                'tool_name': 'get_fund_info',
            },
            {
                'action_key': 'stock_valuation',
                'name': '个股基本面',
                'summary': '个股财务与估值指标（PE/PB/成长）',
                'capability_group': '股票数据',
                'capability_tag': '',
                'tool_name': 'get_stock_fundamentals',
            },
            {
                'action_key': 'stock_industry',
                'name': '个股档案',
                'summary': '个股公司身份与分类档案（简称/板块/行业）',
                'capability_group': '股票数据',
                'capability_tag': '',
                'tool_name': 'get_stock_basicinfo',
            },
        ],
    },
    {
        # IMA（#4133 / #4139，设计稿 §9.12）：账号级 Client ID + API Key 静态凭证，
        # 目录只负责上架与能力展示；真实读取边界由后端 IMA_ALLOWED_KNOWLEDGE_BASE_IDS 白名单
        # 与 ima_client.assert_allowed_kb 执行（前端隐藏不是安全边界）。
        'provider': 'ima',
        'name': 'IMA 知识库',
        'description': (
            '连接你自己的 IMA 账号，仅在后端白名单知识库内读取研究原文与显式镜像原始链接。'
            'IMA 授权为账号级，无法按库收窄；我们保留权威副本，断开不删研究记录与判断快照。'
        ),
        'icon_key': 'ima',
        'auth_types': ['static_token'],
        'preferred_auth_type': 'static_token',
        'supports_sync': False,
        'sort_order': 60,
        'actions': [
            {
                'action_key': 'ima_kb_read',
                'name': '白名单库原文读取',
                'summary': '只从后端白名单知识库取原文，经研究档案解析落库为素材',
                'capability_group': '研究资料',
                'capability_tag': '',
                'tool_name': '',
            },
            {
                'action_key': 'ima_mirror',
                'name': '显式镜像到我的 IMA',
                'summary': '仅在勾选同步后把素材原始 URL 单向镜像到白名单平铺库，不上传摘要与判断快照',
                'capability_group': '研究资料',
                'capability_tag': '',
                'tool_name': '',
            },
        ],
    },
]


def _connector_entries() -> List[Dict[str, Any]]:
    """把已注册连接器派生为目录条目（动作 = 当前已启用的只读能力）。

    连接器展示元数据只登记一处：适配器字段 + ``ConnectorCapability`` 声明。新增一家
    连接器或调整能力 tier，应用市场自动跟随，不必再改这份清单；写操作能力
    （``read_only=False``）与未启用 tier 不进入动作面。
    """
    # 函数内导入：连接器包依赖 MCP 凭据层，放模块顶层容易在启动导入期互相拉起
    from app.services.connectors import connector_names, get_connector
    from app.services.connectors.actions import supports_account_sync

    entries: List[Dict[str, Any]] = []
    for offset, provider in enumerate(connector_names()):
        adapter = get_connector(provider)
        actions = [
            {
                'action_key': cap.key,
                'name': cap.label,
                'summary': cap.summary,
                'capability_group': cap.group or cap.label,
                'capability_tag': cap.tag,
                'tool_name': cap.key,
            }
            for cap in adapter.capabilities
            if cap.enabled
        ]
        entries.append(
            {
                'provider': adapter.provider,
                'name': adapter.name,
                'description': adapter.description,
                'icon_key': adapter.icon_key or adapter.provider,
                'auth_types': [adapter.auth_kind],
                'preferred_auth_type': adapter.auth_kind,
                # 对账编排已接连接器：仅当持仓能力已启用且注册了执行器才暴露「去对账」
                'supports_sync': supports_account_sync(provider),
                'sort_order': 30 + offset,
                'actions': actions,
            }
        )
    return entries


def catalog_entries() -> List[Dict[str, Any]]:
    """目录全集：静态登记（浏览器 OAuth / API Key 类）+ 连接器派生 + ETF 数据派生。"""
    from app.services.etf_connectors.catalog import etf_catalog_entries

    return [*PROVIDER_CATALOG, *_connector_entries(), *etf_catalog_entries()]


def parse_auth_types(raw: str | None) -> List[str]:
    """读库里的 JSON 数组；非法值按空处理，绝不把原始字符串上屏。"""
    if not raw:
        return []
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        return []
    if not isinstance(value, list):
        return []
    return [item for item in value if item in _VALID_AUTH_TYPES]


def dump_auth_types(values: List[str]) -> str:
    """只写白名单取值，保证库里的 JSON 与 ``AUTH_TYPES`` 不漂移。"""
    return json.dumps([v for v in values if v in _VALID_AUTH_TYPES], ensure_ascii=False)


def seed_provider_catalog() -> int:
    """幂等写入代码目录，返回本次新增 / 更新的行数（含动作行）。

    只做 upsert、不删除库里多余的行：运维临时下架一个动作不应被启动 seed
    抹掉；下架走代码目录把 ``enabled`` 置 False 后同步更新。
    """
    db = user_session_factory()()
    try:
        providers = {row.provider: row for row in db.query(McpProvider).all()}
        actions = {(row.provider, row.action_key): row for row in db.query(McpProviderAction).all()}
        changed = 0
        for item in catalog_entries():
            provider = item['provider']
            row = providers.get(provider)
            if row is None:
                row = McpProvider(provider=provider)
                db.add(row)
                providers[provider] = row
            row.name = item['name']
            row.description = item['description']
            row.icon_key = item['icon_key']
            row.auth_types = dump_auth_types(item['auth_types'])
            row.preferred_auth_type = item['preferred_auth_type']
            row.supports_sync = bool(item.get('supports_sync'))
            row.sort_order = int(item.get('sort_order', 0))
            changed += 1

            for index, action in enumerate(item['actions']):
                key = (provider, action['action_key'])
                action_row = actions.get(key)
                if action_row is None:
                    action_row = McpProviderAction(provider=provider, action_key=action['action_key'])
                    db.add(action_row)
                    actions[key] = action_row
                action_row.name = action['name']
                action_row.summary = action['summary']
                action_row.capability_group = action['capability_group']
                action_row.capability_tag = action.get('capability_tag') or None
                action_row.tool_name = action.get('tool_name') or None
                action_row.auth_types = dump_auth_types(action.get('auth_types') or item['auth_types'])
                action_row.sort_order = index
                changed += 1
        db.commit()
        return changed
    finally:
        db.close()


def list_provider_catalog() -> List[Dict[str, Any]]:
    """读上架服务 + 动作；按 ``tool_name`` 打采样标记，供卡片与抽屉共用。"""
    db = user_session_factory()()
    try:
        providers = (
            db.query(McpProvider)
            .filter(McpProvider.enabled.is_(True))
            .order_by(McpProvider.sort_order, McpProvider.provider)
            .all()
        )
        keys = [row.provider for row in providers]
        action_rows = (
            db.query(McpProviderAction)
            .filter(
                McpProviderAction.enabled.is_(True),
                McpProviderAction.provider.in_(keys) if keys else False,
            )
            .order_by(McpProviderAction.provider, McpProviderAction.sort_order, McpProviderAction.id)
            .all()
        )
        # 先转成普通 dict 再关会话：下面调用 list_tools 会开另一条短会话
        provider_data = [
            {
                'provider': row.provider,
                'name': row.name,
                'description': row.description,
                'icon_key': row.icon_key,
                'auth_types': parse_auth_types(row.auth_types),
                'preferred_auth_type': row.preferred_auth_type,
                'supports_sync': bool(row.supports_sync),
            }
            for row in providers
        ]
        action_data = [
            {
                'provider': row.provider,
                'action_key': row.action_key,
                'name': row.name,
                'summary': row.summary,
                'capability_group': row.capability_group,
                'capability_tag': row.capability_tag,
                'tool_name': row.tool_name,
                'auth_types': parse_auth_types(row.auth_types),
            }
            for row in action_rows
        ]
    finally:
        db.close()

    sampled: Dict[str, set] = {key: {tool['name'] for tool in list_tools(key)} for key in keys}
    result: List[Dict[str, Any]] = []
    for item in provider_data:
        provider = item['provider']
        actions = []
        groups: List[Dict[str, Any]] = []
        group_index: Dict[str, Dict[str, Any]] = {}
        for action in (a for a in action_data if a['provider'] == provider):
            tool_name = action['tool_name']
            actions.append({**action, 'sampled': bool(tool_name and tool_name in sampled[provider])})
            group = action['capability_group']
            if group not in group_index:
                group_index[group] = {'group': group, 'count': 0}
                groups.append(group_index[group])
            group_index[group]['count'] += 1
        result.append({**item, 'capabilities': groups, 'actions': actions})
    return result
