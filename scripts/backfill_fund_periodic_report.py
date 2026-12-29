#!/usr/bin/env python
"""回填 `fund_periodic_report_metrics`（P6-1 #4194）。

## 目标池与限量

逐只抓东方财富公告定期报告（最近 2 份半年报/年报正文），目标池默认
= 持仓 ∪ 自选（复用 `orchestrator.resolve_targets()`），`--limit 200` 硬上限；
也可以 `--codes` 显式指定。本脚本**没有 `--all`**，空目标池直接退出，不退化为全库。

## 用法

    python scripts/backfill_fund_periodic_report.py                       # dry-run
    python scripts/backfill_fund_periodic_report.py --apply
    python scripts/backfill_fund_periodic_report.py --codes 001513,005827 --apply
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
    parser = argparse.ArgumentParser(description="回填定期报告正文扩展指标（#4194）")
    parser.add_argument(
        "--codes", default="", help="逗号分隔的基金代码；留空则用持仓∪自选"
    )
    parser.add_argument("--apply", action="store_true", help="真正写库（默认 dry-run）")
    parser.add_argument(
        "--limit", type=int, default=200, help="单次最多处理多少只（默认 200）"
    )
    parser.add_argument(
        "--pace", type=float, default=1.0, help="分页请求间隔秒数（默认 1.0；上游限流时调大）"
    )
    parser.add_argument(
        "--cooldown", type=float, default=0.0, help="相邻基金之间的冷却秒数（默认 0；分批回填防限流）"
    )
    args = parser.parse_args()

    _load_env()
    from app.core.database import Base, get_db, get_engine
    from app.core.db_factory import DOMAIN_MARKET
    from app.domains.funds.models import FundPeriodicReportMetrics
    from app.services.adapters import em_f10_periodic_report
    from app.services.adapters.em_f10_periodic_report import PeriodicReportAdapter
    from app.services.sync.jobs.fund_periodic_report_job import FundPeriodicReportJob

    em_f10_periodic_report.PAGE_INTERVAL = args.pace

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

        market_engine = get_engine(DOMAIN_MARKET)
        if market_engine is not None:
            Base.metadata.create_all(
                bind=market_engine,
                tables=[FundPeriodicReportMetrics.__table__],
            )

        job = FundPeriodicReportJob(PeriodicReportAdapter(), db)
        if args.cooldown > 0 and len(codes) > 1:
            # 东财公告接口按 IP 突发限流，分批回填时让上游冷却窗口过去
            import time  # noqa: PLC0415

            total_ins = total_upd = 0
            skipped: list[str] = []
            for idx, code in enumerate(codes):
                if idx:
                    time.sleep(args.cooldown)
                # SyncJob.stats 跨 run 不会清空 periodic_report / skipped_targets；
                # 逐只运行时清零本轮键，避免上一轮的写入统计被重复累计成假绿。
                job.stats.pop("periodic_report", None)
                job.stats.pop("skipped_targets", None)
                result = job.run(full_sync=False, targets=[code])
                stat = job.stats.get("periodic_report") or {}
                this_skipped = job.stats.get("skipped_targets") or []
                skipped.extend(this_skipped)
                total_ins += stat.get("inserted", 0)
                total_upd += stat.get("updated", 0)
                print(
                    f"[{idx + 1}/{len(codes)}] {code}: {stat}"
                    + (f" skipped={this_skipped}" if this_skipped else ""),
                    flush=True,
                )
            print(f"状态: {result.get('status')}")
            print(
                "统计:",
                {"inserted": total_ins, "updated": total_upd, "skipped": len(skipped)},
            )
            if skipped:
                print(
                    f"跳过 {len(skipped)} 只（正文分页/公告接口限流）: {', '.join(skipped)}"
                )
            if job.stats.get("errors"):
                print(
                    f"失败 {len(job.stats['errors'])} 条，首条: {job.stats['errors'][0]}"
                )
            return 0 if result.get("status") == "success" else 1

        result = job.run(full_sync=False, targets=codes)
        print(f"状态: {result.get('status')}")
        print("统计:", job.stats.get("periodic_report"))
        if job.stats.get("errors"):
            print(f"失败 {len(job.stats['errors'])} 条，首条: {job.stats['errors'][0]}")
        return 0 if result.get("status") == "success" else 1


if __name__ == "__main__":
    sys.exit(main())
