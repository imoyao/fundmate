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
    python scripts/backfill_fund_periodic_report.py --resumable --codes 001513,001217 --apply

`--resumable` 为可断点续跑入口：原始页按 ``art_code:page_index`` 落盘缓存，
单批页数预算 + 连续 2 次断连熔断 + 跨窗口续抓，所选页齐才解析并幂等 upsert。

默认启用**正文锚点动态定向取页**（#4211）：不依赖固定页码，从末页向前回扫
§8 持有人/经理自持章节锚点，并取 §3.1 财务指标开头页与锚点前后兜底页；
若解析后四项核心字段仍缺（且非原文明确披露 `-`），自动回退补齐全部页重解析。
实测 5 份完整真实公告仅取 6–8 页，四项结果与全文解析完全一致。需要时可用
`--full-pages` 关闭定向。
"""

import argparse
import pathlib
import sys

_BACKEND = pathlib.Path(__file__).resolve().parents[1] / 'backend'
sys.path.insert(0, str(_BACKEND))


def _load_env() -> None:
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    for candidate in (
        pathlib.Path.cwd() / '.env',
        pathlib.Path.cwd() / 'backend' / '.env',
    ):
        if candidate.exists():
            load_dotenv(candidate)
            return


def _lite_fetch_json(url: str, params: dict, timeout: int = 15) -> dict:
    """回填专用单次取数：绕开全局 requests_patch 的伪造 nid cookie 与 urllib3 Retry。

    实测 `np-cnotice-fund.eastmoney.com/api/content/ann` 对 patch 注入的随机
    `Cookie: nid=...` 连续请求会主动断连；用 `Session.send(prepared)` 直发干净
    浏览器头 + 零重试 adapter，连续请求稳定 200，一次断连只发一次请求。
    连接类异常统一抛 `ConnectionError`，由 `ResumeRunner` 计为背压信号并触发熔断。
    """
    import requests  # noqa: PLC0415
    from requests.adapters import HTTPAdapter  # noqa: PLC0415

    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36',
        'Referer': 'https://fundf10.eastmoney.com/',
        'Accept': 'application/json, text/plain, */*',
        'Connection': 'close',
    }
    with requests.Session() as session:
        no_retry = HTTPAdapter(max_retries=0)
        session.mount('https://', no_retry)
        session.mount('http://', no_retry)
        prepared = requests.Request('GET', url, params=params, headers=headers).prepare()
        try:
            resp = session.send(prepared, timeout=timeout)
            resp.raise_for_status()
            return resp.json()
        except requests.RequestException as exc:
            raise ConnectionError(str(exc)) from exc


def main() -> int:
    parser = argparse.ArgumentParser(description='回填定期报告正文扩展指标（#4194）')
    parser.add_argument('--codes', default='', help='逗号分隔的基金代码；留空则用持仓∪自选')
    parser.add_argument('--apply', action='store_true', help='真正写库（默认 dry-run）')
    parser.add_argument('--limit', type=int, default=200, help='单次最多处理多少只（默认 200）')
    parser.add_argument('--pace', type=float, default=1.0, help='分页请求间隔秒数（默认 1.0；上游限流时调大）')
    parser.add_argument('--cooldown', type=float, default=0.0, help='相邻基金之间的冷却秒数（默认 0；分批回填防限流）')
    parser.add_argument('--resumable', action='store_true', help='启用可断点续跑入口（页级缓存 + 页数预算 + 熔断）')
    parser.add_argument('--pages-dir', default='', help='原始公告页缓存目录（默认 <repo>/data/periodic_report_pages）')
    parser.add_argument('--state-file', default='', help='断点状态文件（默认 <repo>/data/periodic_report_state.json）')
    parser.add_argument(
        '--page-budget', type=int, default=16, help='单批最多请求的公告正文页数（默认 16，低于上游单窗口上限）'
    )
    parser.add_argument('--backoff', type=float, default=12.0, help='断连后重试前的退避秒数（默认 12.0）')
    parser.add_argument('--force', action='store_true', help='忽略熔断后的冷却窗口，强制发起下一批')
    parser.add_argument(
        '--full-pages', action='store_true', help='抓整份公告所有页（默认按 §3.1/§8 正文锚点定向取页，缺项自动回退全量）'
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
            codes = [c.strip() for c in args.codes.split(',') if c.strip()]
        else:
            from app.services.sync.orchestrator import DataSyncOrchestrator

            codes = list(DataSyncOrchestrator(db).resolve_targets().get('fund') or [])
        codes = [c for c in codes if len(c) == 6 and c.isdigit()][: args.limit]
        if not codes:
            print('目标池为空 —— 无需处理（不退化全库）。用 --codes 显式指定。')
            return 0

        print(f'目标 {len(codes)} 只：{", ".join(codes[:10])}{"…" if len(codes) > 10 else ""}')
        if not args.apply:
            print('[dry-run] 未写库。加 --apply 执行。')
            return 0

        market_engine = get_engine(DOMAIN_MARKET)
        if market_engine is not None:
            Base.metadata.create_all(
                bind=market_engine,
                tables=[FundPeriodicReportMetrics.__table__],
            )

        if args.resumable:
            from datetime import date  # noqa: PLC0415

            from periodic_report_resume import PageStore, ResumeRunner, ResumeState  # noqa: PLC0415

            repo_root = pathlib.Path(__file__).resolve().parents[1]
            pages_dir = pathlib.Path(args.pages_dir) if args.pages_dir else repo_root / 'data' / 'periodic_report_pages'
            state_file = (
                pathlib.Path(args.state_file) if args.state_file else repo_root / 'data' / 'periodic_report_state.json'
            )
            core_fields = (
                'institution_share_ratio',
                'manager_holding_range',
                'profitable_investor_ratio',
                'weighted_avg_nav_profit_rate',
            )

            def _is_complete(code: str, report_date: str) -> bool:
                row = (
                    db.query(FundPeriodicReportMetrics)
                    .filter_by(fund_code=code, report_date=date.fromisoformat(report_date))
                    .first()
                )
                return bool(row and all(getattr(row, field) is not None for field in core_fields))

            def _save_rows(code: str, rows: list[dict]) -> tuple[int, int]:
                from app.services.fund.fund_periodic_report_store import save_periodic_report_metrics  # noqa: PLC0415

                return save_periodic_report_metrics(db, code, rows, commit=True)

            def _needs_full_fallback(row: dict | None) -> bool:
                if row is None:
                    return False
                missing = [field for field in core_fields if row.get(field) is None]
                # 2026-05-01 信披新规前年报本就不披露「盈利投资者数量占比」，不为此回退全量。
                if missing == ['profitable_investor_ratio'] and str(row.get('report_date') or '') < '2026-01-01':
                    return False
                return bool(missing)

            runner = ResumeRunner(
                store=PageStore(pages_dir),
                state=ResumeState(state_file),
                fetch_json=_lite_fetch_json,
                parse_list=em_f10_periodic_report.parse_report_list,
                parse_report=em_f10_periodic_report.parse_periodic_report,
                save_rows=_save_rows,
                is_complete=_is_complete,
                jjgg_url=em_f10_periodic_report._JJGG_URL,
                ann_url=em_f10_periodic_report._ANN_URL,
                page_budget=args.page_budget,
                targeted=not args.full_pages,
                needs_full_fallback=_needs_full_fallback,
                pace=args.pace,
                jitter=0.8,
                backoff_sec=args.backoff,
                cooldown=max(args.cooldown, 2.0),
                on_event=lambda event, detail: print(f'  [{event}] {detail}', flush=True),
            )
            outcome = runner.run(codes, force=args.force)
            print(f'状态: {outcome["status"]}')
            print('统计:', outcome['stats'])
            return 0

        if args.cooldown > 0 and len(codes) > 1:
            # 东财公告接口按 IP 突发限流，分批回填时让上游冷却窗口过去
            import time  # noqa: PLC0415

            total_ins = total_upd = 0
            skipped: list[str] = []
            errors: list[dict] = []
            for idx, code in enumerate(codes):
                if idx:
                    time.sleep(args.cooldown)
                # SyncJob 单次 run() 成功后 status=SUCCESS，复用实例会直接空转跳过抓取；
                # stats 亦跨 run 不清空。逐只新建实例，保证真抓取与本轮真实统计。
                job = FundPeriodicReportJob(PeriodicReportAdapter(), db)
                result = job.run(full_sync=False, targets=[code])
                stat = job.stats.get('periodic_report') or {}
                this_skipped = job.stats.get('skipped_targets') or []
                skipped.extend(this_skipped)
                errors.extend(job.stats.get('errors') or [])
                total_ins += stat.get('inserted', 0)
                total_upd += stat.get('updated', 0)
                print(
                    f'[{idx + 1}/{len(codes)}] {code}: {stat}' + (f' skipped={this_skipped}' if this_skipped else ''),
                    flush=True,
                )
            print(f'状态: {result.get("status")}')
            print(
                '统计:',
                {'inserted': total_ins, 'updated': total_upd, 'skipped': len(skipped)},
            )
            if skipped:
                print(f'跳过 {len(skipped)} 只（正文分页/公告接口限流）: {", ".join(skipped)}')
            if errors:
                print(f'失败 {len(errors)} 条，首条: {errors[0]}')
            return 0 if result.get('status') == 'success' else 1

        job = FundPeriodicReportJob(PeriodicReportAdapter(), db)
        result = job.run(full_sync=False, targets=codes)
        print(f'状态: {result.get("status")}')
        print('统计:', job.stats.get('periodic_report'))
        if job.stats.get('errors'):
            print(f'失败 {len(job.stats["errors"])} 条，首条: {job.stats["errors"][0]}')
        return 0 if result.get('status') == 'success' else 1


if __name__ == '__main__':
    sys.exit(main())
