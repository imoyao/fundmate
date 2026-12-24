# -*- coding: utf-8 -*-
"""结构化叙事分块解析单测（#1712）。

覆盖验收标准 1 的三档降级（合规块 / 乱格式 / 完全非结构）+ 表格契约
（列序 / 截断 / kind 标注 / 嵌套防御）+ Emoji 剔除。不触网、不碰 DB。
"""

from app.services.ai_recognizer.narrative_blocks import (
    MAX_TABLE_COLS,
    MAX_TABLE_ROWS,
    parse_narrative_blocks,
)

COMPLIANT = (
    '【结论】组合整体盈利，年化收益约 10%。\n'
    '【明细】其中基金贡献主要收益，股票拖累明显。\n'
    '【风险提示】市场波动可能使收益回撤。'
)


# ── 合规块 ──
def test_compliant_text_parses_to_blocks():
    blocks = parse_narrative_blocks(COMPLIANT, tool_data=None)
    assert blocks is not None
    assert [b['type'] for b in blocks] == ['summary', 'text', 'risk']
    assert blocks[0]['text'] == '组合整体盈利，年化收益约 10%。'
    assert blocks[1]['text'] == '其中基金贡献主要收益，股票拖累明显。'
    assert blocks[2]['text'] == '市场波动可能使收益回撤。'


def test_compliant_with_row_data_builds_table_after_detail():
    data = {
        'items': [
            {
                'symbol': '110011',
                'name': '赚的基金',
                'pnl': 10.0,
                'pnl_rate': 10.0,
                'market_value': 110.0,
                'nested': {'a': 1},
            },
            {'symbol': '600000', 'name': '亏的股票', 'pnl': -10.0, 'pnl_rate': -10.0},
        ],
        'count': 2,
    }
    blocks = parse_narrative_blocks(COMPLIANT, tool_data=data)
    assert blocks is not None
    types = [b['type'] for b in blocks]
    # 表格紧跟明细节文本之后、风险提示之前
    assert types == ['summary', 'text', 'table', 'risk']
    table = blocks[2]
    keys = [c['key'] for c in table['columns']]
    # 名称+代码合成单列「标的」（asset），不再分 name/symbol 两列；
    # 嵌套字段（nested）被剥掉；count 是外层键不进列。
    assert 'asset' in keys and 'pnl' in keys and 'pnl_rate' in keys
    assert 'symbol' not in keys and 'name' not in keys
    assert 'nested' not in keys and 'count' not in keys
    kind_by_key = {c['key']: c['kind'] for c in table['columns']}
    assert kind_by_key['pnl'] == 'pnl' and kind_by_key['pnl_rate'] == 'pnl'
    assert kind_by_key['market_value'] == 'plain'
    assert table['truncated'] is False
    assert table['rows'][1]['pnl'] == -10.0


def test_table_column_cap_drops_low_priority():
    """列数上限：契约尾部低优先列先被截掉（含合成列后的新优先级）。"""
    row = {
        'symbol': '110011',
        'name': '基金',
        'quantity': 100.0,
        'avg_price': 1.0,
        'current_price': 1.1,
        'market_value': 110.0,
        'pnl': 10.0,
        'pnl_rate': 10.0,
        'cost': 100.0,
        'type': 'fund',
        'account_name': '测试账户',
    }
    blocks = parse_narrative_blocks('【结论】ok\n【明细】如下\n【风险提示】暂无', tool_data={'items': [row]})
    table = next(b for b in blocks if b['type'] == 'table')
    assert len(table['columns']) == MAX_TABLE_COLS
    keys = [c['key'] for c in table['columns']]
    # asset 合成列置顶，尾部低优先列（type/account_name）被截掉
    assert keys[0] == 'asset'
    assert 'type' not in keys and 'account_name' not in keys


def test_table_row_cap_marks_truncated():
    rows = [{'symbol': str(i), 'name': f'基金{i}', 'pnl': float(i)} for i in range(MAX_TABLE_ROWS + 5)]
    blocks = parse_narrative_blocks('【结论】ok\n【明细】如下\n【风险提示】暂无', tool_data={'items': rows})
    table = next(b for b in blocks if b['type'] == 'table')
    assert table['truncated'] is True
    assert len(table['rows']) == MAX_TABLE_ROWS


# ── 乱格式（局部契约漂移） ──
def test_missing_risk_section_still_parses():
    blocks = parse_narrative_blocks('【结论】盈利。\n【明细】如下。', tool_data=None)
    assert blocks is not None
    assert [b['type'] for b in blocks] == ['summary', 'text']


def test_out_of_marker_text_preserved_as_text_block():
    blocks = parse_narrative_blocks('开头一句。\n【结论】盈利。', tool_data=None)
    assert blocks is not None
    assert [b['type'] for b in blocks] == ['text', 'summary']
    assert blocks[0]['text'] == '开头一句。'


def test_repeated_marker_does_not_crash():
    blocks = parse_narrative_blocks('【结论】A\n【结论】B\n【明细】C', tool_data=None)
    assert blocks is not None
    summaries = [b for b in blocks if b['type'] == 'summary']
    assert len(summaries) == 2


def test_table_dropped_for_mixed_rows():
    """行内混入非 dict → 整体放弃成表，文本块不受影响（宁缺毋滥）。"""
    data = {'items': [{'symbol': 'a', 'pnl': 1}, '不是行']}
    blocks = parse_narrative_blocks('【结论】ok\n【明细】如下\n【风险提示】暂无', tool_data=data)
    assert blocks is not None
    assert all(b['type'] != 'table' for b in blocks)


