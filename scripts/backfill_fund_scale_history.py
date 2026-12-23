#!/usr/bin/env python
"""回填 `fund_scale_history`（季频规模与份额，P1 采集）。

## 目标池为什么必须显式

逐只抓取（每只 1 次 F10 请求）。`data-strategy.md` §4.3 第 3 条：逐只抓取类任务**一律
按目标池限量**，空 targets 的正确语义是「无需处理」而不是「处理所有基金」——
本脚本没有 `--all`，传空直接退出。

默认目标池 = 持仓 ∪ 自选（经 `orchestrator.resolve_targets()`），也可 `--codes` 显式指定。

## 为什么是脚本而不是 job

本功能当前只在**经理深度分析**里消费，使用频率低、且季频数据一年只变 4 次。
先进脚本（可审计、可重复跑、不占每日调度），等消费面变宽（自选页也要展示规模时序）
再升级成 job —— 提前进调度就是给一年四次的数据每天打一次上游。

## 用法

    python scripts/backfill_fund_scale_history.py                    # 只打印目标池（dry-run）
    python scripts/backfill_fund_scale_history.py --apply
    python scripts/backfill_fund_scale_history.py --codes 002863,001959 --apply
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
    parser = argparse.ArgumentParser(description="回填 fund_scale_history（P1）")
    parser.add_argument(
        "--codes", default="", help="逗号分隔的基金代码；留空则用持仓∪自选"
    )
    parser.add_argument("--apply", action="store_true", help="真正写库（默认 dry-run）")
    parser.add_argument(
        "--limit", type=int, default=200, help="单次最多处理多少只（默认 200）"
    )
    args = parser.parse_args()

    _load_env()
    from datetime import date

    from app.core.database import get_db
    from app.domains.funds.models import FundScaleHistory
    from app.services.adapters.em_f10_scale import fetch_scale_history

    ok = skipped = 0
    with get_db() as db:
        if args.codes.strip():
            codes = [c.strip() for c in args.codes.split(",") if c.strip()]
        else:
            # 目标池复用同步编排器的「持仓 ∪ 自选」解析（fund 池 = 裸 6 位场外码），
            # 不自己再写一份扫描——两份口径迟早分叉。
            from app.services.sync.orchestrator import (
                DataSyncOrchestrator,
            )

            codes = list(DataSyncOrchestrator(db).resolve_targets().get("fund") or [])
        codes = codes[: args.limit]

        if not codes:
            print("目标池为空 —— 无需处理（不退化全库）。用 --codes 显式指定。")
            return 0

        print(
            f"目标 {len(codes)} 只：{', '.join(codes[:10])}{'…' if len(codes) > 10 else ''}"
        )
        if not args.apply:
            print("[dry-run] 未写库。加 --apply 执行。")
            return 0

        for code in codes:
            rows = fetch_scale_history(code)
            if not rows:
                skipped += 1
                continue
            for row in rows:
                report_date = date.fromisoformat(row["report_date"])
                existing = (
                    db.query(FundScaleHistory)
                    .filter(
                        FundScaleHistory.fund_code == code,
                        FundScaleHistory.report_date == report_date,
                    )
                    .first()
                )
                if existing is None:
                    # 新建后**保留对象引用**，不要 add 完再查一遍：待 flush 的对象查不回来，
                    # 会拿到 None 并在下一行炸掉（本脚本初版就是这个错）
                    existing = FundScaleHistory(fund_code=code, report_date=report_date)
                    db.add(existing)
                existing.subscribe_shares = row.get("subscribe_shares")
                existing.redeem_shares = row.get("redeem_shares")
                existing.total_shares = row.get("total_shares")
                existing.net_assets = row.get("net_assets")
                existing.nav_change_rate = row.get("nav_change_rate")
            db.commit()
            ok += 1
            print(f"  ✓ {code} {len(rows)} 期")
    print(f"完成：成功 {ok} 只 / 跳过 {skipped} 只")
    return 0


if __name__ == "__main__":
    sys.exit(main())
