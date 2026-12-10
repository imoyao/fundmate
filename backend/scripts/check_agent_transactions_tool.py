# -*- coding: utf-8 -*-
"""真库只读核对：agent 的 list_transactions 工具能查出逐笔流水。

为什么单独脚本而不塞 pytest：pytest 的 conftest 把库切到 guard.db（内存测试库），
本核对要证明的是**主理人真账 family_id=1 的 3,043 条流水里，协鑫集成逐笔能查**。
脚本零写路径，只 Call 工具实现并打印判据。

用法（worktree 内）：
  APP_ENV=development APP_INSTANCE_GUARD=0 DEV_DATABASE_URL=sqlite:///<真库> \
    PYTHONPATH=backend python backend/scripts/check_agent_transactions_tool.py
"""

from app.services.ai_recognizer.tools_transactions import _tool_list_transactions

SYMBOL = 'SZ002506'  # 协鑫集成：用户问过的标的


def main() -> int:
    result = _tool_list_transactions({'family_id': 1, 'symbol': SYMBOL, 'limit': 40})
    total = result['total']
    items = result['items']
    print(f'{SYMBOL} 逐笔流水：total={total}, items={len(items)}')
    for row in items:
        print(
            f'  {row.get("trade_date")} {row.get("type"):<8} '
            f'数量={row.get("quantity")} 价={row.get("price")} '
            f'金额={row.get("amount")} 账户={row.get("account_name")}'
        )
    assert total >= 10, f'逐笔流水不足：{total}'
    assert items, 'items 为空——工具没返回明细'
    for key in ('symbol', 'type', 'trade_date', 'quantity', 'price', 'amount'):
        assert all(key in row for row in items), f'逐笔行缺字段 {key}'
    assert items[0]['trade_date'] >= items[-1]['trade_date'], '未按有效日倒序'
    print(f'PASS：{total} 笔逐笔流水可查，字段完整、排序正确')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
