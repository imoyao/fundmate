#!/usr/bin/env python
"""用同花顺爱基金轻通道补 `fund_periodic_report_metrics` 的机构/个人占比（#4211）。

## 为什么单开轻通道

东财公告正文接口分页慢且对本机 IP 风控；同花顺持有人结构页一次 HTML 请求
即给出报告截止日全史，10 只目标基金只需 10 次请求即可把机构占比补齐。
本脚本**只补空位，不覆盖正文解析值**（见 `fill_periodic_report_holder_ratio`），
经理自持区间 / 盈利投资者占比 / 加权平均净值利润率仍由定期报告正文提供。

## 用法

    python scripts/backfill_ths_holder_ratio.py                 # dry-run
    python scripts/backfill_ths_holder_ratio.py --apply         # 写入默认真库
    python scripts/backfill_ths_holder_ratio.py --codes 001513,001217 --apply --db D:/codes/fundmate/backend/invest.db

数据库路径显式解析为绝对路径，按当前 `APP_ENV` 覆盖生效的库变量并预检文件存在，
不受执行 cwd 影响（`sqlite:///./invest.db` 是相对 cwd 的，易误建空库，见 #2344）。
"""

from __future__ import annotations

import argparse
import os
import pathlib
import sys

_BACKEND = pathlib.Path(__file__).resolve().parents[1] / 'backend'
sys.path.insert(0, str(_BACKEND))

#: 目标池：P8-1 代表基金 10 只。
DEFAULT_CODES = '001513,001217,009402,006567,005491,001044,002095,161725,001856,118001'


def main() -> int:
    parser = argparse.ArgumentParser(description='同花顺持有人结构轻通道回填（#4211）')
    parser.add_argument('--codes', default=DEFAULT_CODES, help='逗号分隔的 6 位基金代码')
    parser.add_argument('--db', default=None, help='SQLite 绝对路径；默认 <repo>/backend/invest.db')
    parser.add_argument('--apply', action='store_true', help='实际写库；默认只 dry-run')
    args = parser.parse_args()

    codes = [c.strip() for c in args.codes.split(',') if c.strip()]
    if not codes:
        print('目标池为空，退出')
        return 0

    db_path = pathlib.Path(args.db).resolve() if args.db else (_BACKEND / 'invest.db').resolve()
    if not db_path.exists():
        print(f'目标数据库不存在，拒绝静默建空库: {db_path}')
        return 1
    # 按当前 APP_ENV 设置**实际生效**的库变量，并清掉其余候选，避免被静默覆盖（#2344）。
    for var in ('TURSO_DATABASE_URL', 'STAGING_DATABASE_URL', 'DATABASE_URL', 'DEV_DATABASE_URL'):
        os.environ.pop(var, None)
    env = os.getenv('APP_ENV', 'production')
    winner = 'DEV_DATABASE_URL' if env == 'development' else ('STAGING_DATABASE_URL' if env == 'staging' else 'DATABASE_URL')
    os.environ[winner] = f'sqlite:///{db_path.as_posix()}'
    print(f'数据库: {db_path}（{winner} / APP_ENV={env}）  模式: {"apply" if args.apply else "dry-run"}')

    from app.core.database import check_database_target_ready, get_db  # noqa: PLC0415

    blocker = check_database_target_ready()
    if blocker:
        print(f'数据库预检未通过: {blocker}')
        return 1
    from app.services.adapters.ths_f10_holder_structure import fetch_holder_ratio  # noqa: PLC0415
    from app.services.fund.fund_periodic_report_store import fill_periodic_report_holder_ratio  # noqa: PLC0415

    total_inserted = total_updated = fetched = 0
    for code in codes:
        rows = fetch_holder_ratio(code)
        if not rows:
            print(f'  [{code}] 无数据')
            continue
        fetched += 1
        latest = rows[0]
        if args.apply:
            with get_db() as db:
                inserted, updated = fill_periodic_report_holder_ratio(db, code, rows, commit=True)
        else:
            inserted, updated = 0, 0
        total_inserted += inserted
        total_updated += updated
        print(
            f'  [{code}] 期数={len(rows)} 最新={latest["report_date"]} '
            f'机构={latest["institution_share_ratio"]} 个人={latest["retail_share_ratio"]} '
            f'inserted={inserted} filled={updated}'
        )
    print(f'统计: 取数成功 {fetched}/{len(codes)}，新增 {total_inserted} 行，补空 {total_updated} 行')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
