# -*- coding: utf-8 -*-
"""批次内「同日 / 同标的 / 同额」重复标注（2026-12-04 用户定调：只提醒，不拦截）。

判据本身**无法**区分「同一笔被导入两次」与「同一天真的分两笔等额买入」——
两者在账单上完全同形。所以处置只能是标注：写了 ``duplicate_warning`` 让用户在
预览里自己删多余那行，而 ``is_duplicate``（commit 里等于「跳过不落库」）必须
保持原样。本文件的第二条用例就钉这条不变式。
"""

from app.services.importer.batch_duplicate import mark_batch_duplicates
from app.services.importer.orchestrator import ImportOrchestrator


def _row(**over):
    """预览行（金额元 / 日期字符串，与前端回传同形）。"""
    row = dict(
        ledger_id=11,
        account_name='支付宝',
        symbol='008924',
        op_type='buy',
        trade_date='2025-10-15',
        confirm_date='2025-10-15',
        amount=1000.00,
        quantity=657.12,
        import_hash='h1',
        is_duplicate=False,
        error=None,
    )
    row.update(over)
    return row


def test_same_day_symbol_amount_is_marked_on_later_row_only():
    rows = [_row(import_hash='h1'), _row(import_hash='h2')]

    marked = mark_batch_duplicates(rows)

    assert marked == 1
    assert 'duplicate_warning' not in rows[0]
    assert rows[1]['duplicate_of_row'] == 1
    assert '同账户、同标的、同日' in rows[1]['duplicate_warning']
    assert '1000.00' in rows[1]['duplicate_warning']


def test_marking_never_touches_is_duplicate():
    """标注 ≠ 拦截：``is_duplicate`` 必须保持 False，否则这行会被 commit 静默跳过。"""
    rows = [_row(import_hash='h1'), _row(import_hash='h2')]

    mark_batch_duplicates(rows)

    assert [r['is_duplicate'] for r in rows] == [False, False]
    assert [r['error'] for r in rows] == [None, None]


def test_three_identical_rows_all_point_to_first():
    rows = [_row(import_hash=f'h{i}') for i in range(3)]

    assert mark_batch_duplicates(rows) == 2
    assert [r.get('duplicate_of_row') for r in rows] == [None, 1, 1]


def test_different_direction_not_marked():
    rows = [_row(import_hash='h1'), _row(import_hash='h2', op_type='sell')]

    assert mark_batch_duplicates(rows) == 0


def test_different_amount_not_marked():
    """一分钱之差就不是同额：同一天买两笔 1000 与 1000.01 是两笔真交易。"""
    rows = [_row(import_hash='h1'), _row(import_hash='h2', amount=1000.01)]

    assert mark_batch_duplicates(rows) == 0


def test_float_noise_below_one_cent_is_same_amount():
    """前端 JSON 浮点会带尾巴（1000.004），量化到分后仍是同额。"""
    rows = [_row(import_hash='h1'), _row(import_hash='h2', amount=1000.004)]

    assert mark_batch_duplicates(rows) == 1


def test_different_day_symbol_or_account_not_marked():
    rows = [
        _row(import_hash='h1'),
        _row(import_hash='h2', confirm_date='2025-10-16', trade_date='2025-10-16'),
        _row(import_hash='h3', symbol='010710'),
        _row(import_hash='h4', ledger_id=12),
        _row(import_hash='h5', ledger_id=None, account_name='招商银行'),
    ]

    assert mark_batch_duplicates(rows) == 0


def test_error_row_never_anchors_or_gets_marked():
    """解析失败的行既不当锚点也不被标注——它本来就不会落库，提示没有意义。"""
    rows = [
        _row(import_hash='bad', error='代码未识别'),
        _row(import_hash='h2'),
        _row(import_hash='h3'),
    ]

    assert mark_batch_duplicates(rows) == 1
    assert 'duplicate_warning' not in rows[0]
    assert rows[2]['duplicate_of_row'] == 2


def test_unbound_ledger_falls_back_to_account_name():
    """未绑定账本时按账户名分组：同一账户下同日同额仍是疑似重复。"""
    rows = [
        _row(import_hash='h1', ledger_id=None),
        _row(import_hash='h2', ledger_id=None),
    ]

    assert mark_batch_duplicates(rows) == 1
    assert rows[1]['duplicate_of_row'] == 1


# ── 集成：orchestrator_parse 必须真的打标（删掉调用点此用例必红）──

_THS_COLUMNS = [
    '证券代码',
    '证券名称',
    '操作',
    '成交数量',
    '成交均价',
    '成交金额',
    '发生金额',
    '佣金',
    '印花税',
    '过户费',
    '其他杂费',
    '币种',
    '交收日期',
    '合同编号',
]


def _ths_file(*contracts: str) -> bytes:
    lines = ['\t'.join(_THS_COLUMNS)]
    for contract in contracts:
        row = {
            '证券代码': '600519',
            '证券名称': '贵州茅台',
            '操作': '证券买入',
            '成交数量': '100',
            '成交均价': '1650.00',
            '成交金额': '165000.00',
            '发生金额': '-165014.50',
            '佣金': '5.00',
            '印花税': '8.50',
            '过户费': '1.00',
            '其他杂费': '0.00',
            '币种': 'CNY',
            '交收日期': '20220101',
            '合同编号': contract,
        }
        lines.append('\t'.join(str(row[c]) for c in _THS_COLUMNS))
    return ('\n'.join(lines) + '\n').encode('utf-8-sig')


def test_parse_and_preview_marks_batch_duplicate(db):
    """同日同标同额的两行买入 → 预览里第二行带提示、is_duplicate 仍为 False。"""
    orch = ImportOrchestrator(db, family_id=1)
    result = orch.parse_and_preview(_ths_file('HT-2', 'HT-9'), 'ths_stock', '测试账户', 1)

    rows = result['rows']
    assert result['total'] == 2
    assert [r.get('duplicate_of_row') for r in rows] == [None, 1]
    assert rows[1]['duplicate_warning']
    # 不变的根：标注绝不进 is_duplicate / error——那两键才决定「跳过不落库」
    assert all(r['is_duplicate'] is False for r in rows)
    assert all(r['error'] is None for r in rows)
