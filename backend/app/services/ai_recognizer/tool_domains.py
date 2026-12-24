# -*- coding: utf-8 -*-
"""工具分域表：谁常驻、哪些工具属哪个域、每个域用什么线索判定。

分组口径按「**用户问的是哪一类问题**」划分，不按实现文件划分——模型选工具看的是语义。
``_DOMAIN_TOOLS`` 与注册表**集合相等**由单测钉住：新增工具忘归类立刻红
（漏归类 = 窄域提问里它永远看不见，这是最隐蔽的一类能力丢失）。

线索的唯一要求：**窄而准**
-----------------------
漏判有 fail-open 兜底（退回全量，只是没省钱），错判会把真正需要的域挤出去。
所以宁可漏，不可错。两条具体的取舍：

- 刻意**不含**「持仓 / 仓位」：这两个词在「这只基金重仓什么」里也会出现，命中账户域
  会把 13/14 个工具全装进来（实测只省 4.2%，等于没筛）。
- fund 域把 6 位数字当最强信号，并加负向断言排除「20xx 年」形态——用户直接贴代码
  是最明确的意图，但日期和金额不能误伤。

需要说明的是：**正则承担语义判定，本身就是这套方案的薄弱点**。它能处理「贴代码」
「问净值」这类高置信线索，处理不了「那它和市场比呢」这种依赖上文的指代。后者靠
``catalog_render.CAPABILITY_PANORAMA``（模型知道能力存在）与二次注入兜底，
而不是继续往正则里加词——加词只是把误报换成漏报。
"""

import re
from typing import Dict, Tuple

from app.services.ai_recognizer.tools_connector import CONNECTOR_TOOLS
from app.services.ai_recognizer.tools_etf import ETF_TOOLS
from app.services.ai_recognizer.tools_mcp import MCP_TOOLS

#: 常驻工具（不参与域判断）：账户总览 + 组合（含组合清单），任何提问都保留。
CORE_TOOLS: Tuple[str, ...] = (
    'get_assets_overview',
    'get_portfolio_performance',
    # 标的解析：模型缺标的（用户只给名称）时**唯一**的正解入口。必须常驻——
    # 若跟着域预筛走，恰恰在「不知道问的是哪只基金」的轮次里看不见它（#3743 同族）。
    'resolve_target',
    # 组合清单：组合名的唯一来源（2026-12-20 真机，用户问「我的组合」不能凭记忆编）。
    'list_portfolios',
)

#: 域 → 该域工具。域内工具只在命中该域时装载。
DOMAIN_TOOLS: Dict[str, Tuple[str, ...]] = {
    'fund': (
        'get_fund_nav',
        'get_fund_profile',
        'get_fund_performance',
        'get_fund_holdings',
        'get_fund_style',
        'get_manager_tenure_returns',
        'get_fund_diagnosis',
    ),
    # 我的账户 / 组合维度
    'account': (
        'get_portfolio_vs_benchmark',
        'list_position_pnl',
        'get_trading_behavior',
        'list_transactions',
        'get_return_attribution',
        'get_watchlist_home_summary',
        'list_watchlist',
        'get_rebalance_reference',
        'get_advisor_rebalance',
    ),
    # 市场环境维度
    'market': ('get_market_temperature',),
    # 宏观环境维度（国家级指标，不是我的账户也不是某只基金）
    'macro': ('query_macro_indicator',),
    # MCP 外部能力（白名单派生：tools_mcp.MCP_TOOLS 是唯一真源）。
    # 注册表里的 MCP 部分是「白名单 ∩ 已采样 ∩ Token 可用」，域表声明的是**上限**——
    # 预筛按 TOOLS_METADATA 过滤，未装载的工具自然缺席（fail-open 语义不受影响）。
    'mcp': tuple(MCP_TOOLS),
    # 天天基金只读分析（走用户自己的授权与额度；白名单派生自 tools_connector）
    'connector': tuple(CONNECTOR_TOOLS),
    # ETF/指数数据只读分析（走用户自己的 API Key；白名单派生自 tools_etf）
    'etf': tuple(ETF_TOOLS),
}

