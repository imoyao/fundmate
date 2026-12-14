# -*- coding: utf-8 -*-
"""逐笔流水工具（list_transactions）回归网。

三条判据：
1. **注册与归类**：工具进 TOOLS_METADATA / account 域 / 能力标签 / 时间口径表，
   否则窄域提问里永久隐身（test_tool_budget 的集合相等会红）；
2. **筛选与投影口径**：symbol / 区间 / 类型映射到与页面同一套 filters，
   items 只留叙事需要的列、摘录不超过上限、total 用服务层的全量；
3. **契约消费**：返回 items 行数组能被叙事块解析器与投影层直接消费，
   且摘录不会撑爆 prompt。

真库实证（协鑫集成 12 笔）在 `scripts/check_agent_transactions_tool.py`
单独跑——pytest 用内存库（conftest 的 guard.db），塞真数据会污染真账。
"""

from app.services.ai_recognizer import (
    narrative_blocks,
    narrative_projection,
    time_scope,
    tool_domains,
    tools,
)
from app.services.ai_recognizer import tools_transactions as tt


def test_registered_and_classified():
    names = {m['name'] for m in tools.TOOLS_METADATA}
    assert 'list_transactions' in names
    assert 'list_transactions' in tool_domains.DOMAIN_TOOLS['account']
    assert 'list_transactions' in tool_domains.TOOL_LABELS
    assert 'list_transactions' in time_scope.DATE_TOOLS


def test_schema_accepts_period_and_symbol():
    meta = next(m for m in tools.TOOLS_METADATA if m['name'] == 'list_transactions')
    props = meta['parameters']['properties']
    assert {'period', 'start_date', 'end_date', 'symbol', 'limit'} <= set(props)
    # period 走 ToolExecutor 统一归一化，不许模型自己算日期（time_scope 的纪律）
    assert props['period']['enum']


def test_unknown_op_type_rejected():
    result = tools.ToolExecutor.run('list_transactions', {'op_type': 'unknown'}, {'family_id': 1})
    assert result['status'] == 'error'


def test_tool_executor_dispatches(monkeypatch):
    """派发链通：ToolExecutor.run 能按 schema 校验并落到实现函数。"""
    seen = {}

    def fake(params):
        seen.update(params)
        return {'items': [], 'total': 0, 'count': 0}

    monkeypatch.setitem(tools._FUNCTION_MAP, 'list_transactions', fake)
    result = tools.ToolExecutor.run('list_transactions', {'symbol': 'SZ002506', 'limit': 5}, {'family_id': 1})
    assert result['status'] == 'success'
    assert seen['symbol'] == 'SZ002506'
    assert seen['limit'] == 5
    assert seen['family_id'] == 1


def test_filters_and_projection(monkeypatch):
    """筛选映射 + 行投影：与页面同源的 filters，叙事能直接渲染成表格。"""
    captured = {}

    def fake_build(db, family_id, page, per_page, filters, visible_ids):
        captured.update(
            family_id=family_id,
            page=page,
            per_page=per_page,
            filters=filters,
            visible_ids=visible_ids,
        )
        row = {
            'id': 1,
            'symbol': 'SZ002506',
            'position_name': '协鑫集成',
            'type': 'buy',
            'trade_date': '2025-08-12',
            'confirm_date': '2025-08-13',
            'quantity': 1000.0,
            'price': 3.0024,
            'amount': 3002.4,
            'account_name': '招商证券',
            'status': 'done',
            'fee_breakdown': {'commission': 5.0},  # 嵌套字段应被剥掉
            'notes': '隐藏字段',
        }
        return {'data': [row] * 3, 'total': 12, 'page': page, 'per_page': per_page}

    monkeypatch.setattr(tt, 'build_transaction_list', fake_build)
    result = tt._tool_list_transactions(
        {
            'family_id': 2,
            'symbol': 'SZ002506',
            'op_type': 'buy',
            'start_date': '2025-01-01',
            'end_date': '2025-12-31',
            'limit': 3,
            'visible_ledger_ids': [7, 8],
        }
    )

    assert captured['family_id'] == 2
    assert captured['visible_ids'] == {7, 8}
    assert captured['filters'] == {
        'symbol': 'SZ002506',
        'op_type': 'buy',
        'start_date': '2025-01-01',
        'end_date': '2025-12-31',
    }
    assert captured['per_page'] == 3
    assert result['total'] == 12  # total 是全量，不是 items 条数
    assert result['count'] == 3
    assert all('fee_breakdown' not in r and 'notes' not in r for r in result['items'])
    # 叙事块解析：items 行数组 → 表格块
    table = narrative_blocks._extract_table(result)
    assert table is not None and len(table['rows']) == 3


def test_projection_note_for_truncated_transactions():
    """超过投影阈值时，说明里必须写「不是数据缺失」并给追问路径。"""
    rows = [{'symbol': f'S{i:06d}', 'type': 'buy', 'amount': float(i), 'pnl': 1.0} for i in range(40)]
    data = {'items': rows, 'total': 40, 'count': 40}
    projected = narrative_projection._project_rows(data, 'items', 'list_transactions')
    note = projected['projection']['note']
    assert '不是数据缺失' in note
    assert 'total' in note
