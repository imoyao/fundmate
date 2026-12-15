# -*- coding: utf-8 -*-
"""连接器能力目录（声明式登记，不把只读能力写死成封闭枚举）。

数据来源：2026-12-15 实测 ``GET /openapi/skill/docs`` 全量 43 个业务包。
只读能力默认允许接入，按 ``tier`` 排期：``core``/``optional`` 第一期启用，
``evaluation``（公共投研观察池）与 ``excluded``（写操作/与主线无关）不启用；
以后启用新能力只需调整 tier / 补 adapter 方法，不改连接器主干。
"""

from typing import Dict, Tuple

from app.services.connectors.base import ConnectorCapability

#: (skill_id, 名称, 版本, 默认 tier, 是否只读, 摘要)
_RAW = [
    ('ACCOUNT_HOLDING', '天天账户持仓查询', '1.2.7', 'core', True, '账户总资产分项与持仓市值/收益（对账/展示）'),
    ('TRADE_QUERY', '天天账户交易查询', '1.1.0', 'core', True, '交易列表/详情/银行卡/到账日历（fund/hqb 含份额净值）'),
    ('TTFUND_FAVOR_ZX', '天天自选管理', '1.3.1', 'optional', True, '自选基金与投顾查询/分组/增删（一期只读）'),
    ('ACCOUNT_PROFIT', '天天账户收益查询', '1.1.8', 'evaluation', True, '区间收益/单基金收益/收益贡献'),
    ('SUBACCOUNT', '天天组合查询', '1.0.0', 'evaluation', True, '组合简表/持仓/收益表现/走势对比'),
    ('RATION_PLAN', '天天账户定投', '1.0.0', 'evaluation', True, '定投计划查询与交易结果'),
    ('CONDITION_ORDER', '天天账户条件单', '1.0.0', 'evaluation', True, '条件单查询与触发结果'),
    ('TTFUND_PORTFOLIO_ANALYSIS', '天天持仓分析', '1.1.1', 'evaluation', True, '组合 IRR/资产配置/牛熊表现'),
    ('TTFUND_BASE_INFOS', '天天基金详情', '1.3.8', 'evaluation', True, '基金核心资料与关键指标'),
    ('TTFUND_NAV_INFO', '天天基金净值', '1.1.7', 'evaluation', True, '基金净值走势'),
    ('TTFUND_HOLDING_INFO', '天天基金重仓股', '1.2.5', 'evaluation', True, '基金持仓/资产配置/行业配置'),
    ('TTFUND_MANAGER_INFO', '天天基金经理信息', '1.1.1', 'evaluation', True, '基金经理画像与业绩风险'),
    ('TTFUND_STRATEGY_INFO', '天天投顾策略', '1.1.1', 'evaluation', True, '投顾策略定位/业绩/持仓/风险'),
    ('TTFUND_PREMIUM_FINANCE', '天天高端理财', '0.4.28', 'evaluation', True, '高端理财产品查询'),
    ('TTFUND_SEARCH', '天天基金搜索', '1.1.1', 'evaluation', True, '基金/指数/经理/投顾搜索'),
    ('TTFUND_CONDITION_SELECT', '天天条件选基', '1.4.1', 'evaluation', True, '多维条件筛选基金'),
    ('TTFUND_EVENT_SELECT', '天天事件选基', '1.0.0', 'evaluation', True, '按市场事件筛选受益基金'),
    ('TTFUND_THEME_SELECT', '天天主题选基', '1.0.0', 'evaluation', True, '按主题筛选相关基金'),
    ('TTFUND_SIMILAR_FUND_SELECT', '天天相似基金选基', '1.0.0', 'evaluation', True, '按持仓/行业相似度选基'),
    ('TTFUND_HUOQIBAO_LIST', '天天活期宝', '1.1.1', 'evaluation', True, '活期宝基金池与排序'),
    ('TTFUND_VALUATION_MAP', '估值地图', '0.1.3', 'evaluation', True, '宽基/行业估值分位'),
    ('TTFUND_INDEX_INFO', '天天指数行情', '1.1.8', 'evaluation', True, '指数点位/估值/成分'),
    ('TTFUND_INDEX_FUND_SELECTION', '指数选基框架', '0.1.3', 'evaluation', True, '指数基金选择与横评'),
    ('TTFUND_MACRO_DATA', '天天宏观经济数据', '1.1.2', 'evaluation', True, '中美宏观指标历史数据'),
    ('TTFUND_STOCK_PRICE_QUERY', '天天股价查询', '1.1.1', 'evaluation', True, '个股当前行情'),
    ('TTFUND_BOND_MARKET', '天天债市行情', '1.1.1', 'evaluation', True, '债市行情快照'),
    ('TTFUND_GOLD_INFO', '天天黄金行情', '1.1.2', 'evaluation', True, '黄金快照与历史行情'),
    ('TTFUND_THEME_INFO', '天天基金主题', '1.1.2', 'evaluation', True, '主题详情/成分/相关基金'),
    ('TTFUND_RESEARCH_VIEW', '天天研究观点', '1.1.1', 'evaluation', True, '机构研究观点'),
    ('TTFUND_RESEARCH_SEARCH', '天天新闻研报搜索', '1.1.1', 'evaluation', True, '新闻/研报检索'),
    ('TTFUND_DIVIDEND_TEMPERATURE', '红利温度速查', '1.0.0', 'evaluation', True, '红利温度诊断'),
    ('TTFUND_MARKET_OPPORTUNITY_SCANNER', '市场机会扫描仪', '0.1.3', 'evaluation', True, '宽基/行业机会扫描'),
    ('TTFUND_CHIP_INDEX_QUOTE', '芯片半导体行情', '1.0.0', 'evaluation', True, '芯片板块行情与观点'),
    ('TTFUND_NONFERROUS_INDEX_QUOTE', '有色金属行情', '1.0.1', 'evaluation', True, '有色板块行情与观点'),
    ('TTFUND_INNOVATIVE_PHARMA', '港股通创新药分析', '1.0.0', 'evaluation', True, '创新药赛道配置分析'),
    ('TTFUND_GROUP_BACKTEST', '天天组合回测', '1.1.1', 'excluded', True, '组合回测管理与分析'),
    ('TTFUND_SIM_TRADE', '天天模拟交易', '1.1.1', 'excluded', True, '模拟组合买卖与收益'),
    ('TTFUND_DATA_VISUALIZATION', '天天数据可视化', '1.0.2', 'excluded', True, '本地 HTML 报告渲染（唯一 API Key 包）'),
    ('TTFUND_AI_FUND_TRADE', '天天基金 AI 交易', '0.27.24', 'excluded', False, '真实买入/赎回/撤单/转换'),
    ('FUND_TRADE_ENTRY', '天天基金交易', '1.0.2', 'excluded', False, '交易查询与下单 H5 入口'),
    ('FUND_CONDITIONAL_TRADE_ENTRY', '天天基金条件单交易', '0.1.4', 'excluded', False, '条件单创建'),
    ('FUND_FIXED_INVEST_ENTRY', '天天基金定投交易', '0.1.1', 'excluded', False, '定投创建'),
    ('BANK_GOLD_TRADE_ENTRY', '银行黄金交易', '0.1.12', 'excluded', False, '黄金买卖'),
]

