# -*- coding: utf-8 -*-
"""回填历史「经理研究报告已生成」通知里的经理姓名（存量收编）。

背景：就绪通知上线初期标题固定为「经理研究报告已生成」、正文只有 ``MGR_<code>``，
消息盒里多条并排时分不清是哪位经理的报告。新口径把经理姓名写进 title/body，
本脚本把已发出的旧行按同一口径回填（只改 ``notifications`` 的 title / body，
不动 source_key / dedup_key / 已读态）。

幂等：已带姓名的行不会重复更新；查不到经理名称的行跳过，不编造。

用法（backend 目录）：
    pdm run python scripts/backfill_manager_report_notification_names.py            # DRY-RUN（默认）
    pdm run python scripts/backfill_manager_report_notification_names.py --apply    # 执行回填
    pdm run python scripts/backfill_manager_report_notification_names.py --db <path>
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

DEFAULT_DB = Path(__file__).resolve().parent.parent / 'invest.db'
SOURCE_TYPE = 'manager_report_ready'


def _bare_code(source_key: str) -> str:
    value = (source_key or '').strip()
    if value.startswith('MGR_'):
        return value[4:]
    return value


def _manager_names(conn: sqlite3.Connection) -> dict[str, str]:
    return {
        str(code).strip().lower(): str(name).strip()
        for code, name in conn.execute('SELECT mgr_code, name FROM managers').fetchall()
        if code and name and str(name).strip()
    }


def plan(conn: sqlite3.Connection) -> list[tuple[int, str, str, str, str]]:
    """返回待更新行：(id, 新 title, 新 body, 旧 title, 旧 body)。"""
    names = _manager_names(conn)
    rows = conn.execute(
        'SELECT id, source_key, title, body FROM notifications WHERE source_type = ? ORDER BY id',
        (SOURCE_TYPE,),
    ).fetchall()
    updates = []
    for row_id, source_key, title, body in rows:
        code = _bare_code(str(source_key or ''))
        name = names.get(code.lower())
        if not name:
            print(f'  [跳过] notification={row_id} source_key={source_key!r} 查不到经理名称')
            continue
        new_title = f'{name}的研究报告已生成'
        new_body = f'{name}（{source_key}）的研究报告已就绪，点击查看'
        if title == new_title and body == new_body:
            continue
        updates.append((row_id, new_title, new_body, title or '', body or ''))
    return updates


def run(db_path: Path, apply: bool) -> int:
    if not db_path.exists():
        print(f'数据库不存在：{db_path}')
        return 1
    mode = 'file:' + str(db_path) + '?mode=ro' if not apply else str(db_path)
    conn = sqlite3.connect(mode, uri=not apply)
    try:
        updates = plan(conn)
        print(f'[{"APPLY" if apply else "DRY-RUN"}] 待回填 {len(updates)} 条（库：{db_path}）')
        for row_id, new_title, new_body, old_title, old_body in updates:
            print(f'  #{row_id}: {old_title!r} / {old_body!r} -> {new_title!r} / {new_body!r}')
        if not apply or not updates:
            if not apply:
                print('加 --apply 执行回填')
            return 0
        with conn:
            conn.executemany(
                'UPDATE notifications SET title = ?, body = ? WHERE id = ?',
                [(new_title, new_body, row_id) for row_id, new_title, new_body, _, _ in updates],
            )
        print(f'已回填 {len(updates)} 条')
        return 0
    finally:
        conn.close()


def main() -> int:
    parser = argparse.ArgumentParser(description='回填经理报告就绪通知的经理姓名')
    parser.add_argument('--db', type=Path, default=DEFAULT_DB)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    return run(args.db, args.apply)


if __name__ == '__main__':
    sys.exit(main())
