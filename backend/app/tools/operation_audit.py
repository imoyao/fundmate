# -*- coding: utf-8 -*-
"""排查工具：按 operation_* 标注筛选流水 / 解释一个操作声明（M29 / P1）。

只读，不写库。用法（backend 目录下）：

    python -m app.tools.operation_audit --ledger 12 --origin auto_detect --status auto_applied
    python -m app.tools.operation_audit --code bond_convert --json
    python -m app.tools.operation_audit --zero-qty --ledger 12      # 零张/可疑流水
    python -m app.tools.operation_audit --explain bond_convert
"""

from __future__ import annotations

import argparse
import json
import sys

from app.core.asset_operations import get_operation
from app.core.database import user_session
from app.services.operations.operation_audit import query_operation_rows


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description='按 operation_* 标注排查流水（只读）')
    parser.add_argument('--ledger', type=int, default=None, help='账本 id')
    parser.add_argument('--origin', choices=('manual', 'import', 'auto_detect'), help='操作来源')
    parser.add_argument('--status', help='操作状态（auto_applied/confirmed/pending_review/rejected/reversed）')
    parser.add_argument('--rule', help='识别判据 id')
    parser.add_argument('--code', help='canonical 操作码')
    parser.add_argument('--zero-qty', action='store_true', help='只看数量为 0 的买卖流水（零张/可疑遗留）')
    parser.add_argument('--limit', type=int, default=100)
    parser.add_argument('--json', action='store_true', help='输出 JSON（默认每行一条简表）')
    parser.add_argument('--explain', metavar='CODE', help='打印该操作的声明（注册表），不查库')
    return parser


def _print_rows(rows, as_json: bool) -> None:
    if as_json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return
    for row in rows:
        evidence = row.get('operation_evidence')
        ev_text = json.dumps(evidence, ensure_ascii=False) if evidence is not None else '-'
        print(
            f'#{row["id"]} ledger={row["ledger_id"]} {row["symbol"]} {row["txn_type"]} '
            f'code={row["operation_code"]} origin={row["operation_origin"]} '
            f'status={row["operation_status"]} rule={row["operation_rule"]} evidence={ev_text}'
        )


def main(argv=None) -> int:
    args = _build_parser().parse_args(argv)
    if args.explain:
        from dataclasses import asdict  # noqa: PLC0415

        spec = get_operation(args.explain)
        if spec is None:
            print(f'未知操作码：{args.explain}', file=sys.stderr)
            return 1
        print(json.dumps(asdict(spec), ensure_ascii=False, indent=2))
        return 0
    with user_session() as db:
        rows = query_operation_rows(
            db,
            ledger_id=args.ledger,
            origin=args.origin,
            status=args.status,
            rule=args.rule,
            code=args.code,
            zero_qty=args.zero_qty,
            limit=args.limit,
        )
    _print_rows(rows, args.json)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
