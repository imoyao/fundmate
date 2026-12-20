# -*- coding: utf-8 -*-
"""叙事轮 prompt 的语言契约（2026-12-04 用户实测：回答里出现「等级为 caution」）。

问题不是模型不听话，是**数据里只有英文枚举**：`level: "caution"` 直接进 prompt，
模型转述时只能照抄。修法两层，本文件钉住第二层——

1. 数据层（``rebalance_reference_rules``）给每个信号补 ``level_label`` 中文标签；
2. 契约层（``narrative_prompt.LANGUAGE_CONTRACT``）要求：英文取值必须译，不得照抄。

只钉「禁止词清单」是不够的（枚举随工具增长，清单必然漏），所以判据是
「prompt 里给出了翻译规则 + 指到了中文标签字段」。
"""

from app.services.ai_recognizer import narrative_prompt, narrative_runner

Q = '帮我看看持仓有没有需要关注的再平衡信号？'


def _prompt(tool_name='get_rebalance_reference', data_json='{"signals": []}'):
    return narrative_runner.build_prompt(
        user_input=Q,
        tool_name=tool_name,
        result={'data': {'signals': []}},
        data_json=data_json,
        thinking_param=None,
    )


def test_prompt_requires_chinese_for_english_enums():
    prompt = _prompt()
    assert '面向用户的文字一律用中文' in prompt
    assert 'info / watch / caution' in prompt, '必须点名真实枚举，泛指「英文取值」模型会漏'
    assert '不要原样写进回答' in prompt


def test_prompt_points_at_level_label_as_the_word_to_use():
    """指到字段名，模型才知道中文标签在哪儿；只说「译成中文」它仍会自己编。"""
    assert 'level_label' in _prompt()


def test_language_contract_applies_to_every_tool():
    """契约是全局的，不挂在单个工具语义上——换工具也必须带。"""
    for tool in ('get_market_temperature', 'list_position_pnl', 'get_rebalance_reference'):
        assert narrative_prompt.LANGUAGE_CONTRACT in _prompt(tool_name=tool)


def test_language_contract_survives_after_source_data():
    """排在数据之后：模型先读到英文取值，紧接着被告知「这些词要译」。"""
    prompt = _prompt()
    assert prompt.index('基于以下分析数据') < prompt.index('面向用户的文字一律用中文')


# ── 三小节契约：不许另起「缺什么」小节（#3434 真机实测）──────────────
# 旧契约有一句**无条件**的「数据里没有的信息（如数据来源、未包含的指标）明确说明
# 这份数据里没有」。模型把它读成「必须写一节声明缺什么」，于是长出两种坏形态：
#   ① 答「收益主要来自哪里」时冒出「四、这份数据里没有的信息」+「这些内容我无法回答」
#      （空小节，且违反「不得增删」）；
#   ② 答「一共赚了多少」时罗列「没有区间拆分、没有各持仓单独盈亏、没有数据来源」
#      ——用户没问的缺口，列出来等于答非所问。
# 更糟的是它与 ``narrative_projection`` 的「这是摘录不是缺失」互相打架。


def test_contract_forbids_extra_gap_section():
    prompt = _prompt()
    assert '不要另起' in prompt
    assert '用户没问到的缺口不要主动罗列' in prompt


def test_contract_keeps_gap_disclosure_for_asked_points():
    """禁止罗列 ≠ 允许回避：用户问到的、数据确实没有的，仍要说「这项数据里没有」。"""
    prompt = _prompt()
    assert '这项数据里没有' in prompt
    assert '不要回避' in prompt


def test_contract_bans_numbered_subquestion_layout():
    """2026-12-10 用户实测：四连问被答成「子问一/子问二」编号排布，逐条塞缺口。

    语气规则必须与 D106 分段要求兼容：数据点仍按段分开（数字归属判据依赖分段），
    禁的是编号式排布与逐条重复缺口话术。
    """
    prompt = _prompt()
    assert '不要用「子问一/子问二」这类编号' in prompt
    assert '合并成一句话' in prompt


def test_old_unconditional_gap_sentence_is_gone():
    """回归锁：旧句式被加回来时，上面两条仍可能命中，bug 会静默复活。"""
    assert '如数据来源、未包含的指标' not in narrative_prompt.OUTPUT_CONTRACT


# ── 2026-12-20 真机：模型把工具出参逐字段念成散文（会话 58d779f5）──────────
def test_contract_forbids_field_by_field_dump():
    """不逐字段复述：用户问「收益怎么样」，不是要一份字段清单。"""
    prompt = _prompt()
    assert '不要逐字段复述工具返回' in prompt
    assert '1~3 个数字' in prompt


def test_language_contract_covers_real_tool_keys():
    """举例清单必须覆盖真实出参 key（``XIRR`` 是那次真机漏出来的词）。"""
    contract = narrative_prompt.LANGUAGE_CONTRACT
    for token in ('XIRR', 'net_invested', 'total_invested', 'current_value', 'pnl_rate'):
        assert token in contract, f'{token} 没进语言契约'
    assert '不要解释这些标识本身' in contract
