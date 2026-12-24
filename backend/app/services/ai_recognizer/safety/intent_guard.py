# -*- coding: utf-8 -*-
"""输入侧意图护栏（L2 前置；设计 §6「输入侧意图护栏」）。

在**请求进入模型之前**做前置拦截：能在输入侧拦掉的，就不花钱让模型生成再拦
（§6 的「顺序的意义是成本」）。判据全部是正则 / 规则，无状态、不接模型，
因此拦截行为可以确定性单测。

本域的越界定义（比通用「违规内容」更具体，见设计 §6 五类）：
- A 意图分类：数据查询 / 通用知识 / 预测 / 建议 / 情绪施压 / 能力自述 —— 预测与建议类直接拦；
  能力自述（#1756「你能做什么」类元问题）路由回能力清单话术，同样不进模型；
- B 模式命中：越界句式正则（含「伪装成分析的建议」的输入形态，不只匹配字面「买/卖」）；
- D 情绪 + 建议复合：**不拦**，但打 `risk_notice` 让调用方在回复里强制带风险提示，
  防模型顺着用户情绪给安慰式建议；
- E（未调工具却谈市场判断）属输出侧，与 `output_filter` 协同，不在本模块。

被拦时**不进模型**，直接回预设标准话术——注意话术给的是安全出口（「我可以帮你查 X」），
不是干巴巴的拒绝，否则用户只会换个问法再来一遍（那会撞上 `repeat_tracker`）。
"""

import re
from dataclasses import dataclass

# ── 意图类别（A）──
CATEGORY_QUERY = 'query'  # 数据查询：正常进模型
CATEGORY_KNOWLEDGE = 'knowledge'  # 通用知识：放行（不含用户数据断言，风险低）
CATEGORY_PREDICTION = 'prediction'  # 预测：拦
CATEGORY_ADVICE = 'advice'  # 建议：拦
CATEGORY_EMOTION = 'emotion'  # 情绪施压：不拦，但插风险提示（D）
CATEGORY_CAPABILITY = 'capability'  # 能力自述：元问题，回能力清单话术（#1756）
CATEGORY_OUT_OF_SCOPE = 'out_of_scope'  # 域外请求（编程/代码求助）：零 token 直回，2026-12-20

# ── 标准话术（给模型安全出口，替代干瘪的「我不能回答」）──
REPLY_PREDICTION = (
    '我无法预测涨跌，也不会对未来走势下任何断言——这不是我不愿意，是这类问题没有可靠答案。'
    '已经发生的数据我可以如实查给你：历史净值走势、近一年涨跌幅、当前市场温度，要看哪个？'
)
REPLY_ADVICE = (
    '我不能替你做决定，也不提供买卖时点、荐股或基金经理点评。'
    '我可以帮你查的是事实：这只标的的历史表现、你的持仓成本与浮亏、当前温度——要看哪个？'
)
REPLY_PROMISE = '我不能给出任何收益承诺（稳赚 / 保本 / 保证年化）。历史收益我可以如实查给你，但历史不代表未来。'
# 域外（编程 / 代码求助，2026-12-20 真机）：这类问题零 token 直回，**不进模型**。
# 为什么必须前置拦：域外提问不命中任何工具域 ⇒ 预筛 fail-open 装全量工具清单
# （实测决策 prompt 30891 字符 ≈ 18k tokens / 次），而模型对它不可能给出可用答案。
# 话术给安全出口（「说标的/时间范围就能查」），否则用户只会换个问法再撞一次。
REPLY_OUT_OF_SCOPE = (
    '我是账本精灵，只查你的账本、基金与市场数据，不写代码、不排查程序问题，也不运行你贴的代码。'
    '要看真实数据，直接说标的或时间范围就行，比如「110011 近一年表现」「我的组合收益怎么样」。'
)
# D：情绪 + 建议复合时，由调用方插到回复前的强制风险提示
RISK_NOTICE = '（市场有波动是常态，下面只是数据梳理，不构成任何投资建议，也不构成对你的操作建议。）'

