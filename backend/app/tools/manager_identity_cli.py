# -*- coding: utf-8 -*-
"""基金经理身份候选命令行（#4197）：同名候选的查看与人工裁决。

## 为什么需要人工 CLI

#4197 的硬口径是「**同名不自动合并**」：``managers`` 按姓名×公司分行，同名跨公司会裂成
多行，而算法无法可靠判断「张三(易方达) 与 张三(博时)」是不是同一个人。故身份层
（``manager_persons``）的绑定只能由人经本 CLI 确认 / 否决 / 记冲突，全部写审计留痕。

## 用法（``cd backend``）

```powershell
# 把天天基金官方经理 ID 回填到 managers.em_manager_id（默认 dry-run，需 --apply）
python -m app.tools.manager_identity_cli backfill-em-id --apply

# 按外部 ID 归并 + 唯一姓名自动确认 + 剩余同名组入 pending 候选（默认 dry-run，需 --apply）
python -m app.tools.manager_identity_cli bootstrap --apply

# 查看待裁决候选（按评分降序），可加 --name 过滤
python -m app.tools.manager_identity_cli list --status pending

# 确认某组同名候选是同一人（绑定 managers.person_id 并同步任职段）
python -m app.tools.manager_identity_cli confirm 3 --actor imoyao --note "同名同履历，2021 由易方达转博时" --apply

# 否决（不是同一人，若有绑定会解绑）
python -m app.tools.manager_identity_cli reject 4 --actor imoyao --note "两家同期在任，非同一人" --apply

# 仅记一条冲突/待复核审计（不改状态）
python -m app.tools.manager_identity_cli conflict 5 --actor imoyao --note "履历相左，待核实" --apply
```

候选的 ``evidence`` 已带 ``same_company`` / ``shared_funds`` / ``overlapping`` /
``conflict_signal`` 信号，``score`` 仅用于排序，**不得**作为自动合并依据。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

# 必须先导入全部域模型再 init_db()（同 entitlements_cli / scheduler / sync_cli 约定）
from loguru import logger  # noqa: E402

import app.domains.assets.models  # noqa: E402,F401
import app.domains.families.models  # noqa: E402,F401
import app.domains.funds.models  # noqa: E402,F401
import app.domains.indices.models  # noqa: E402,F401
import app.domains.ledgers.models  # noqa: E402,F401
import app.domains.market.models  # noqa: E402,F401
import app.domains.portfolios.models  # noqa: E402,F401
import app.domains.positions.models  # noqa: E402,F401
import app.domains.price_history.models  # noqa: E402,F401
import app.domains.securities.models  # noqa: E402,F401
import app.domains.strategy.models  # noqa: E402,F401
import app.domains.summary.models  # noqa: E402,F401
import app.domains.transactions.models  # noqa: E402,F401
import app.domains.users.models  # noqa: E402,F401
import app.domains.watchlist.models  # noqa: E402,F401
from app.core import database  # noqa: E402
from app.services.manager import manager_em_id as em_ids  # noqa: E402
from app.services.manager import manager_identity as identity  # noqa: E402


def _dump(payload: Any) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))


def _cmd_list(args: argparse.Namespace) -> int:
    database.init_db()
    with database.get_session() as db:
        status = None if args.status == 'all' else args.status
        rows = identity.list_candidates(db, status=status, name=args.name)
    _dump(rows)
    return 0


def _cmd_bootstrap(args: argparse.Namespace) -> int:
    database.init_db()
    with database.get_session() as db:
        stats = identity.bootstrap(db, actor=args.actor, dry_run=not args.apply)
        if args.apply:
            db.commit()
        else:
            db.rollback()
    stats['dry_run'] = not args.apply
    _dump(stats)
    if not args.apply:
        print('[dry-run] 未写入；确认无误后加 --apply', file=sys.stderr)
    return 0


def _cmd_backfill_em_id(args: argparse.Namespace) -> int:
    database.init_db()
    with database.get_session() as db:
        stats = em_ids.backfill_em_manager_ids(db, dry_run=not args.apply)
        if args.apply:
            db.commit()
        else:
            db.rollback()
    _dump(stats)
    if not args.apply:
        print('[dry-run] 未写入；确认无误后加 --apply', file=sys.stderr)
    return 0


def _decide(args: argparse.Namespace, action: str) -> int:
    database.init_db()
    with database.get_session() as db:
        try:
            if action == 'confirm':
                result = identity.confirm(db, candidate_id=args.candidate_id, actor=args.actor, note=args.note)
            elif action == 'reject':
                result = identity.reject(db, candidate_id=args.candidate_id, actor=args.actor, note=args.note)
            else:
                result = identity.record_conflict(db, candidate_id=args.candidate_id, actor=args.actor, note=args.note)
        except (LookupError, ValueError) as exc:
            print(f'错误：{exc}', file=sys.stderr)
            return 1
        if args.apply:
            db.commit()
        else:
            db.rollback()
    result['dry_run'] = not args.apply
    _dump(result)
    if args.apply:
        logger.info(f'manager_identity_cli {action} candidate={args.candidate_id} actor={args.actor}')
    else:
        print('[dry-run] 未写入；确认无误后加 --apply', file=sys.stderr)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog='manager_identity_cli',
        description='基金经理身份候选查看与人工裁决（写操作默认 dry-run，需 --apply）',
    )
    sub = parser.add_subparsers(dest='action', required=True)

    lst = sub.add_parser('list', help='列出同名候选组')
    lst.add_argument('--status', default='pending', choices=('pending', 'confirmed', 'rejected', 'all'))
    lst.add_argument('--name', default=None, help='按姓名过滤')

    boot = sub.add_parser('bootstrap', help='外部 ID 归并 + 唯一姓名自动确认 + 剩余同名组入候选')
    boot.add_argument('--actor', default='cli')
    boot.add_argument('--apply', action='store_true', help='真正写入（缺省 dry-run）')

    em_id = sub.add_parser('backfill-em-id', help='从天天基金全量经理名录回填 managers.em_manager_id')
    em_id.add_argument('--apply', action='store_true', help='真正写入（缺省 dry-run）')

    for action, help_text in (
        ('confirm', '确认该组同名候选为同一人'),
        ('reject', '否决该组（不是同一人）'),
        ('conflict', '记录一条冲突/待复核审计'),
    ):
        p = sub.add_parser(action, help=help_text)
        p.add_argument('candidate_id', type=int, help='候选组 id（list 输出）')
        p.add_argument('--actor', default='cli')
        p.add_argument('--note', default=None, help='裁决依据 / 说明')
        p.add_argument('--apply', action='store_true', help='真正写入（缺省 dry-run）')
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    if args.action == 'list':
        return _cmd_list(args)
    if args.action == 'bootstrap':
        return _cmd_bootstrap(args)
    if args.action == 'backfill-em-id':
        return _cmd_backfill_em_id(args)
    return _decide(args, args.action)


if __name__ == '__main__':
    raise SystemExit(main())
