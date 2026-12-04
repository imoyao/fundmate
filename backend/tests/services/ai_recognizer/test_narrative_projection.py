# -*- coding: utf-8 -*-
"""叙事轮数据投影（#3430）：行数组 → 聚合计数 + 首尾摘录。

要钉住的是三件事，缺一条就会以另一种故障暴露出来：

1. **真的压下来了**（100 行 → 16 行 + 计数），否则等于没做；
2. **摘录不被读成缺失**：说明句必须在，且明确禁止「数据里没有」；
3. **不许求和**：摘录行求和是「两端之和」，不是合计——模型照着求和就是错账。
"""

from app.services.ai_recognizer import narrative_projection, narrative_runner


def _rows(count: int, *, with_pnl: bool = True):
    rows = []
    for i in range(count):
        row = {'symbol': f'{i:06d}', 'name': f'标的{i}'}
        if with_pnl:
            row['pnl'] = 1.0 if i % 3 else -1.0
        rows.append(row)
    return rows


def test_long_row_list_is_projected():
    data = {'items': _rows(100), 'count': 100}
    out = narrative_projection.project(data, 'list_position_pnl')

    assert len(out['items']) == 16, '首 8 + 末 8'
    assert [r['name'] for r in out['items'][:2]] == ['标的0', '标的1']
    assert [r['name'] for r in out['items'][-2:]] == ['标的98', '标的99']
    assert out['count'] == 100, 'count 仍是全量条数，不是摘录条数'
    assert out['projection'] == {
        'total': 100,
        'shown': 16,
        'omitted': 84,
        'note': out['projection']['note'],
    }


def test_note_forbids_reading_omission_as_missing_data():
    note = narrative_projection.project({'items': _rows(100)}, 'list_position_pnl')['projection']['note']
    assert '不是数据缺失' in note
    assert '未逐条列出' in note
    assert '不要对它们求和' in note


def test_note_carries_followup_hint_only_for_position_tool():
    """投影拿掉了中间行，必须有「怎么追问」的出口，否则用户会被卡在「查不到」。"""
    pos = narrative_projection.project({'items': _rows(100)}, 'list_position_pnl')['projection']['note']
    other = narrative_projection.project({'items': _rows(100)}, 'get_return_attribution')['projection']['note']
    assert '按代码精确查' in pos
    assert '按代码精确查' not in other


def test_short_list_is_returned_untouched():
    data = {'items': _rows(20), 'count': 20}
    assert narrative_projection.project(data) is data, '行数不够时不该改对象（少一段说明也是钱）'


def test_sign_counts_are_computed_over_all_rows_not_only_the_excerpt():
    """盈利/亏损条数来自**全量**（免费算），不是摘录的 16 行——否则「共几只亏」就是错的。"""
    note = narrative_projection.project({'items': _rows(100)}, 'list_position_pnl')['projection']['note']
    assert '盈利 66 条' in note
    assert '亏损 34 条' in note


def test_missing_pnl_field_drops_sign_counts():
    note = narrative_projection.project({'items': _rows(100, with_pnl=False)})['projection']['note']
    assert '盈利' not in note, '有一行没有 pnl 就整体不给，不拿部分样本冒充全量'


def test_plan_steps_are_projected_independently():
    big = {'items': _rows(100), 'count': 100}
    small = {'navs': []}
    data = {'steps': [{'tool': 'list_position_pnl', 'data': big}, {'tool': 'get_fund_nav', 'data': small}]}

    out = narrative_projection.project(data)

    assert len(out['steps'][0]['data']['items']) == 16
    assert out['steps'][1]['data'] is small, '没有行数组的那一步原样保留'
    assert len(data['steps'][0]['data']['items']) == 100, '不得原地修改入参'


def test_projection_is_idempotent():
    once = narrative_projection.project({'items': _rows(100)}, 'list_position_pnl')
    assert narrative_projection.project(once, 'list_position_pnl') is once


def test_non_row_payload_is_untouched():
    data = {'available': False, 'hint': '部分可见'}
    assert narrative_projection.project(data, 'get_rebalance_reference') is data


def test_run_narrative_prompt_carries_the_projection():
    """接线锁：投影必须真的进 prompt——只测 project() 时删掉那行调用也全绿。"""
    captured = {}

    def fake_call(**kwargs):
        captured['prompt'] = kwargs['content'][0]['text']
        return '【结论】ok'

    narrative_runner.run_narrative(
        fake_call,
        user_input='哪些赚得最多、哪些亏得最多',
        tool_name='list_position_pnl',
        result={'data': {'items': _rows(100), 'count': 100}},
        system_prompt='S',
        usage={},
        cancel_check=lambda: False,
    )

    prompt = captured['prompt']
    assert '"标的0"' in prompt and '"标的99"' in prompt, '两端必须在'
    assert '"标的50"' not in prompt, '中间行必须已被摘掉'
    assert '中间 84 条未逐条列出' in prompt
