#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""只读盘点：疑似「持仓自动入自选」留下的自选行（#3855）。

**本脚本永不删数据**：只打印候选与判据，清理范围由人决定（清理前自己导出备份）。
为什么需要它：`watchlist` 没有 `source` 字段，无法机械区分「自动建」与「手工加」，
任何自动清理都会误伤手工行——所以这里只列候选、并把判据一并打印出来。

用法（在 backend/ 下）：

    pdm run python scripts/audit_watchlist_autojoin.py --family 1
    pdm run python scripts/audit_watchlist_autojoin.py --family 1 --json
"""

from __future__ import annotations

import argparse
import json
import sys

from app.core.database import get_session
from app.services.watchlist.watchlist_audit import audit_auto_join_candidates


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='盘点疑似「持仓自动入自选」的自选行（只读）')
    parser.add_argument('--family', type=int, default=1, help='家庭 id（默认 1）')
    parser.add_argument('--limit', type=int, default=20, help='样本条数（默认 20）')
    parser.add_argument('--json', action='store_true', help='输出 JSON（便于人工核对与留痕）')
    args = parser.parse_args(argv)

    db = get_session()
    try:
        report = audit_auto_join_candidates(db, args.family, sample_limit=args.limit)
    finally:
        db.close()

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    print(
        f'家庭 {report["family_id"]}：HOLDING 自选行 {report["total_holdings_rows"]} 行，'
        f'疑似自动建 {report["candidate_count"]} 行'
    )
    print(f'判据：{report["criteria"]}')
    print('（**只读报告**：本脚本不删任何数据；清理范围请人工确认后再另行动手）')
    for row in report['candidates']:
        print(
            f'  - #{row["id"]} {row["symbol"]} {row["name"] or ""} ({row["market"]}/{row["venue"]}/{row["asset_type"]})'
        )
    return 0


if __name__ == '__main__':
    sys.exit(main())