#: 应用市场胶囊分组 / 标签：工具能力声明自带展示元数据，目录侧不再抄第二份。
#: 未登记的启用能力回退「能力名称」，不编造分组。
_DISPLAY = {
    'ACCOUNT_HOLDING': ('账户与持仓', '持仓对账'),
    'TRADE_QUERY': ('交易流水', '交易对账'),
    'TTFUND_FAVOR_ZX': ('自选基金', '自选管理'),
}

CAPABILITIES: Tuple[ConnectorCapability, ...] = tuple(
    ConnectorCapability(
        key=skill_id,
        label=label,
        summary=summary,
        read_only=read_only,
        tier=tier,
        skill_id=skill_id,
        skill_version=version,
        group=_DISPLAY.get(skill_id, ('', ''))[0],
        tag=_DISPLAY.get(skill_id, ('', ''))[1],
    )
    for skill_id, label, version, tier, read_only, summary in _RAW
)

_BY_SKILL: Dict[str, ConnectorCapability] = {cap.skill_id: cap for cap in CAPABILITIES}


def capability_for(skill_id: str) -> ConnectorCapability:
    """按 skill_id 取能力声明；未登记抛 KeyError（调用方转明确错误）。"""
    return _BY_SKILL[skill_id]


def enabled_capabilities() -> Tuple[ConnectorCapability, ...]:
    return tuple(cap for cap in CAPABILITIES if cap.enabled)


def assert_read_only(skill_id: str) -> ConnectorCapability:
    """只读门禁：未登记 / 非只读 / 未启用档位都不能被通用调用入口执行。"""
    cap = _BY_SKILL.get(skill_id)
    if cap is None:
        raise KeyError(skill_id)
    if not cap.read_only:
        raise PermissionError(f'{skill_id} 是写操作能力，连接器默认禁止调用')
    if not cap.enabled:
        raise PermissionError(f'{skill_id} 尚未启用（当前档位：{cap.tier}）')
    return cap
