# -*- coding: utf-8 -*-
"""修复 ``sync_logs`` 里的假绿：有取数失败、零落库、零跳过却标 ``success`` 的历史轮次。

## 为什么需要这个脚本

``#3547`` 实测（只读查询）：``advisor_portfolio_nav`` 的 id=1418 一轮
``{total: 4, success: 0, skipped: 0, failed: 3, empty_series: ['XCOVSEX']}``，
status 却是 ``success``；而同因的 1395 / 1365 / 1303（``total=3/failed=3``）都是 ``failed``。
同一故障形态两种状态输出，任何基于 ``status='success'`` 的验收都会被假绿骗过。

成因是基类判据 ``failed >= total`` 被「抓到但上游给空序列」的组合抬高了分母
（3 个失败 + 1 个空 ⇒ ``3 >= 4`` 不成立）。代码侧已由
``AdvisorPortfolioNavSyncJob._decide_final_status`` 修掉（只防新增），存量不会自愈。

## 判据：只改「一无所获」的轮次，其余只出清单

四条同时成立才动：

- ``status == 'success'``；
- ``stats`` 可解析且 ``errors`` 非空（确实有失败）；
- ``success == 0``（一条都没落库）；
- ``skipped == 0``（**没有任何「通过校验但被去重」的正常项**）。

第四条是关键守卫：``fund_style`` 的 id=1246 是 ``{total: 194, failed: 1, skipped: 193}``
—— 193 个是合法跳过、1 个失败属「部分失败」，按设计就该是 ``success``。
只看前三条会把它误改成 ``failed``。

## 不变量

- **只改 ``status`` 一列**；``stats`` / ``error_detail`` / ``started_at`` / ``finished_at``
  一律不动（``error_detail`` 已含那几条 errors，改它等于篡改审计原文）；
- 幂等：改完重跑命中 0 行；
- 默认 dry-run，``--apply`` 才写且自动备份；单事务 + 逐列断言。

## 用法（backend 目录）

    pdm run python scripts/repair_sync_log_false_success.py           # 预览
    pdm run python scripts/repair_sync_log_false_success.py --apply   # 真正修复
"""

from __future__ import annotations

import argparse
import ast
import os
import shutil
import sqlite3
import sys
from dataclasses import dataclass
from datetime import datetime
from typing import List, Optional

_DEFAULT_DB = os.getenv('DATABASE_URL', 'sqlite:///./invest.db')

#: 写库后必须逐行不变的列（审计原文一个字都不能动）
FROZEN_COLUMNS = ('job_name', 'stats', 'error_detail', 'started_at', 'finished_at', 'full_sync')


@dataclass
class Proposal:
    """一条待改写的审计行。"""

    log_id: int
    job_name: str
    started_at: str
    total: int
    failed: int
    skipped: int
    reason: str


def _resolve_path(db_arg: Optional[str]) -> str:
    url = db_arg or _DEFAULT_DB
    if url.startswith('sqlite:///'):
        url = url.replace('sqlite:///', '', 1)
    if not os.path.isabs(url):
        url = os.path.abspath(url)
    return url


def _backup(path: str) -> str:
    stamp = datetime.now().strftime('%Y%m%d%H%M%S')
    bak = f'{path}.bak.{stamp}'
    shutil.copy2(path, bak)
    return bak


def _parse_stats(raw: Optional[str]) -> Optional[dict]:
    """``sync_logs.stats`` 存的是 ``str(dict)``（不是 JSON），故用 literal_eval。"""
    if not raw:
        return None
    try:
        data = ast.literal_eval(raw)
    except (ValueError, SyntaxError):
        return None
    return data if isinstance(data, dict) else None


