# -*- coding: utf-8 -*-
"""演示账户 CLI：`seed` / `reset` / `verify`。

用法（在 backend/ 下）：
    pdm run python scripts/demo_account.py seed                # 首次生成 / 重建（等价于重建到初始状态）
    pdm run python scripts/demo_account.py reset --yes         # 重置到初始状态（清账目 + 重播）
    pdm run python scripts/demo_account.py reset --yes --purge # 整户删除（连身份与留痕）
    pdm run python scripts/demo_account.py verify              # 跑全部判据

环境：必须 `APP_ENV=development`（`.env` 已如此）。演示登录靠 `X-User-Id` 旁路，
后端只在 development 认这个头（`core/auth.py` 的 `_resolve_user`），其他环境不会生效。
"""

import argparse
import json
import os
import sys
from typing import List, Optional

from scripts.demo import reset as reset_mod
from scripts.demo import seed as seed_mod
from scripts.demo import spec
from scripts.demo import verify as verify_mod


def _open_db():
    """脚本不在请求上下文里，`get_db()` 每次给独立会话，提交由本脚本决定。"""
    from app.core.database import get_db  # noqa: PLC0415

    return get_db()


def _print_seed_summary(summary: dict) -> None:
    print('\n演示账户已生成：')
    print(f'  家庭      id={summary["family_id"]}  {spec.DEMO_FAMILY_NAME}')
    print(f'  用户      id={summary["user_id"]}  username={summary["username"]}')
    print(f'  持仓      {summary["positions"]} 笔（{len(summary["rows"])} 只标的）')
    print(f'  流水      {summary["transactions"]} 笔')
    print(f'  账户      {summary["ledgers"]} 个 / 组合 {summary["portfolios"]} 个')
    print(f'  定投 {summary["recurring_plans"]} 条 / 目标配比 {summary["targets"]} 条 / 自选 {summary["watchlist"]} 条')
    print('\n前端启动（另一个终端）：')
    print(f'  cd frontend && VITE_DEMO_MODE=1 VITE_DEMO_USER_ID={summary["user_id"]} pnpm dev')
    print('  然后直接打开页面即可，无需登录。')


def _run_seed(*, dry_run: bool = False, keep_existing: bool = False, no_http: bool = False) -> int:
    """清账目 → 重播剧本 → 跑判据。`seed` 与 `reset` 共用这一条编排。

    `reset` 直接复用它，是为了让「重置」只有一个含义：**回到可演示的初始状态**。
    只清不播会留下一个空账户，谁也不知道下一步该干什么（旧 `reset` 就是这个坑）。
    """
    os.environ.setdefault('APP_ENV', 'development')
    with _open_db() as db:
        problems = seed_mod.preflight(db)
        if problems:
            print('[demo] 预检未通过，未写入任何数据：')
            for problem in problems:
                print(f'  - {problem}')
            return 2

        # 基线必须先于任何写入：它要证明「家庭 1 在演示数据落库前后一模一样」
        baseline = verify_mod.save_baseline(1)
        print(f'[demo] 已记录家庭 1 基线：{len(baseline)} 项指纹')

        if dry_run:
            print(
                f'[demo] dry-run：将写入 {len(spec.INSTRUMENTS)} 只标的，合计目标市值 '
                f'{spec.TOTAL_TARGET_YUAN:,} 元；未改动数据库。'
            )
            return 0

        summary = seed_mod.seed(db, keep_existing=keep_existing)

        # 现价回写（#1104 的同一 job）：让 current_price 与最新净值/收盘价对齐，
        # 否则首页市值会停在建仓成本价上，演示看起来「一年没涨过」。
        from app.services.sync.jobs.position_price_job import (  # noqa: PLC0415
            refresh_position_prices_after_import,
        )

        stats = refresh_position_prices_after_import(db)
        db.commit()
        print(f'[demo] 现价回写：更新 {stats.get("updated", stats.get("written", 0))} 笔')

    _print_seed_summary(summary)

    with _open_db() as db:
        checks, meta = verify_mod.verify(db, with_http=not no_http)
    print()
    for check in checks:
        print('  ' + str(check))
    print(f'\n合计：{len(checks) - meta.get("failed", 0)}/{len(checks)} 条判据通过')
    return 0 if meta.get('failed', 0) == 0 else 1


