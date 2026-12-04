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
