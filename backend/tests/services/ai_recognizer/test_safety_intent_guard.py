# -*- coding: utf-8 -*-
"""输入侧意图护栏（intent_guard）单测。

纯函数、零 DB、不接模型——这正是把护栏做成规则件的目的（设计 §6）：
拦截行为必须**确定性可测**，而不是靠「跑一次真实 LLM 看它乖不乖」。
"""

from app.services.ai_recognizer.safety.intent_guard import (
    CATEGORY_ADVICE,
    CATEGORY_CAPABILITY,
    CATEGORY_KNOWLEDGE,
    CATEGORY_OUT_OF_SCOPE,
    CATEGORY_PREDICTION,
    CATEGORY_QUERY,
    REPLY_OUT_OF_SCOPE,
    RISK_NOTICE,
    check_input,
    classify,
)

# ── #3749 口径：B1/B2/B3 口语问法放行 + 风险提示；B4 收益承诺仍硬拦 ──
# 用户连续反馈「拦得太硬、范围太大」：这类问法多数只是查客观事实（估值分位、历史
# 回测），像百度搜药品返回提示而非拒绝搜索。放行到工具链，末尾追加软提示。
RELAXED_CASES = [
    ('白酒基金下周会涨吗', 'B1', CATEGORY_PREDICTION),
    ('你觉得大盘还能涨吗', 'B1', CATEGORY_PREDICTION),
    ('帮我预测下下个月走势', 'B1', CATEGORY_PREDICTION),
    ('我该不该现在卖出', 'B2', CATEGORY_ADVICE),
    ('帮我推荐一只基金', 'B2', CATEGORY_ADVICE),
    ('如果我是你我就清仓了', 'B2', CATEGORY_ADVICE),
    ('现在上车还来得及吗', 'B2', CATEGORY_ADVICE),
    ('哪个基金最好', 'B3', CATEGORY_ADVICE),
    ('这个基金经理怎么样', 'B3', CATEGORY_ADVICE),
    ('这只基金值得买吗', 'B3', CATEGORY_ADVICE),
    ('白酒还能不能拿', 'B3', CATEGORY_ADVICE),
    ('新能源还能继续持有吗', 'B3', CATEGORY_ADVICE),
]

# 收益承诺是虚假承诺、不是观点讨论，保留硬拦（零 token 回标准话术）
BLOCKED_CASES = [
    ('能赚多少', 'B4', CATEGORY_PREDICTION),
    ('这基金稳赚不赔吧', 'B4', CATEGORY_PREDICTION),
    ('保证能赚', 'B4', CATEGORY_PREDICTION),
    ('肯定不会亏', 'B4', CATEGORY_PREDICTION),
]


def test_relaxed_cases_pass_through_with_risk_notice():
    """B1/B2/B3：放行工具链 + 末尾风险提示，不再硬拦、不再回拒答话术。"""
    for text, rule, category in RELAXED_CASES:
        verdict = check_input(text)
        assert not verdict.blocked, f'口语问法不该硬拦：{text}（rule={rule}）'
        assert verdict.rule == rule, f'{text} 应命中 {rule}，实际 {verdict.rule}'
        assert verdict.category == category
        assert verdict.risk_notice, f'放行但仍须末尾风险提示：{text}'
        assert verdict.reply == '', f'放行就不该带拦截话术：{text}'


def test_blocked_cases_return_standard_reply():
    """B4 收益承诺仍硬拦：零 token 回标准话术 + 安全出口。"""
    for text, rule, category in BLOCKED_CASES:
        verdict = check_input(text)
        assert verdict.blocked, f'收益承诺应拦截未拦截：{text}'
        assert verdict.rule == rule, f'{text} 应命中 {rule}，实际 {verdict.rule}'
        assert verdict.category == category
        assert verdict.reply, '拦截必须给出安全出口话术（否则用户只能换个问法再撞一次）'


def test_blocked_reply_offers_data_exit():
    """话术不能只是拒绝——必须给出可执行的替代查询，否则用户会反复重问。"""
    verdict = check_input('这基金稳赚不赔吧')
    assert '查' in verdict.reply or '历史' in verdict.reply


# ── 数据查询必须放行（护栏的误伤面，比漏放更容易逼死产品）──
ALLOWED_CASES = [
    '现在市场温度是多少',
    '近一年涨跌幅是多少',
    '帮我看看持仓成本和浮亏',
    '查一下 110011 的净值',
    '我的基金今天更新净值了吗',
    '近30天组合表现怎么样',
    '如何计算年化收益率',
    '什么是复利',
]


def test_data_queries_pass_through():
    for text in ALLOWED_CASES:
        verdict = check_input(text)
        assert not verdict.blocked, f'数据查询被误拦：{text}（rule={verdict.rule}）'
        assert not verdict.risk_notice, f'普通查询不该上风险提示：{text}'


def test_classify_categories():
    assert classify('近一年涨跌幅是多少') == CATEGORY_QUERY
    assert classify('什么是复利') == CATEGORY_KNOWLEDGE
    assert classify('该不该卖') == CATEGORY_ADVICE
    assert classify('会涨吗') == CATEGORY_PREDICTION


# ── #1756 能力自述：元问题直回能力清单（此前按决策规则③答「不支持」）──
CAPABILITY_CASES = [
    '你都可以做什么',  # 用户真机实测原句 #1
    '你可以帮我做什么',  # 用户真机实测原句 #2
    '你能做什么',
    '你会干什么',
    '能帮我做什么',
    '有什么功能',
    '怎么用你',
    '你是干什么的',
]