def _cmd_seed(args) -> int:
    return _run_seed(dry_run=args.dry_run, keep_existing=args.keep_existing, no_http=args.no_http)


def _cmd_reset(args) -> int:
    os.environ.setdefault('APP_ENV', 'development')
    if args.purge:
        if not args.yes:
            print('[demo] 这会删除演示家庭的**整户**（身份 + 账目 + 用户留痕），家庭 1 不受影响。')
            print('  将被清理的表：')
            for table in reset_mod.describe_tables(purge=True):
                print(f'    - {table}')
            print('  下次 seed 会重建身份，users.id 可能变化，前端 VITE_DEMO_USER_ID 要同步改。确认后加 --yes 重跑。')
            return 1
        with _open_db() as db:
            deleted = reset_mod.reset(db, purge=True)
        if not deleted:
            print('[demo] 没有找到演示家庭，无需清理')
            return 0
        total = sum(deleted.values())
        print(f'[demo] 已清除整户 {sum(1 for v in deleted.values() if v)} 张表，共 {total} 行；下次 seed 会重建')
        return 0

    # 默认路径：**重置 = 回到初始状态**。清账目只是第一步，重播才是交付物。
    if not args.yes:
        print('[demo] 重置会把演示账户的**账目**清空并重播到初始状态，家庭 1 不受影响。')
        print('  保留：身份（users.id）/ 昵称 / Pro 权益 / 家庭成员 / 对话记录与长期记忆。')
        print('  先清空、随后重播的表：')
        for table in reset_mod.describe_tables(purge=False):
            print(f'    - {table}')
        print('  确认后加 --yes 重跑。要连身份一起删，用 --purge。')
        return 1
    print('[demo] 重置：清空账目 → 重播初始剧本 → 校验（身份与对话记录保留）')
    return _run_seed(no_http=args.no_http)


def _cmd_verify(args) -> int:
    os.environ.setdefault('APP_ENV', 'development')
    with _open_db() as db:
        checks, meta = verify_mod.verify(db, with_http=not args.no_http)
    for check in checks:
        print('  ' + str(check))
    failed = sum(1 for item in checks if not item.ok)
    print(f'\n合计：{len(checks) - failed}/{len(checks)} 条判据通过')
    if args.json:
        print(json.dumps(meta, ensure_ascii=False, indent=2))
    return 0 if failed == 0 else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description='演示账户：生成 / 重置 / 验证')
    sub = parser.add_subparsers(dest='command', required=True)

    seed = sub.add_parser('seed', help='生成 / 重建演示账户到初始状态')
    seed.add_argument('--dry-run', action='store_true', help='只做预检与基线，不写库')
    seed.add_argument('--keep-existing', action='store_true', help='不清空，直接追加（调试用）')
    seed.add_argument('--no-http', action='store_true', help='跳过 HTTP 判据（不起应用）')
    seed.set_defaults(func=_cmd_seed)

    reset = sub.add_parser('reset', help='重置到初始状态（清账目 + 重播；身份与对话记录保留）')
    reset.add_argument('--yes', action='store_true', help='确认执行')
    reset.add_argument('--no-http', action='store_true', help='跳过重播后的 HTTP 判据（不起应用）')
    reset.add_argument(
        '--purge',
        action='store_true',
        help='不重播，连身份与用户留痕一起删（会话 / 偏好 / 记忆 / 凭证），下次 seed 会重建新 id',
    )
    reset.set_defaults(func=_cmd_reset)

    verify = sub.add_parser('verify', help='跑验证判据')
    verify.add_argument('--no-http', action='store_true', help='跳过 HTTP 判据')
    verify.add_argument('--json', action='store_true', help='附加机器可读摘要')
    verify.set_defaults(func=_cmd_verify)
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding='utf-8')  # Windows 控制台默认 GBK，中文会炸
        except AttributeError:  # pragma: no cover - 非 Windows 或已被重定向
            pass
    return args.func(args)


if __name__ == '__main__':
    raise SystemExit(main())