def _discover(conn: sqlite3.Connection) -> tuple:
    """按判据分拣：``(待改, 跳过说明)``。

    跳过原因分开记，是为了让人能判断「这一条为什么没被改」——清单比汇总数字有用。
    """
    todo: List[Proposal] = []
    skipped: List[Proposal] = []
    rows = conn.execute(
        "SELECT id, job_name, started_at, stats FROM sync_logs WHERE status='success' ORDER BY id"
    ).fetchall()
    for log_id, job_name, started_at, raw in rows:
        stats = _parse_stats(raw)
        if stats is None:
            continue
        errors = stats.get('errors') or []
        success = stats.get('success') or 0
        skipped_count = stats.get('skipped') or 0
        failed = stats.get('failed') or 0

        base = Proposal(
            log_id=int(log_id),
            job_name=str(job_name or ''),
            started_at=str(started_at or ''),
            total=stats.get('total') or 0,
            failed=failed,
            skipped=skipped_count,
            reason='',
        )
        if not errors:
            continue
        if success:
            continue
        if skipped_count:
            base.reason = '有合法跳过项（skipped>0），属「部分失败 + 有正常处理」，按设计保留 success'
            skipped.append(base)
            continue
        if not failed:
            continue
        base.reason = '有取数失败、零落库、零跳过 ⇒ 本轮一无所获，应为 failed'
        todo.append(base)
    return todo, skipped


def _row(conn: sqlite3.Connection, log_id: int) -> tuple:
    cols = ', '.join(FROZEN_COLUMNS)
    return conn.execute(f'SELECT id, {cols}, status FROM sync_logs WHERE id=?', (log_id,)).fetchone()


def main() -> int:
    parser = argparse.ArgumentParser(description='修复 sync_logs 假绿（有失败/零落库/零跳过却标 success）')
    parser.add_argument('--db', default=None, help='数据库路径（默认取 DATABASE_URL / ./invest.db）')
    parser.add_argument('--apply', action='store_true', help='真正写库（默认只预览）')
    parser.add_argument('--quiet', action='store_true', help='只看汇总，不逐行打印')
    args = parser.parse_args()

    path = _resolve_path(args.db)
    print(f'目标数据库: {path}')
    if not os.path.exists(path):
        print('数据库文件不存在，无需修复。')
        return 0

    conn = sqlite3.connect(path)
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if 'sync_logs' not in tables:
            print('缺少 sync_logs 表，无需修复。')
            return 0

        todo, skipped = _discover(conn)
        print(f'\n=== 待修复（success → failed）：{len(todo)} 行 ===')
        if todo and not args.quiet:
            for p in todo:
                print(
                    f'  id={p.log_id} {p.job_name} {p.started_at} total={p.total} failed={p.failed} skipped={p.skipped}'
                )
                print(f'      依据: {p.reason}')
        print(f'\n=== 保持 success（有合法跳过项）：{len(skipped)} 行 ===')
        if skipped and not args.quiet:
            for p in skipped:
                print(
                    f'  id={p.log_id} {p.job_name} {p.started_at} total={p.total} failed={p.failed} skipped={p.skipped}'
                )
                print(f'      依据: {p.reason}')

        print(f'\n汇总：待修复 {len(todo)} 行，保留 success {len(skipped)} 行。')

        if not args.apply:
            print('\n（dry-run）未做任何修改。确认清单后加 --apply 执行；执行前会自动备份。')
            return 0
        if not todo:
            print('\n无需修复，status 已诚实。')
            return 0

        bak = _backup(path)
        print(f'\n[OK] 已备份至 {bak}')

        ids = [p.log_id for p in todo]
        before = {i: _row(conn, i) for i in ids}
        try:
            conn.execute('BEGIN')
            for p in todo:
                conn.execute("UPDATE sync_logs SET status='failed' WHERE id=?", (p.log_id,))

            after = {i: _row(conn, i) for i in ids}
            for i in ids:
                assert before[i][1:-1] == after[i][1:-1], f'id={i} 冻结列被改动，已回滚'
                assert after[i][-1] == 'failed', f'id={i} status 未改成功'
            changed = conn.execute(
                f"SELECT COUNT(*) FROM sync_logs WHERE id IN ({','.join('?' * len(ids))}) AND status='failed'",
                ids,
            ).fetchone()[0]
            assert changed == len(todo), f'受影响行数不符：{changed} != {len(todo)}'
            conn.commit()
        except Exception as exc:  # noqa: BLE001 — 任何断言失败都要整体回滚
            conn.rollback()
            print(f'\n[FAIL] {exc}')
            return 1

        print(f'[OK] 修复完成：{len(todo)} 行（stats / error_detail 等审计原文未动）。重跑应为 0 行。')
        return 0
    finally:
        conn.close()


if __name__ == '__main__':
    sys.exit(main())
