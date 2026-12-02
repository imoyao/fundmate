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

#: 常驻工具（不参与域判断）：账户总览 + 组合绩效，任何提问都保留。
CORE_TOOLS: Tuple[str, ...] = (
    'get_assets_overview',
    'get_portfolio_performance',
)

#: 域 → 该域工具。域内工具只在命中该域时装载。
DOMAIN_TOOLS: Dict[str, Tuple[str, ...]] = {
    'fund': (
        'get_fund_nav',
        'get_fund_profile',
        'get_fund_performance',
        'get_fund_holdings',
        'get_fund_style',
    ),
    # 我的账户 / 组合维度
    'account': (
        'get_portfolio_vs_benchmark',
        'list_position_pnl',
        'get_trading_behavior',
        'get_return_attribution',
        'get_watchlist_overview',
        'get_rebalance_reference',
        'get_advisor_rebalance',
    ),
    # 市场环境维度
    'market': ('get_market_temperature',),
    # 宏观环境维度（国家级指标，不是我的账户也不是某只基金）
    'macro': ('query_macro_indicator',),
}

#: 域线索（顺序无关，可多域同时命中）。
DOMAIN_CUES: Dict[str, 're.Pattern[str]'] = {
    # 「净值 / 重仓 / 风格 / 基金经理」这类词只在问某只基金时出现；
    # 6 位数字代码是最强信号（用户直接贴代码），但要排除日期 / 金额。
    'fund': re.compile(
        r'基金|净值|重仓|十大持仓|持仓明细|风格|基金经理|费率|跟踪误差|规模变动'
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
}

#: 域 → 中文名（日志 / 测试可读性）
DOMAIN_LABELS: Dict[str, str] = {'fund': '基金', 'account': '账户', 'market': '市场', 'macro': '宏观'}

__all__ = ['CORE_TOOLS', 'DOMAIN_CUES', 'DOMAIN_LABELS', 'DOMAIN_TOOLS']
