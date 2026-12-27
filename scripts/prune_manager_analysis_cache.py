#!/usr/bin/env python3
"""经理深度分析派生缓存的**人工清理 / 体检**入口（#4039）。

默认**只读**（`--report`），`--apply` 才按口径删除。为什么默认不动手：这条命令的核心
风险是「保留集取不到时按空热集删」——那会把用户持仓/自选对应的缓存全部清掉（重算一次
最贵实测 22.9s）。故默认先让人看数，再决定动不动。

口径与写入路径 / 周频巡检**同一份**（`services/manager/manager_cache_prune`）：

    保留 = 自选经理 ∪ 持仓/自选基金的在任经理（永不淘汰，每人最多 3 份指纹）
           ∪ 其余按最近计算时间 LRU(200 位，每人 1 份)

用法
----
    python scripts/prune_manager_analysis_cache.py            # 只读体检（默认）
    python scripts/prune_manager_analysis_cache.py --apply    # 按口径删除
    python scripts/prune_manager_analysis_cache.py --json     # 机器可读

退出码：0 = 正常（只读模式即使超线也返回 0，它只是体检）；1 = 保留集不可用 / 执行失败；
2 = 参数错误。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "backend"))


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="经理深度分析缓存：体检 / 清理（#4039）"
    )
    parser.add_argument(
        "--apply", action="store_true", help="按口径删除（默认只读体检）"
    )
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    return parser


def main(argv=None) -> int:
    args = _parser().parse_args(argv)

    from app.core.database import get_session
    from app.services.manager import manager_cache_prune as prune_svc

    db = get_session()
    try:
        if not args.apply:
            stats = prune_svc.measure(db)
        else:
            hot = prune_svc.hot_manager_codes(db)
            stats = prune_svc.prune(db, hot)
    except prune_svc.HotSetUnavailable as e:
        # 保留集不可用 → 一行都不删。这不是「可以忽略的告警」，是这个命令最该停下来的情形。
        print(f"ERROR: 保留集不可用，未做任何删除：{e}", file=sys.stderr)
        return 1
    finally:
        db.close()

    if args.json:
        print(json.dumps(stats, ensure_ascii=False, indent=2, default=str))
        return 0

    mode = "清理" if args.apply else "体检"
    print(f"== 经理深度分析缓存{mode} ==")
    print(f"  行数            : {stats['rows']}")
    print(f"  经理数          : {stats['managers']}")
    hot_size = stats.get("hot_set_size", stats.get("hot_managers"))
    print(f"  保留集经理      : {hot_size}（自选 ∪ 持仓/自选基金在任经理）")
    if "cached_hot_managers" in stats:
        print(
            f"  其中已有缓存    : {stats['cached_hot_managers']} 位（其余首次打开时现算）"
        )
    if args.apply:
        print(
            f"  已删除          : {stats['deleted']}（按经理上限 {stats['dropped_by_manager_cap']} / LRU {stats['dropped_by_lru']}）"
        )
        print(f"  清理后行数      : {stats['rows'] - stats['deleted']}")
    else:
        print(
            f"  单经理最多行数  : {stats['rows_per_manager_max']}（上限 {prune_svc.HOT_ROWS_PER_MANAGER}）"
        )
        print(
            f"  稳态估算        : {stats['estimated_steady_rows']} 行（保留集 × 3 + LRU {stats['lru_cap']}）"
        )
        print(f"  触发线 / 告警线 : {stats['trigger_rows']} / {stats['flag_rows']}")
        if stats["flagged"]:
            print(
                "  ⚠ 超告警线或保留集不可用 —— 建议先看 `--json`，再决定是否 `--apply`"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
