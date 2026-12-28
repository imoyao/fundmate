#!/usr/bin/env python3
"""经理深度分析事实缓存的**旧行刷新**入口（P5-1 #4180）。

默认**只读**（`--report`），`--apply` 才重算并删旧行。旧行判据不是「时间过期」，
而是 `algo_version` 落后或 P0 #4165 六维度缺 `coverage`——这类行在证据页会全显「无数据」。

口径与实现见 `app.services.manager.manager_cache_refresh`：只认 `build_manager_deep_analysis`
真实重算出的当前版本行，绝不伪造 payload；单经理失败只记录原因并继续，且不删该经理旧行。

用法
----
    python scripts/refresh_manager_analysis_cache.py                 # 只读体检（默认）
    python scripts/refresh_manager_analysis_cache.py --apply         # 批量重算 + 清旧行
    python scripts/refresh_manager_analysis_cache.py --apply --mgr-code 008dc4430004
    python scripts/refresh_manager_analysis_cache.py --json          # 机器可读

退出码：0 = 正常；1 = 执行失败（存在失败经理）；2 = 参数错误。
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "backend"))


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="经理深度分析缓存：旧行刷新（#4180）")
    parser.add_argument(
        "--apply", action="store_true", help="重算并清理旧行（默认只读体检）"
    )
    parser.add_argument(
        "--report", action="store_true", help="只读体检（默认行为，可显式指定）"
    )
    parser.add_argument("--mgr-code", action="append", help="限定经理代码，可重复")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    return parser


def format_text(result: dict[str, Any], *, applied: bool) -> str:
    """人读摘要。"""
    mode = "刷新" if applied else "体检"
    before = result["before"]
    lines = [
        f"== 经理深度分析缓存{mode} ==",
        f"  目标算法版本    : {result['algo_version']}",
        f"  总行数          : {before['total_rows']}",
        f"  旧行数          : {before['stale_rows']}（涉及 {len(before['stale_managers'])} 位经理）",
        f"  旧行版本分布    : {before['stale_by_algo']}",
    ]
    if applied:
        after = result["after"]
        lines += [
            f"  本次重算        : {result['refreshed']} / {result['attempted']}",
            f"  已删旧行        : {result['deleted']}",
            f"  剩余旧行        : {after['stale_rows']}",
        ]
        if result["failed"]:
            lines.append("  失败经理        :")
            for item in result["failed"]:
                lines.append(f"    - {item['mgr_code']}: {item['error']}")
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)

    from app.core.database import get_session
    from app.services.manager import manager_cache_refresh as refresh_svc

    db = get_session()
    try:
        if args.apply:
            result = refresh_svc.refresh_all(db, args.mgr_code)
        else:
            result = {
                "algo_version": refresh_svc.ALGO_VERSION,
                "before": refresh_svc.stale_summary(db),
                "after": None,
                "attempted": 0,
                "refreshed": 0,
                "failed": [],
                "deleted": 0,
                "results": [],
            }
    finally:
        db.close()

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    else:
        print(format_text(result, applied=args.apply))
    return 1 if result["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