def test_table_strips_nested_column_but_keeps_table():
    """行内嵌套值：剥掉该列、表格保留（缺一列好过丢一张表）。"""
    data = {'items': [{'symbol': 'a', 'meta': {'x': 1}, 'pnl': 1}]}
    blocks = parse_narrative_blocks('【结论】ok\n【明细】如下\n【风险提示】暂无', tool_data=data)
    table = next(b for b in blocks if b['type'] == 'table')
    keys = [c['key'] for c in table['columns']]
    assert 'symbol' in keys and 'pnl' in keys and 'meta' not in keys
    assert all('meta' not in row for row in table['rows'])


# ── 完全非结构（降级 None） ──
def test_plain_text_returns_none():
    assert parse_narrative_blocks('就是一段普通总结，没有小节标记。', tool_data=None) is None


def test_empty_or_non_string_returns_none():
    assert parse_narrative_blocks('', tool_data=None) is None
    assert parse_narrative_blocks(None, tool_data=None) is None
    assert parse_narrative_blocks('   \n  ', tool_data=None) is None


# ── Emoji 剔除（后端防线，前端 stripEmoji 兜底） ──
def test_emoji_stripped_from_block_text_and_table_cells():
    text = '【结论】收益不错 😀📈\n【明细】如下 👍\n【风险提示】暂无'
    data = {'items': [{'symbol': '110011', 'name': '基金🚀', 'pnl': 1.0}]}
    blocks = parse_narrative_blocks(text, tool_data=data)
    assert all('😀' not in b.get('text', '') for b in blocks if b['type'] != 'table')
    table = next(b for b in blocks if b['type'] == 'table')
    assert all('🚀' not in str(v) for row in table['rows'] for v in row.values())


# ── 展示标签（agent 表格英文表头/枚举值根治） ──
def _table_of(items):
    blocks = parse_narrative_blocks('【结论】ok\n【明细】如下\n【风险提示】暂无', tool_data={'items': items})
    return next(b for b in blocks if b['type'] == 'table')


def test_contract_keys_outside_old_contract_get_chinese_headers():
    """收益归因的 asset_type/ledger_id/positions_count/contribution_pct 不再裸奔英文表头。"""
    table = _table_of(
        [
            {
                'symbol': '160222',
                'name': '国泰食品饮料',
                'pnl': 18058.96,
                'asset_type': 'fund',
                'ledger_id': 12,
                'positions_count': 1,
                'contribution_pct': 4.56,
            }
        ]
    )
    labels = {c['key']: c['label'] for c in table['columns']}
    assert labels.get('asset') == '标的'
    assert labels.get('asset_type') == '资产类型'
    assert labels.get('positions_count') == '持仓数'
    assert labels.get('contribution_pct') == '贡献占比(%)'
    # 无纯 ASCII 英文表头（中文里「账户ID」含 ID 属专有缩写，允许）
    assert all(not c['label'].isascii() for c in table['columns'])


def test_asset_type_and_enum_values_translated_to_chinese():
    """单元格里的英文枚举（asset_type/type/status）转成中文，用户读得懂。"""
    table = _table_of(
        [
            {'symbol': 'sh688388', 'name': '嘉元科技', 'pnl': 1.0, 'asset_type': 'stock'},
            {
                'symbol': '160222',
                'name': '食品饮料',
                'pnl': 2.0,
                'asset_type': 'fund',
                'type': 'buy',
                'status': 'success',
            },
        ]
    )
    assert table['rows'][0]['asset_type'] == '股票'
    assert table['rows'][1]['asset_type'] == '基金'
    assert table['rows'][1]['type'] == '买入'
    assert table['rows'][1]['status'] == '成功'


def test_name_and_symbol_merge_into_single_asset_column():
    """名称+代码合成「名称（代码）」单列，不再占满屏宽。"""
    table = _table_of([{'symbol': '110011', 'name': '易方达中小盘', 'pnl': 10.0}])
    keys = [c['key'] for c in table['columns']]
    assert 'asset' in keys and 'symbol' not in keys and 'name' not in keys
    assert table['rows'][0]['asset'] == '易方达中小盘（110011）'


def test_ledger_id_replaced_by_account_name_when_available():
    """账户 ID 对用户无意义：有账户名时展示层只显示账户名。"""
    table = _table_of(
        [
            {
                'symbol': '110011',
                'name': '某基金',
                'pnl': 10.0,
                'ledger_id': 26,
                'account_name': '我的券商账户',
            }
        ]
    )
    keys = [c['key'] for c in table['columns']]
    assert 'account_name' in keys
    assert 'ledger_id' not in keys


def test_raw_tool_items_untouched_by_display_transform():
    """展示层变换不改工具原始 items——评估集断言的原始 key（如 contribution_pct）仍在。"""
    items = [
        {
            'symbol': '110011',
            'name': '某基金',
            'pnl': 10.0,
            'asset_type': 'fund',
            'contribution_pct': 3.2,
        }
    ]
    parse_narrative_blocks('【结论】ok\n【明细】如下\n【风险提示】暂无', tool_data={'items': items})
    # 原始 items 未被就地改写（展示层在副本上做变换）
    assert items[0]['symbol'] == '110011'
    assert items[0]['asset_type'] == 'fund'
    assert items[0]['contribution_pct'] == 3.2