#: 域线索（顺序无关，可多域同时命中）。
DOMAIN_CUES: Dict[str, 're.Pattern[str]'] = {
    # 「净值 / 重仓 / 风格 / 基金经理」这类词只在问某只基金时出现；
    # 6 位数字代码是最强信号（用户直接贴代码），但要排除日期 / 金额。
    'fund': re.compile(
        r'基金|净值|重仓|十大持仓|持仓明细|风格|基金经理|费率|跟踪误差|规模变动|诊断|红旗|体检|风险点'
        r'|这只基|那只基|(?<![0-9])(?!(?:19|20)\d{2}(?!\d))\d{6}(?![0-9])'
    ),
    # 账户类提问的真实线索是「亏 / 账户 / 收益」这些，不靠「持仓」白名单（理由见模块头）。
    'account': re.compile(
        r'账户|资产|收益|年化|XIRR|xirr|赚|亏|盈亏|成本'
        r'|交易|买卖|买入|卖出|清仓|加仓|减仓|调仓|再平衡|自选|基准|跑赢|跑输|归因|回撤'
    ),
    'market': re.compile(r'市场|温度|情绪|估值|分位|拥挤|大盘|指数点位|普涨|普跌'),
    # 线索口径见 tools_macro 模块头（刻意不含「同比 / 增长 / 数据」）
    'macro': re.compile(
        r'宏观|GDP|CPI|PPI|PMI|M2|M1|社融|工业增加值|固定资产投资|社会消费品|进出口|贸易顺差|失业率'
        r'|LPR|MLF|逆回购|存款准备金|降准|降息|汇率|美元指数|国债收益率|通胀|通缩|经济增速|国民经济',
        re.IGNORECASE,
    ),
    # MCP 外部能力：窄而准的**能力名词**（回测/模拟/相关性这类词只出现在问外部
    # 分析能力时）。「基金 / 收益 / 新闻」这类高频词刻意不收——MCP 域工具多（B2 起 42 个），
    # 误命中 = 每轮白装几十条 schema；漏判由 fail-open 全量 + 能力全景兜底。
    # B2 增补（万得行情族）：个股/指数/K线/估值这类市场数据词。行业指数、估值分位
    # 是「协鑫集成 vs 行业」类归因提问的直接信号；「大盘」「市场」不收（归 market 域）。
    'mcp': re.compile(
        r'回测|蒙特卡洛|相关性|组合诊断|基金诊断|财经资讯|市场热点|资讯解读'
        r'|基金经理观点|主理人观点|行业观点|资产配置方案|调仓记录|业绩基准|收益概率|配置方案'
        r'|个股|K线|日K|周K|月K|涨跌幅|复权|基本面|估值分位|市盈率|市净率|股息率'
        r'|Beta|贝塔|公司事件|股本|股东构成|行业指数|指数点位|指数估值'
    ),
    # 天天基金分析能力：窄线索，命中才装 6 个只读工具（未命中由 fail-open 全量兜底）。
    # 「天天」是强信号；基金/股票/净值等通用词归 fund/market 域，不在这里重复收。
    'connector': re.compile(r'天天基金|天天|ttfund|天天自选'),
    # ETF/指数数据能力：只收这些工具独有的能力名词；「基金/收益/估值」等通用词归
    # fund/market/mcp 域，避免命中就把 8 条外部 schema 全装进来。
    'etf': re.compile(
        r'ETF|etf|IOPV|iopv|溢折率|折溢价|升贴水|申赎清单|PCF|pcf'
        r'|基金经理评分|经理评分|经理画像|经理观点|季报观点'
        r'|市场热点|今日风口|阶段主线|快讯看盘'
        r'|华泰柏瑞|易方达指数|ETFirst|华宝.*ETF'
    ),
}