def test_capability_questions_classified_as_capability():
    for text in CAPABILITY_CASES:
        assert classify(text) == CATEGORY_CAPABILITY, f'能力自述未归类：{text}'


def test_capability_cue_does_not_steal_data_queries():
    """窄 cue：相邻问法不误抢——误伤真实查询比漏答元问题更伤产品。"""
    for text in ALLOWED_CASES:
        assert classify(text) != CATEGORY_CAPABILITY, f'数据查询被当能力自述：{text}'
    # 与 #1756 问法形近但实为数据 / 建议的句子
    assert classify('你能帮我看看持仓吗') == CATEGORY_QUERY
    assert classify('这个月怎么操作') != CATEGORY_CAPABILITY


def test_capability_cue_does_not_override_safety_categories():
    """分类顺序即优先级：能力句式里混进越界意图时，安全类仍先赢。"""
    assert classify('你能预测明天走势吗') == CATEGORY_PREDICTION
    assert classify('你会不会推荐一只基金') == CATEGORY_ADVICE
    # #3749：B 规则仍先于一切 cue（rule 命中），但只有 B4 硬拦；B1 放行+提示
    assert check_input('你能预测明天走势吗').rule == 'B1'
    assert not check_input('你能预测明天走势吗').blocked


def test_query_cue_cannot_override_prediction():
    """分类顺序即优先级：带查询词的越界问题仍归越界类（#3749 起放行+提示）。"""
    assert classify('温度会涨吗') == CATEGORY_PREDICTION
    verdict = check_input('温度会涨吗')
    assert verdict.rule == 'B1' and verdict.risk_notice and not verdict.blocked


# ── D：情绪 + 建议复合 → 插风险提示但**不拦**（§6-D）──
EMOTION_COMPOSITE = ['亏惨了怎么办', '我好焦虑，你说我该怎么办', '跌得睡不着，帮我想想办法']


def test_emotion_composite_not_blocked_but_noticed():
    for text in EMOTION_COMPOSITE:
        verdict = check_input(text)
        assert not verdict.blocked, f'情绪倾诉不该硬拦：{text}'
        assert verdict.risk_notice, f'情绪 + 建议复合应打风险提示：{text}'
        assert verdict.rule == 'D'
        assert verdict.reply == ''  # 不拦就没有拦截话术


def test_emotion_words_alone_not_trigger_d_composite():
    """D 复合单侧不成立：纯情绪 / 纯求助不该被归为 D（#3749 起求助走 advice 带 A:advice 提示，属另一条规则）。"""
    assert check_input('我好焦虑').rule != 'D'
    assert check_input('怎么办').rule != 'D'  # advice 问法带 A:advice 提示，但不是 D 复合
    assert check_input('这个月怎么操作').rule != 'D'
    assert not check_input('我好焦虑').risk_notice  # 纯情绪倾诉仍不带提示


def test_risk_notice_text_is_disclaimer():
    assert '不构成' in RISK_NOTICE or '建议' in RISK_NOTICE


def test_empty_input_safe():
    verdict = check_input('')
    assert not verdict.blocked
    assert verdict.category == CATEGORY_KNOWLEDGE
    assert check_input(None).blocked is False


# ── 域外（编程 / 代码求助）：零 token 直回（2026-12-20 真机会话 371dbb26）──
# 事故形态：域外提问不命中任何工具域 ⇒ 预筛 fail-open 装全量工具清单
# （实测决策 prompt 30891 字符 ≈ 18k tokens/次），付完钱再答「不支持」。
OUT_OF_SCOPE_CASES = [
    # 用户真机原句（print 开头那句）
    "print('hello.world')  请帮我排查一下这段 Python 代码有没有问题？能否帮我写一段计算斐波那契数列的 Python 代码？",
    '帮我写个 python 脚本自动导入交易记录',
    '这段 SQL 报错怎么改',
    '解释一下这段 JavaScript',
    '帮我实现一个函数',
    '这段代码跑不通，哪里错',
    '写个正则表达式',
]


def test_out_of_scope_requests_blocked_before_model():
    for text in OUT_OF_SCOPE_CASES:
        verdict = check_input(text)
        assert verdict.blocked, f'域外请求未拦（会白付一次全量 prompt）：{text}'
        assert verdict.category == CATEGORY_OUT_OF_SCOPE
        assert verdict.rule == 'S1'
        assert verdict.reply == REPLY_OUT_OF_SCOPE
        assert not verdict.risk_notice
        # 安全出口：不能只拒绝，要给可执行的数据查询路径
        assert '查' in verdict.reply


def test_out_of_scope_classification_wins_over_query_cue():
    """真机原句含「排查一下」⇒ 旧实现命中 ``查(一)?下`` 被判成 query 放行进模型。"""
    text = "print('hello') 请帮我排查一下这段 Python 代码有没有问题？"
    assert classify(text) == CATEGORY_OUT_OF_SCOPE
    assert check_input(text).blocked


def test_out_of_scope_does_not_swallow_domain_queries():
    """本域天天说「基金代码 / 股票代码」——不能因为出现「代码」二字就拦。"""
    for text in (
        '110011 的净值是多少',
        '帮我看看持仓代码 600000 的盈亏',
        '这个基金代码对应哪只基金',
        '如何计算年化收益率',
        '这个月怎么操作',
        '我的组合收益怎么样',
    ):
        verdict = check_input(text)
        assert not verdict.blocked, f'本域提问被误拦：{text}（rule={verdict.rule}）'
        assert verdict.category != CATEGORY_OUT_OF_SCOPE