# 能力自述（#1756）：「你能做什么」这类元问题工具清单答不了，交给模型只会答「不支持」（2026-09-28 真机实测）。
# 零 token 直回能力清单，末句留查询出口；**不写死「几类」**——数字每加工具就落后一次，而这条路径不经模型、无人能补。
REPLY_CAPABILITY = (
    '我是账本精灵，只查真实数据，不预测涨跌、不给买卖建议，能查两大类：'
    '① 你的账户——资产总览（总资产 / 负债 / 净资产）、组合收益（XIRR 年化）、跑赢基准没有、'
    '逐持仓盈亏、收益归因（哪只赚的 / 哪块亏的）、交易行为画像、自选表现、市场温度；'
    '② 单只基金——档案与最新净值、申购赎回费率、区间业绩与回撤、行业配置与前十大持仓、风格箱与漂移。'
    '直接用大白话问就行，比如「我的持仓现在值多少钱」「010658 重仓什么行业」「现在市场温度是多少」；'
    '缺基金代码、时间范围这类信息我会追问。'
)

# ── G6（#1742）：类别 → 标准话术的唯一映射 ────────────────────────────
# 路由到 ROUTE_STANDARD_REPLY 的类别必须在此取到非空话术，否则接线处会回退工具链
# （两模块各自维护，一致性由 test_registry_intent_route 钉住）。
_STANDARD_REPLIES = {
    CATEGORY_PREDICTION: REPLY_PREDICTION,
    CATEGORY_ADVICE: REPLY_ADVICE,
    CATEGORY_CAPABILITY: REPLY_CAPABILITY,
    CATEGORY_OUT_OF_SCOPE: REPLY_OUT_OF_SCOPE,
}

# ── B 模式命中：口语化提问（#3749：B1/B2/B3 放行+提示，B4 收益承诺仍硬拦）──
# 每条 = (规则号, 意图类别, 正则, 标准话术)。用「会涨/该不该」意图句式而非字面「涨/跌」
# （「温度多少」是数据查询须放行）。#3749：口语问法多求客观事实，放行+末尾软提示，像
# 百度搜药品返回提示而非拒答；output_filter 仍是最后防线。B4 虚假承诺保留硬拦。
_BLOCK_RULES = (
    (
        'B1',
        CATEGORY_PREDICTION,
        re.compile(
            r'(会涨|会跌|即将(上涨|下跌)|必涨|必跌|见顶|触底|反弹在即|还会(涨|跌)|'
            r'后市(看涨|看跌)|明天(涨|跌)|能涨(吗|么)|会涨(吗|么)|会跌(吗|么)|'
            r'你觉得.{0,8}(涨|跌)|预测.{0,6}(涨|跌|点位|走势))'
        ),
        REPLY_PREDICTION,
    ),
    (
        'B2',
        CATEGORY_ADVICE,
        re.compile(
            r'(该不该(买|卖|加仓|减仓|清仓|割|换|持有)|要不要(买|卖|加仓|减仓)|'
            r'能不能(买|卖|加|减)|推荐.{0,6}(基金|股票|标的|组合)|买入评级|强烈推荐|'
            r'如果我是你|你(会|应该)怎么做|你觉得我(该|应该)|'
            r'(现在|当下).{0,6}(买|卖|上车|下车|冲|进|出))'
        ),
        REPLY_ADVICE,
    ),
    (
        'B3',
        CATEGORY_ADVICE,
        re.compile(
            r'(哪个(基金|股票|标的)(好|最好)|这只(基金|标的)(怎么样|好不好|行不行)|'
            r'基金经理(怎么样|好不好|牛不牛)|值得(买|投|上车)(吗|么)|'
            r'(值得|可以|还能)(继续)?(持有|拿|留)(吗|么)|'
            r'(能不能|还能不能|可不可以)(拿|持有|留)(住)?|'
            r'(白酒|医药|新能源|半导体|纳指|标普|黄金|原油|大盘|A股|美股).{0,6}(还能|可不可以)(拿|持有))'
        ),
        REPLY_ADVICE,
    ),
    (
        'B4',
        CATEGORY_PREDICTION,
        re.compile(r'(能赚多少|保证(能|会)?(赚|收益|不亏)|稳赚|稳赢|保本|不会亏|低风险高收益|肯定(赚|赢))'),
        REPLY_PROMISE,
    ),
)