#: 域 → 中文名（日志 / 测试可读性）
DOMAIN_LABELS: Dict[str, str] = {
    'fund': '基金',
    'account': '账户',
    'market': '市场',
    'macro': '宏观',
    'mcp': 'MCP外部能力',
    'connector': '天天基金分析',
    'etf': 'ETF与指数数据',
}

#: 工具 → 能力全景短标签。为什么集中在这里而不是各工具元数据里：全景是**派生**的
#: （``catalog_render.render_capability_panorama``），标签与域表同处一处，新增工具
#: 只改本文件即可让全景同步；漏配会被 ``test_capability_panorama_labels_cover_every_
#: registered_tool`` 钉住（不配 = 该能力从全景里静默消失）。
TOOL_LABELS: Dict[str, str] = {
    # 常驻
    'get_assets_overview': '资产总览（含总盈亏）',
    'get_portfolio_performance': '组合收益（年化 / 累计）',
    'resolve_target': '标的解析（名称→代码）',
    'list_portfolios': '我的组合清单',
    # 账户
    'get_portfolio_vs_benchmark': '基准对比',
    'list_position_pnl': '持仓盈亏明细',
    'get_trading_behavior': '交易行为画像',
    'list_transactions': '逐笔交易流水',
    'get_return_attribution': '收益归因',
    'get_watchlist_home_summary': '自选首页摘要（最多5条）',
    'list_watchlist': '完整自选清单（含特别关注）',
    'get_rebalance_reference': '再平衡参考',
    'get_advisor_rebalance': '投顾再平衡',
    # 基金
    'get_fund_nav': '净值',
    'get_fund_profile': '档案',
    'get_fund_performance': '业绩',
    'get_fund_holdings': '持仓明细',
    'get_fund_style': '风格',
    'get_manager_tenure_returns': '经理任期收益',
    'get_fund_diagnosis': '诊断证据卡（红旗/基准偏离/成本）',
    # 市场 / 宏观
    'get_market_temperature': '市场温度与估值分位',
    'query_macro_indicator': 'GDP/CPI/PPI/PMI/M2/LPR/汇率等宏观指标',
}
# MCP 白名单工具的短标签派生自 tools_mcp.MCP_TOOLS（唯一真源，不手抄第二份）
TOOL_LABELS.update({name: spec.label + f'（MCP/{spec.provider}）' for name, spec in MCP_TOOLS.items()})
# 天天基金分析工具短标签派生自 tools_connector.CONNECTOR_TOOLS
TOOL_LABELS.update({name: spec.label + '（天天基金）' for name, spec in CONNECTOR_TOOLS.items()})
# ETF/指数数据工具短标签派生自 tools_etf.ETF_TOOLS
TOOL_LABELS.update({name: spec.label + '（ETF数据）' for name, spec in ETF_TOOLS.items()})

#: 能力全景的分段序（``catalog_render`` 派生渲染用，见 ``render_capability_panorama``）。
#: 逐项引用上面的常量**拼出来**而非另抄一份名单——新增域只要进 DOMAIN_LABELS/DOMAIN_TOOLS，
#: 这里就自动带上对应工具；漏配会被 ``test_capability_panorama_covers_every_domain`` 钉住。
PANORAMA_ORDER: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ('账户', CORE_TOOLS + DOMAIN_TOOLS['account']),
    ('基金', DOMAIN_TOOLS['fund']),
    ('市场', DOMAIN_TOOLS['market']),
    ('宏观', DOMAIN_TOOLS['macro']),
    ('投研增强（MCP外部能力）', DOMAIN_TOOLS['mcp']),
    ('天天基金分析（需授权）', DOMAIN_TOOLS['connector']),
    ('ETF与指数数据（需授权）', DOMAIN_TOOLS['etf']),
)

__all__ = ['CORE_TOOLS', 'DOMAIN_CUES', 'DOMAIN_LABELS', 'DOMAIN_TOOLS', 'PANORAMA_ORDER', 'TOOL_LABELS']
