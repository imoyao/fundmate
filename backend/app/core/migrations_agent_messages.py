# -*- coding: utf-8 -*-
"""给 ``agent_session.messages`` 的存量轮次补稳定消息 id（#3760 P2 重新生成）.

为什么另起文件而不写进 ``migrations_agent.py``：后者被 ``scripts/guard_service_size.py``
的 BASELINE 冻在 89 行 / max_func 26，新增函数必然顶破闸门（同 ``migrations_agent.py``
自己「为什么不写进 migrations.py」的理由）。

背景：#3760 把 ``messages`` 的每一条从 ``{user, assistant}`` 升级为
``{id, user, assistant, variants?}``（契约见 ``services/ai_recognizer/turn_messages``）。
新增轮次由写入路径直接带 id，**存量行没有**——而读路径刻意不猜 id（同一行两次打开
得到两个 id 比缺 id 更糟），所以补在这里：只在**缺失**时补，已有 id 一律不动（幂等）。

方言处理：``messages`` 是 JSON 列——PG 上给 json 列绑 str 会被拒
（``column messages is of type json but expression is of type character varying``），
故 PG 走 ``CAST(:raw AS json)`` 显式转型；SQLite 的 JSON 列是 TEXT 亲和
（``CAST(... AS json)`` 在 SQLite 里会按 NUMERIC 亲和解出数字，反而把整列写坏），
故 SQLite 直接绑文本。两侧都写用例，口径与 ``_is_postgres`` 的既有分支同源。
"""

import json

from loguru import logger
from sqlalchemy import text
from sqlalchemy.engine import Engine

from app.core.migrations import _is_postgres, _table_exists
from app.core.migrations_agent import migrate_agent_session_title


def _rows(conn):
    """逐行取 (主键, messages 原文)：只读「可能有缺 id 的行」，空 messages 不参与."""
    return conn.execute(text('SELECT id, messages FROM agent_session')).fetchall()


def _fill_ids(raw) -> tuple:
    """把一行 messages 里缺 ``id`` 的条目补上；返回 (新文本|None, 补齐条数)."""
    data = raw
    if isinstance(raw, str):
        try:
            data = json.loads(raw or '[]')
        except (TypeError, ValueError):
            return None, 0
    if not isinstance(data, list):
        return None, 0
    from app.services.ai_recognizer import turn_messages  # 延迟导入：core 不依赖 services 的导入期

    filled, count = turn_messages.ensure_ids(data)
    if not count:
        return None, 0
    return json.dumps(filled, ensure_ascii=False), count


def _update_sql(is_pg: bool) -> str:
    """UPDATE 模板：PG 需要 ``CAST(... AS json)``，SQLite 直接绑文本（理由见模块注释）."""
    value = 'CAST(:raw AS json)' if is_pg else ':raw'
    return f'UPDATE agent_session SET messages = {value} WHERE id = :pk'


def migrate_agent_session_message_ids(engine: Engine) -> str:
    """给存量会话的消息补稳定 id（幂等；无可补行返回 ``[SKIP]``）."""
    if not _table_exists(engine, 'agent_session'):
        return '[SKIP] agent_session 表不存在（空库，init_db 将按新模型建表）'
    is_pg = _is_postgres(engine)
    sql = _update_sql(is_pg)
    touched = 0
    filled = 0
    with engine.connect() as conn:
        for pk, raw in _rows(conn):
            new_raw, count = _fill_ids(raw)
            if new_raw is None:
                continue
            conn.execute(text(sql), {'raw': new_raw, 'pk': pk})
            touched += 1
            filled += count
        conn.commit()
    if touched:
        logger.info(f'[OK] agent_session 补齐消息 id：{touched} 行 / {filled} 条')
        return f'[OK] 补齐消息 id：{touched} 行 / {filled} 条'
    return '[SKIP] agent_session.messages 均已有稳定 id'


def migrate_agent_session_schema(engine: Engine) -> str:
    """agent_session 行级存量的两步演进：先补 title 列（#1719），再补稳定消息 id（#3760）.

    合成一个入口只为体量：``database.py`` 的两个迁移路径各自只写一行调用
    （``core/database.py`` 被 service-size 基线冻结，逐处加调用会让它变厚）。
    两步都是幂等回填、都须先于 ``_validate_schema``；顺序无关（互不读写对方的列）。
    """
    title_result = migrate_agent_session_title(engine)
    ids_result = migrate_agent_session_message_ids(engine)
    return f'{title_result}；{ids_result}'
