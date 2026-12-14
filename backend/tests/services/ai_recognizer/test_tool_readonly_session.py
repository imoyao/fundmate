# -*- coding: utf-8 -*-
"""工具面的「只读」不只是不 commit——还要**不进写路径**。

`database.get_session()` 退出即 `close()`，所以工具里的写**结果**从来留不下；
但 flush 已经走过 `BEGIN IMMEDIATE`，写锁在工具执行期间是真实存在的。
2026-12-09 真机：`get_portfolio_vs_benchmark` 因此与发起该轮对话的请求互锁，
两次各等 33s 后报 `database is locked`。

故 `tools._tool_session()` 统一在会话上关掉收益日历物化。本文件钉两件事：
开关真的挂上了；以及**没有**哪个工具偷偷绕开它（新增工具最容易犯）。
"""

import ast
import pathlib

from app.services.ai_recognizer import tools
from app.services.pnl import pnl_snapshot_store

_AI_DIR = pathlib.Path(__file__).resolve().parents[3] / 'app' / 'services' / 'ai_recognizer'


def _get_session_call_lines(path: pathlib.Path):
    """AST 级判据：找 `database.get_session()` 调用行。

    不用文本 `count()`：docstring 与注释里也会出现这个名字，全文匹配既会假红
    （说明文字让它变 2）也会假绿（换个写法 `getattr(database, 'get_session')` 就漏）。
    """
    tree = ast.parse(path.read_text(encoding='utf-8'))
    lines = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        func = node.func
        if func.attr == 'get_session' and isinstance(func.value, ast.Name) and func.value.id == 'database':
            lines.append(node.lineno)
    return sorted(lines)


def test_工具会话关闭物化(db):
    """`_tool_session()` 给的会话必须带着「不物化」标记。"""
    with tools._tool_session() as session:
        assert pnl_snapshot_store.materialize_enabled(session) is False
        # 同一函数在不打标记时必须是 True，否则上面的断言可能只是常数。
        assert pnl_snapshot_store.materialize_enabled(db) is True


def test_工具模块只允许_advisor_那一处裸会话():
    """所有 `tools*.py` 里裸 `database.get_session()` 只有两处合法：会话模块本身 + advisor。

    防的是**新增工具**：图省事写回裸会话，物化就立刻复活，而它照样「只读」
    （结果留不下），没人会怀疑——直到再锁一次。

    `tool_session.py` 是唯一合法的会话工厂：上下文管理器从 `tools.py` 下沉到这里
    后，`tools.py` 与所有域工具都从它取会话（逐笔流水工具亦然）。它若不再有裸
    会话，说明守卫被架空——故用 `== 1` 而不是 `<= 1`。

    `tools_advisor` 为什么豁免：`build_rebalance_interpretation` 只查投顾名录，
    零写路径、不碰 pnl 引擎，开关对它没有意义；它若哪天引入 pnl 依赖，
    这条判据的豁免理由就不成立了。
    """
    # 会话工厂：恰好 1 处（它自己就是唯一允许开会话的地方）。
    session_lines = _get_session_call_lines(_AI_DIR / 'tool_session.py')
    assert len(session_lines) == 1, (
        f'tool_session.py 里有 {len(session_lines)} 处裸会话（第 {session_lines} 行）：'
        '它是唯一会话工厂，多一处就说明守卫被架空'
    )

    # tools.py 自己：零裸会话，全部走 re-export 的 tool_session。
    tool_lines = _get_session_call_lines(_AI_DIR / 'tools.py')
    assert not tool_lines, f'tools.py 里有 {len(tool_lines)} 处裸会话（第 {tool_lines} 行）：工具体必须走 _tool_session'

    # 其余 tools*.py：至多 1 处，且只能是 advisor（理由见 docstring）。
    others = {}
    for path in sorted(_AI_DIR.glob('tools*.py')):
        if path.name in ('tools.py', 'tool_session.py'):
            continue
        lines = _get_session_call_lines(path)
        if lines:
            others[path.name] = lines
    total = sum(len(v) for v in others.values())
    assert total <= 1, f'工具模块出现 {total} 处裸会话（{others}）：物化会绕过只读开关'
    if total == 1:
        assert list(others) == ['tools_advisor.py'], f'豁免只给 tools_advisor，实际是 {list(others)}'
