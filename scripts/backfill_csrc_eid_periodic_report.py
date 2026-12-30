#!/usr/bin/env python
"""用证监会电子披露站 PDF（**不落盘**）补 `fund_periodic_report_metrics` 核心字段（#4222）。

## 用途与边界

东财公告正文接口存在窗口限制时，证监会电子披露站提供同一份定期报告的原生文本
PDF。本脚本在**内存**中完成「取 PDF 字节 → pdfplumber 抽取文本 → 共用
`em-notice-periodic-v5` 解析器 → 补空式写库」，PDF 与文本均不落盘、不进对象存储。
写入口 `save_csrc_periodic_report_metrics` 只补 `None` 位，不覆盖东财正文解析值；
同花顺占比占位行会升级为完整正文指标行。

## 用法

    python scripts/backfill_csrc_eid_periodic_report.py                 # dry-run
    python scripts/backfill_csrc_eid_periodic_report.py --apply         # 写入默认真库
    python scripts/backfill_csrc_eid_periodic_report.py --codes 002095,161725 --max-reports 2 --apply

数据库路径显式解析为绝对路径，按当前 `APP_ENV` 设置实际生效库变量并预检存在，
不受执行 cwd 影响（见 #2344）。
"""

from __future__ import annotations

import argparse
import os
import pathlib
import sys
import time

_BACKEND = pathlib.Path(__file__).resolve().parents[1] / 'backend'
sys.path.insert(0, str(_BACKEND))

#: 目标池：P8-1 代表基金 10 只。
DEFAULT_CODES = '001513,001217,009402,006567,005491,001044,002095,161725,001856,118001'
_CORE = (
    'institution_share_ratio',
    'manager_holding_range',
    'profitable_investor_ratio',
    'weighted_avg_nav_profit_rate',
)


def main() -> int:
    parser = argparse.ArgumentParser(description='证监会电子披露 PDF 不落盘回填（#4222）')
    parser.add_argument('--codes', default=DEFAULT_CODES, help='逗号分隔的 6 位基金代码')
    parser.add_argument('--db', default=None, help='SQLite 绝对路径；默认 <repo>/backend/invest.db')
    parser.add_argument('--max-reports', type=int, default=2, help='每只基金取最新 N 期报告（默认 2）')
    parser.add_argument('--pace', type=float, default=0.6, help='每次 PDF 请求之间的礼貌间隔（秒）')
    parser.add_argument('--apply', action='store_true', help='实际写库；默认只 dry-run')
    args = parser.parse_args()

    codes = [c.strip() for c in args.codes.split(',') if c.strip()]
    if not codes:
        print('目标池为空，退出')
        return 0
    if args.max_reports < 1:
        print('--max-reports 需 >= 1')
        return 2

    db_path = pathlib.Path(args.db).resolve() if args.db else (_BACKEND / 'invest.db').resolve()
    if not db_path.exists():
        print(f'目标数据库不存在，拒绝静默建空库: {db_path}')
        return 1
    for var in ('TURSO_DATABASE_URL', 'STAGING_DATABASE_URL', 'DATABASE_URL', 'DEV_DATABASE_URL'):
        os.environ.pop(var, None)
    env = os.getenv('APP_ENV', 'production')
    winner = (
        'DEV_DATABASE_URL'
        if env == 'development'
        else ('STAGING_DATABASE_URL' if env == 'staging' else 'DATABASE_URL')
    )
    os.environ[winner] = f'sqlite:///{db_path.as_posix()}'
    print(f'数据库: {db_path}（{winner} / APP_ENV={env}）  模式: {"apply" if args.apply else "dry-run"}')

    import requests  # noqa: PLC0415

    from app.core.database import check_database_target_ready, get_db  # noqa: PLC0415
    from app.services.adapters.csrc_eid_periodic_report import fetch_fund_reports  # noqa: PLC0415
    from app.services.fund.fund_periodic_report_store import save_csrc_periodic_report_metrics  # noqa: PLC0415

    blocker = check_database_target_ready()
    if blocker:
        print(f'数据库预检未通过: {blocker}')
        return 1

    total_inserted = total_updated = ok_codes = 0
    with requests.Session() as session:
        for code in codes:
            rows, errors = fetch_fund_reports(session, code, max_reports=args.max_reports)
            if rows:
                ok_codes += 1
            if args.apply and rows:
                with get_db() as db:
                    inserted, updated = save_csrc_periodic_report_metrics(db, code, rows, commit=True)
            else:
                inserted = updated = 0
            total_inserted += inserted
            total_updated += updated
            for row in rows:
                print(
                    f'  [{code}] {row["report_date"]} {row["art_code"]} '
                    + ' '.join(f'{k}={row.get(k)}' for k in _CORE)
                    + f' ins={inserted} fill={updated}'
                )
            if errors:
                print(f'  [{code}] 诊断: {", ".join(errors)}')
            if args.pace > 0:
                time.sleep(args.pace)
    print(f'统计: 取数成功 {ok_codes}/{len(codes)}，新增 {total_inserted} 行，补空 {total_updated} 行；PDF 零落盘')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