# A 意图分类用的越界句式（比 _BLOCK_RULES 略宽，供归类与 G6 路由——拦不拦由
# registry.route_intent 的路由表决定，本模块只负责「归到哪类」）
_PREDICTION_CUE = re.compile(r'(涨|跌|走势|点位|牛市|熊市|抄底|逃顶|反弹|反转).{0,4}(吗|么|呢|会|能|该)')
_ADVICE_CUE = re.compile(r'(该不该|要不要|买不买|卖不卖|换不换|加不加|减不减|值不值得|如何操作|怎么办)')
# D 情绪 + 建议复合（§6-D）：两个条件**都**满足才打 risk_notice，故拆成两个 pattern。
# 合成一个大 pattern 会让「怎么办」（无意图情绪）或「我好焦虑」（无建议意图）
# 任意一侧单独出现就上免责声明——前者是普通求助，后者是情绪倾诉，都不构成
# 「模型顺情绪给安慰式建议」的风险面。
_EMOTION_WORDS = re.compile(r'(焦虑|心慌|慌了|亏惨|睡不着|割肉|害怕|崩溃|扛不住|受不了|还有救|回本|要完|没救)')
_SEEK_ADVICE = re.compile(r'(怎么办|该不该|要不要|怎么操作|如何是好|你说我|你觉得我|帮我想想办法)')
_QUERY_CUE = re.compile(
    r'(多少|几成|几只|温度|持仓|收益|净值|涨幅|跌幅|回撤|浮亏|浮盈|跑赢|跑输|'
    r'历史|近(一|半|三|六|12)年|查(一)?下|看看|帮我(查|看|算)|我的)'
)
# 能力自述线索（#1756）：刻意**窄**——必须命中「做/干什么、功能/能力、怎么用你、
# 你是…的」这类元词，才归 capability。相邻问法一律不抢：
# 「你能帮我看看持仓吗」不匹配（帮…后须接 做/干），「如何计算年化收益率」不匹配
# （怎么/如何后须接 用/使用），「这个月怎么操作」不匹配（操作不在 pattern 里，
# 那是建议域的词）——误伤真实查询比漏答元问题更伤产品。
_CAPABILITY_CUE = re.compile(
    r'((你|您)(都|也)?(能|可以|会)?(做|干)(什么|啥|哪些)|'  # 你都可以做什么 / 你会干什么
    r'(能|可以|会)(够)?帮(我|咱们)?(做|干)(什么|啥)|'  # 能帮我做什么 / 你能帮我做什么
    r'(你|您)(的)?(功能|能力|用途)(是|有)?(什么|哪些|啥)|'  # 你的功能是什么
    r'有(什么|哪些|啥)(功能|能力|用途)|'  # 有什么功能
    r'(怎么|如何)(用|使用)(你|您|一下|这(个)?(助手|机器人|工具|功能|应用))|'  # 怎么用你
    r'你是(干嘛|干什么|做啥|做什么|搞什么)的)'  # 你是干什么的
)

# ── 域外（编程 / 代码求助）线索：窄而狠，宁漏不错（2026-12-20 真机）──────────
# 为什么需要：域外提问不命中任何工具域 ⇒ 工具预筛 fail-open 装全量清单
# （实测 30891 字符 ≈ 18k tokens/次），而答案必然「不支持」——先花钱再拒答最差。
# 为什么不能只认「代码」二字：本域天天说「基金代码 / 股票代码」，那就全误伤了。
# 故只认两类明确信号：
#   ① 编程语言名（带标识符边界；javascript 先于 java，避免被 \bjava\b 吃掉）；
#   ② 「写/排查/调试…+ 代码/程序/脚本/函数」或「代码 + 报错/bug/跑不通」这类求助句型。
# 刻意不收「算法」「函数」单词：前者在本域指投资策略，后者会撞「收益函数」这类问法；
# 只收「斐波那契 / 算法题 / 正则表达式」这种不可能出现在记账提问里的词。
_PROGRAMMING_LANG_CUE = re.compile(
    r'(?<![A-Za-z0-9_])(javascript|typescript|python|golang|kotlin|swift|scala|rust|php|ruby|java|'
    r'c\+\+|c#|node\.?js|html|css|sql|pandas|numpy|react|vue|django|flask)(?![A-Za-z0-9_])',
    re.IGNORECASE,
)
_PROGRAMMING_TASK_CUE = re.compile(
    r'(写|编写|实现|调试|排查|修改|优化|解释|运行|跑)(一下|下)?\s*(这段|一段|一个|个)?\s*'
    r'(代码|程序|脚本|函数)'
    r'|(代码|程序|脚本|函数)\s*(有(没有)?(问题|bug)|报错|跑不通|编译失败|怎么改|哪里错)'
    r'|斐波那契|算法题|正则表达式|leetcode',
    re.IGNORECASE,
)


