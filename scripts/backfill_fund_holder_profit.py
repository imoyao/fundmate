#!/usr/bin/env python
"""回填 `fund_holder_structure` / `fund_profit_statement`（P5-2 #4181）。

## 目标池与限量

逐只抓天天基金 F10 `cyrjg`（1 次给全史）+ `lrfpb`（近 2 年），目标池默认
= 持仓 ∪ 自选（复用 `orchestrator.resolve_targets()`），`--limit 200` 硬上限；
也可以 `--codes` 显式指定。本脚本**没有 `--all`**，空目标池直接退出，不退化为全库。

## 为什么是脚本而不是每日调度

半年报 / 年报一年只变 2 次，日跑 99.9% 无变化；与 `backfill_fund_scale_history.py`
同一取舍：先进可审计、可重复跑的脚本，采集逻辑已封装为 `FundHolderProfitJob`，
待消费面变宽再挂季度调度。

## 用法

    python scripts/backfill_fund_holder_profit.py                       # dry-run
    python scripts/backfill_fund_holder_profit.py --apply
    python scripts/backfill_fund_holder_profit.py --codes 110011,005827 --apply
"""

import argparse
import pathlib
import sys

_BACKEND = pathlib.Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(_BACKEND))


def _load_env() -> None:
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    for candidate in (
        pathlib.Path.cwd() / ".env",
        pathlib.Path.cwd() / "backend" / ".env",
    ):
        if candidate.exists():
            load_dotenv(candidate)
            return


def main() -> int:
    parser = argparse.ArgumentParser(description="回填持有人结构与利润表（#4181）")
    parser.add_argument(
        "--codes", default="", help="逗号分隔的基金代码；留空则用持仓∪自选"
    )
    parser.add_argument("--apply", action="store_true", help="真正写库（默认 dry-run）")
    parser.add_argument(
        "--limit", type=int, default=200, help="单次最多处理多少只（默认 200）"
    )
    args = parser.parse_args()

    _load_env()
    from app.core.database import Base, get_db, get_engine
    from app.core.db_factory import DOMAIN_MARKET
    from app.domains.funds.models import FundHolderStructure, FundProfitStatement
    from app.services.adapters.em_f10_holder_profit import HolderProfitAdapter
    from app.services.sync.jobs.fund_holder_profit_job import FundHolderProfitJob

    with get_db() as db:
        if args.codes.strip():
            codes = [c.strip() for c in args.codes.split(",") if c.strip()]
        else:
            from app.services.sync.orchestrator import DataSyncOrchestrator

            codes = list(DataSyncOrchestrator(db).resolve_targets().get("fund") or [])
        codes = [c for c in codes if len(c) == 6 and c.isdigit()][: args.limit]
        if not codes:
            print("目标池为空 —— 无需处理（不退化全库）。用 --codes 显式指定。")
            return 0

        print(
            f"目标 {len(codes)} 只：{', '.join(codes[:10])}{'…' if len(codes) > 10 else ''}"
        )
        if not args.apply:
            print("[dry-run] 未写库。加 --apply 执行。")
            return 0

        # 独立脚本不经 create_app()，存量库可能还没有这两张新表；只补建缺失表，幂等。
        market_engine = get_engine(DOMAIN_MARKET)
        if market_engine is not None:
            Base.metadata.create_all(
                bind=market_engine,
                tables=[FundHolderStructure.__table__, FundProfitStatement.__table__],
            )

        job = FundHolderProfitJob(HolderProfitAdapter(), db)
        result = job.run(full_sync=False, targets=codes)
        print(f"状态: {result.get('status')}")
        print("统计:", job.stats.get("holder_profit"))
        if job.stats.get("errors"):
            print(f"失败 {len(job.stats['errors'])} 条，首条: {job.stats['errors'][0]}")
        return 0 if result.get("status") == "success" else 1


if __name__ == "__main__":
    sys.exit(main())
