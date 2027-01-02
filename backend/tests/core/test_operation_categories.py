# -*- coding: utf-8 -*-
"""M29/P5 #4293：四类新品类（货基 / 逆回购 / 投顾组合 / 银行理财）操作注册闭环。

每个品类验证两件事：
1. 导入侧别名能 resolve 到注册表操作码（导入通道的 operation_code 归口）；
2. 手动/导入两条通道写流水时同一 code 可落 `operation_code`（标注值域校验通过）。
"""

import ast
from pathlib import Path

import pytest

from app.core.asset_operations import OPERATIONS
from app.core.operation_alias import resolve_operation_code
from app.domains.ledgers.models import Ledger
from app.domains.transactions.models import Transaction
from app.services.position.position_entry_normalize import KNOWN_OP_TYPES
from app.services.transaction import TransactionService

_CATEGORIES = {
    'money_fund': {
        'import_aliases': [
            ('活期宝即充即用', 'buy', 'money_fund_buy'),
            ('收益发放', 'deposit', 'money_fund_income'),
        ],
        'codes': ['money_fund_buy', 'money_fund_sell', 'money_fund_income'],
    },
    'reverse_repo': {
        'import_aliases': [('通用回购逆回', 'buy', 'reverse_repo')],
        'codes': ['reverse_repo', 'reverse_repo_settle'],
    },
    'portfolio': {
        'import_aliases': [
            ('资管计划实时', 'buy', 'portfolio_buy'),
            ('资管T0取现拨', 'sell', 'portfolio_sell'),
        ],
        'codes': ['portfolio_buy', 'portfolio_sell'],
    },
    'bank_wealth': {
        'import_aliases': [],
        'codes': ['bank_wealth_buy', 'bank_wealth_settle'],
    },
}


@pytest.mark.parametrize('category,spec', sorted(_CATEGORIES.items()))
def test_category_operations_registered(category, spec):
    for code in spec['codes']:
        op = OPERATIONS[code]
        assert category in op.asset_classes
    for alias, txn_type, expected in spec['import_aliases']:
        assert resolve_operation_code(alias, txn_type, category) == expected


@pytest.mark.parametrize('category,spec', sorted(_CATEGORIES.items()))
def test_category_manual_and_import_annotations(db, category, spec):
    """手动 + 导入两条通道都能把该品类的操作码落到 operation_code（值域校验同源）。"""
    ledger = Ledger(name=f'{category}账户', ledger_type='stock', family_id=1)
    db.add(ledger)
    db.commit()
    code = spec['codes'][0]

    manual = TransactionService.create(
        db=db,
        ledger_id=ledger.id,
        family_id=1,
        txn_type='buy',
        symbol=f'TEST-{category}',
        quantity=0,
        price=0,
        amount=100,
        source='manual',
        operation_code=code,
    )
    imported = TransactionService.create(
        db=db,
        ledger_id=ledger.id,
        family_id=1,
        txn_type='buy',
        symbol=f'TEST-{category}',
        quantity=0,
        price=0,
        amount=100,
        import_hash=f'hash-{category}',
        operation_code=code,
        operation_origin='import',
    )
    db.commit()
    assert manual.operation_code == code and manual.operation_origin == 'manual'
    assert imported.operation_code == code and imported.operation_origin == 'import'
    assert db.query(Transaction).filter_by(operation_code=code).count() == 2


def test_position_dispatch_ops_are_in_whitelist():
    """手动记账执行器分派面与白名单不得漂移（每个手动 op 只有一个分派入口）。"""
    path = Path(__file__).resolve().parents[2] / 'app' / 'services' / 'position' / 'position_service.py'
    tree = ast.parse(path.read_text(encoding='utf-8'))
    dispatch = next(
        node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == 'dispatch_position_op'
    )
    literals: set[str] = set()
    for node in ast.walk(dispatch):
        if isinstance(node, ast.Compare) and isinstance(node.left, ast.Name) and node.left.id == 'op_type':
            for comparator in node.comparators:
                if isinstance(comparator, ast.Constant) and isinstance(comparator.value, str):
                    literals.add(comparator.value)
                elif isinstance(comparator, (ast.Tuple, ast.List, ast.Set)):
                    for elt in comparator.elts:
                        if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                            literals.add(elt.value)
    assert literals <= KNOWN_OP_TYPES, (
        f'dispatch_position_op 出现白名单外的 op_type：{sorted(literals - KNOWN_OP_TYPES)}'
    )