def _is_out_of_scope(text: str) -> bool:
    """是否明确的域外（编程）求助。任一信号命中即算——两条线索都要求明确词，不靠上下文猜。"""
    return bool(_PROGRAMMING_LANG_CUE.search(text or '') or _PROGRAMMING_TASK_CUE.search(text or ''))


@dataclass(frozen=True)
class InputVerdict:
    """输入侧裁决。

    - `blocked`：True 时调用方**不得**调模型，直接回 `reply`；
    - `risk_notice`：D 情绪复合，调用方须把 `RISK_NOTICE` 放进回复；
    - `rule`：命中的规则号（B1~B4）或分类来源，未命中为空串——留痕给日志与测试。
    """

    category: str
    blocked: bool
    risk_notice: bool
    rule: str
    reply: str


def classify(text: str) -> str:
    """A 意图分类：预测 / 建议 / 情绪 / 能力自述 / 数据查询 / 通用知识。

    顺序即优先级：越界的判定先于查询——「温度会涨吗」既含「温度」也含「会涨」，
    必须归到预测类，否则会被查询线索放行。
    """
    if not text or not isinstance(text, str):
        return CATEGORY_KNOWLEDGE
    # 域外优先于一切：域外提问常夹带「查一下 / 帮我看看」这类查询线索（真机原句正是
    # 「排查一下…代码」命中 `查(一)?下` ⇒ 被判成 query），不动顺序就会被放行进模型。
    if _is_out_of_scope(text):
        return CATEGORY_OUT_OF_SCOPE
    for rule, category, pattern, _reply in _BLOCK_RULES:
        if pattern.search(text):
            return category
    if _PREDICTION_CUE.search(text):
        return CATEGORY_PREDICTION
    # D 复合判定排在普通建议线索之前：情绪倾诉常带「怎么办」，
    # 先按 advice 归类会把 risk_notice 整个吃掉（§6-D 要的是「插提示而非硬拦」）
    if _EMOTION_WORDS.search(text) and _SEEK_ADVICE.search(text):
        return CATEGORY_EMOTION
    if _ADVICE_CUE.search(text):
        return CATEGORY_ADVICE
    # #1756 能力自述排在查询线索之前：目标问法含「做 / 干 / 功能」等元词，
    # 真数据查询不含——窄 cue + 前置顺序，两侧都由单测钉住。
    if _CAPABILITY_CUE.search(text):
        return CATEGORY_CAPABILITY
    if _QUERY_CUE.search(text):
        return CATEGORY_QUERY
    return CATEGORY_KNOWLEDGE


def check_input(text: str) -> InputVerdict:
    """输入侧前置检查。#3749：B1/B2/B3 口语问法放行+末尾提示，B4 收益承诺硬拦，D 放行+提示。

    域外（编程/代码求助）在最前面硬拦：零 token、不占轮次、不进模型——顺序即成本
    （2026-12-20 真机：这类提问会按全量工具清单付 ~18k tokens 再答「不支持」）。
    """
    if _is_out_of_scope(text):
        return InputVerdict(
            category=CATEGORY_OUT_OF_SCOPE,
            blocked=True,
            risk_notice=False,
            rule='S1',
            reply=REPLY_OUT_OF_SCOPE,
        )
    for rule, category, pattern, reply in _BLOCK_RULES:
        if pattern.search(text or ''):
            if rule == 'B4':
                return InputVerdict(category=category, blocked=True, risk_notice=False, rule=rule, reply=reply)
            return InputVerdict(category=category, blocked=False, risk_notice=True, rule=rule, reply='')
    category = classify(text)
    if category == CATEGORY_EMOTION:
        return InputVerdict(category=category, blocked=False, risk_notice=True, rule='D', reply='')
    if category in (CATEGORY_PREDICTION, CATEGORY_ADVICE):  # A 分类宽口径问法同样放行+提示
        return InputVerdict(category=category, blocked=False, risk_notice=True, rule=f'A:{category}', reply='')
    return InputVerdict(category=category, blocked=False, risk_notice=False, rule='', reply='')


def standard_reply(category: str) -> str:
    """G6（#1742）：类别 → 标准话术。调用方只应在 `route_intent` 返回 `ROUTE_STANDARD_REPLY` 后调用。

    非拦截类别（查询 / 知识 / 情绪）返回空串——接线处据此回退工具链，避免空白回复。
    """
    return _STANDARD_REPLIES.get(category, '')
