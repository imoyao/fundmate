#!/usr/bin/env python
"""回填 `fund_holdings` / `fund_industry_allocs` 的历史季报期次（#4066 后续）。

## 为什么是脚本而不是 job

历史补齐是一次性 / 季频运维动作：上游按**年份**返回多期（东财持仓 `date=YYYY` 返回该年各季度，
F10 `HYPZ?year=` 的 `QuarterInfos` 可含多期），只有新披露的最新一期才需要日常 job
（`fund_position`）。把它塞进调度等于每天对每个目标打「多年份 × 2 个端点」的外部请求。
故先脚本（可审计、可重复跑、默认 dry-run），等消费面确认后再评估是否并入调度。

## 为什么单独一个脚本、不改 `fund_position_job`

1. `fund_position_job.py` 在 `scripts/guard_service_size.py` 的 BASELINE 里（只减不增）；
2. 该 job 的 `_apply_equity_position` 会把派生标量 `funds.equity_position` 写成**最新一期**
   的行业合计。历史回填按期写旧期，**绝不能让旧期覆盖最新期标量**——故本脚本只写两张明细表，
   **不写 `funds.equity_position`**，也不调用 `_apply_*`。

## 目标池红线（`data-strategy.md` §4.3）

逐只抓取（每只每个年份 2 次 HTTP：持仓 1 次 + 行业 1 次）。目标池**必须显式**：
`--codes` 或默认 `DataSyncOrchestrator(db).resolve_targets().get('fund')`（持仓 ∪ 自选）。
空目标池直接退出（**不退化全库**）；`--limit` 默认 200；**不提供 `--all`**。
逐只串行、每次上游请求后间隔默认 1.2s（错峰，避免撞东财限流）。

## 幂等与覆盖

写库前按 `(fund_code, report_period)` 检查两张表是否已有行：**已有期次默认跳过**
（幂等、不重复、不残留）；需要重写该期时显式加 `--overwrite`（先删该期旧行再写新行）。

## 用法（必须用后端虚拟环境；系统 Python 没有 loguru/sqlalchemy 等依赖）

    cd backend
    pdm run python ../scripts/backfill_fund_history_holdings.py                # dry-run：只打印目标池与年份
    pdm run python ../scripts/backfill_fund_history_holdings.py --apply
    pdm run python ../scripts/backfill_fund_history_holdings.py --codes 008261 --from-year 2022 --to-year 2026 --apply

也可从仓库根用 venv 解释器 `backend\\.venv\\Scripts\\python.exe scripts\\backfill_fund_history_holdings.py`；
脚本会把相对 SQLite URL（`sqlite:///./invest.db`）锚定到 `backend/invest.db`，不会连到仓库根下遗留旧库。

退出码：0 = 完成（含无目标池 / 无新期次）；1 = 参数错误；2 = 缺少运行依赖（解释器不对）。
"""

import argparse
import os
import pathlib
import sys
import time
from datetime import date

_BACKEND = pathlib.Path(__file__).resolve().parents[1] / 'backend'
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

#: 每次上游请求后的间隔（秒）：逐只串行、错峰，避免撞东财限流
DEFAULT_SLEEP = 1.2
#: 单次最多处理多少只（与 backfill_fund_scale_history 同默认）
DEFAULT_LIMIT = 200
#: 默认回看年数：`[当前年 - 2, 当前年]`
DEFAULT_YEAR_SPAN = 2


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


def _anchor_sqlite_urls() -> None:
    """把相对 SQLite URL 锚定到 ``backend/`` 目录。

    为什么：仓库根下还躺着一个旧 ``invest.db``（1.5MB，非业务库），而 ``backend/.env``
    写的是 ``sqlite:///./invest.db``（相对 cwd）。直接从仓库根跑脚本会连到这个空壳库，
    表现为「目标池为空 / 表不存在」，很难看出是 cwd 问题。把相对值改成指向
    ``backend/invest.db`` 的**绝对 URL**，则从根或从 backend 运行都命中同一个库。
    绝对 URL / Turso 连接串原样不动。
    """
    for key in ('DEV_DATABASE_URL', 'DATABASE_URL', 'STAGING_DATABASE_URL'):
        url = os.getenv(key, '').strip()
        if url.startswith('sqlite:///./'):
            rel = url[len('sqlite:///./') :]
            os.environ[key] = f'sqlite:///{(_BACKEND / rel).as_posix()}'


def parse_year_range(from_year, to_year, current_year=None) -> tuple[int, int]:
    """解析 `--from-year` / `--to-year`：缺省 = `[当前年 - 2, 当前年]`。

    `current_year` 可注入（单测钉住「当前年」而不依赖系统时钟）。
    `from_year > to_year` 抛 `ValueError`（由 CLI 转成非零退出）。
    """
    this_year = date.today().year if current_year is None else int(current_year)
    start = this_year - DEFAULT_YEAR_SPAN if from_year is None else int(from_year)
    end = this_year if to_year is None else int(to_year)
    if start > end:
        raise ValueError(f'起始年份 {start} 晚于结束年份 {end}')
    return start, end


def resolve_target_codes(db, codes_arg: str, limit: int = DEFAULT_LIMIT) -> list[str]:
    """目标池：`--codes` 显式指定，否则持仓 ∪ 自选（`resolve_targets()['fund']`）。

    空池返回 `[]`（调用方据此直接退出）——**绝不**退化为 `funds` 全表。
    去重保序后按 `limit` 截断。
    """
    if codes_arg and codes_arg.strip():
        raw = [c.strip() for c in codes_arg.split(',') if c.strip()]
    else:
        # 目标池复用同步编排器的「持仓 ∪ 自选」解析（不自己再写一份扫描——两份口径迟早分叉）
        from app.services.sync.orchestrator import DataSyncOrchestrator

        raw = list(DataSyncOrchestrator(db).resolve_targets().get('fund') or [])

    seen = set()
    codes = []
    for code in raw:
        if code and code not in seen:
            seen.add(code)
            codes.append(code)
    return codes[:limit]


def existing_periods(db, model, fund_code: str) -> set[str]:
    """该基金在 `model` 表里**已有行**的报告期集合（按 `(fund_code, report_period)` 判）。"""
    rows = db.query(model.report_period).filter(model.fund_code == fund_code).distinct().all()
    return {p for (p,) in rows if p}


def select_missing_periods(periods, existing, overwrite: bool = False) -> list[str]:
    """待写报告期：默认只留 `existing` 之外的期次；`overwrite=True` 时全部返回（保序去重）。"""
    ordered = list(dict.fromkeys(periods))
    if overwrite:
        return ordered
    return [p for p in ordered if p not in existing]


def _delete_period_rows(db, model, fund_code: str, period: str) -> None:
    """删掉该基金该报告期在该明细表里的旧行（仅 `--overwrite` 路径调用）。"""
    db.query(model).filter(model.fund_code == fund_code, model.report_period == period).delete(
        synchronize_session=False
    )


def _write_holdings(db, fund_code, records, periods, overwrite: bool, source: str) -> int:
    """把 `periods` 内的持仓期次写入 `fund_holdings`（不 commit），返回写入行数。"""
    from app.domains.funds.models import FundHolding
    from app.services.adapters.akshare_adapter.core import holding_basis_of

    rows = 0
    cleared: set[str] = set()
    seen_keys: set[tuple] = set()
    for rec in records:
        period = rec['report_period']
        if period not in periods:
            continue
        holdings = rec.get('holdings') or []
        if not holdings:
            continue
        if overwrite and period not in cleared:
            _delete_period_rows(db, FundHolding, fund_code, period)
            cleared.add(period)
        # 兜底：`holding_basis` 缺省由季度决定（Q2/Q4 full，Q1/Q3 top10）
        basis = rec.get('holding_basis') or holding_basis_of(int(period[-1]))
        report_date = rec.get('report_date')
        for item in holdings:
            key = (period, basis, item['stock_code'])
            if key in seen_keys:
                # 同键重复行（上游脏数据）只留首条，避免撞唯一约束
                continue
            seen_keys.add(key)
            db.add(
                FundHolding(
                    fund_code=fund_code,
                    report_period=period,
                    report_date=report_date,
                    holding_basis=basis,
                    stock_code=item['stock_code'],
                    stock_name=item.get('stock_name'),
                    ratio=item.get('ratio'),
                    shares=item.get('shares'),
                    market_value=item.get('market_value'),
                    rank=item.get('rank'),
                    source=source,
                )
            )
            rows += 1
    return rows


def _write_industry(db, fund_code, records, periods, overwrite: bool, source: str) -> int:
    """把 `periods` 内的行业期次写入 `fund_industry_allocs`（不 commit），返回写入行数。"""
    from app.domains.funds.models import FundIndustryAlloc

    rows = 0
    cleared: set[str] = set()
    seen_keys: set[tuple] = set()
    for rec in records:
        period = rec['report_period']
        if period not in periods:
            continue
        items = rec.get('items') or []
        if not items:
            continue
        if overwrite and period not in cleared:
            _delete_period_rows(db, FundIndustryAlloc, fund_code, period)
            cleared.add(period)
        report_date = rec.get('report_date')
        for item in items:
            key = (period, item['industry_code'])
            if key in seen_keys:
                continue
            seen_keys.add(key)
            db.add(
                FundIndustryAlloc(
                    fund_code=fund_code,
                    report_period=period,
                    report_date=report_date,
                    industry_code=item['industry_code'],
                    industry_name=item.get('industry_name'),
                    scheme=item.get('scheme'),
                    ratio=item.get('ratio'),
                    source=source,
                )
            )
            rows += 1
    return rows


def persist_history(db, fund_code, holdings_records, industry_records, overwrite: bool = False) -> dict:
    """把一只基金的多期持仓 / 行业配置写入两张明细表（不 commit、**不碰 `funds` 标量**）。

    返回本次**真正写入**的期次与行数::

        {'holdings_periods': [...], 'holdings_rows': n,
         'industry_periods': [...], 'industry_rows': n}

    已存在且未 `overwrite` 的期次不进统计（跳过、不写）。
    """
    from app.domains.funds.models import FundHolding, FundIndustryAlloc
    from app.services.sync.jobs.fund_position_job import HOLDING_SOURCE, INDUSTRY_SOURCE

    holding_periods = select_missing_periods(
        [r['report_period'] for r in holdings_records],
        existing_periods(db, FundHolding, fund_code),
        overwrite,
    )
    industry_periods = select_missing_periods(
        [r['report_period'] for r in industry_records],
        existing_periods(db, FundIndustryAlloc, fund_code),
        overwrite,
    )

    holding_rows = _write_holdings(db, fund_code, holdings_records, set(holding_periods), overwrite, HOLDING_SOURCE)
    industry_rows = _write_industry(db, fund_code, industry_records, set(industry_periods), overwrite, INDUSTRY_SOURCE)
    return {
        'holdings_periods': holding_periods,
        'holdings_rows': holding_rows,
        'industry_periods': industry_periods,
        'industry_rows': industry_rows,
    }


def _fetch_holdings_history(fund_code: str, year: int):
    """真实取数入口（延迟导入，单测可注入 stub 绕开）。"""
    from app.services.adapters.akshare_adapter.fund_history import fetch_fund_top_holdings_history

    return fetch_fund_top_holdings_history(fund_code, year)


def _fetch_industry_history(fund_code: str, year: int):
    """真实取数入口（延迟导入，单测可注入 stub 绕开）。"""
    from app.services.adapters.akshare_adapter.fund_history import fetch_fund_industry_allocation_history

    return fetch_fund_industry_allocation_history(fund_code, year)


def backfill_codes(
    db,
    codes,
    years,
    *,
    overwrite: bool = False,
    sleep: float = DEFAULT_SLEEP,
    fetch_holdings=None,
    fetch_industry=None,
    sleep_fn=None,
) -> dict:
    """对给定基金逐只回填 `years` 内全部历史期次（写库 + 逐只 commit）。

    `fetch_holdings` / `fetch_industry` 可注入（测试传 stub 避免联网）；缺省走真实适配器。
    单只写库失败只记入 `failed` 并回滚该只，不中断整批。
    """
    load_holdings = fetch_holdings or _fetch_holdings_history
    load_industry = fetch_industry or _fetch_industry_history
    # 缺省在调用期取 `time.sleep`（不在函数定义期绑成默认参数），单测 patch `m.time.sleep` 才生效
    sleep_fn = sleep_fn or time.sleep

    from_year, to_year = years
    year_list = list(range(from_year, to_year + 1))
    total_steps = len(codes) * len(year_list) * 2
    step = 0
    summary = {
        'codes': len(codes),
        'hit_codes': 0,
        'holdings_rows': 0,
        'industry_rows': 0,
        'failed': [],
        'details': {},
    }

    for code in codes:
        holding_records = []
        industry_records = []
        for year in year_list:
            holding_records.extend(load_holdings(code, year) or [])
            step += 1
            if sleep > 0 and step < total_steps:
                sleep_fn(sleep)
            industry_records.extend(load_industry(code, year) or [])
            step += 1
            if sleep > 0 and step < total_steps:
                sleep_fn(sleep)

        if not holding_records and not industry_records:
            print(f'  - {code}: {from_year}~{to_year} 无上游数据')
            continue

        try:
            stats = persist_history(db, code, holding_records, industry_records, overwrite=overwrite)
            db.commit()
        except Exception as e:  # noqa: BLE001 - 单只写库失败不拖垮整批
            db.rollback()
            summary['failed'].append(code)
            print(f'  ✗ {code}: 写库失败 {e}')
            continue

        summary['hit_codes'] += 1
        summary['holdings_rows'] += stats['holdings_rows']
        summary['industry_rows'] += stats['industry_rows']
        summary['details'][code] = stats
        print(
            f'  ✓ {code}: 持仓 {len(holding_records)} 期 / 写 {stats["holdings_rows"]} 行；'
            f'行业 {len(industry_records)} 期 / 写 {stats["industry_rows"]} 行'
        )
    return summary


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description='回填基金历史季报持仓明细与行业配置')
    parser.add_argument('--codes', default='', help='逗号分隔的基金代码；留空则用持仓∪自选')
    parser.add_argument('--apply', action='store_true', help='真正写库（默认 dry-run）')
    parser.add_argument('--overwrite', action='store_true', help='已有报告期也覆盖重写（默认跳过）')
    parser.add_argument('--limit', type=int, default=DEFAULT_LIMIT, help='单次最多处理多少只（默认 200）')
    parser.add_argument('--from-year', type=int, default=None, help='起始报告年份（默认当前年-2）')
    parser.add_argument('--to-year', type=int, default=None, help='结束报告年份（默认当前年）')
    parser.add_argument('--sleep', type=float, default=DEFAULT_SLEEP, help='每次上游请求后的间隔秒数（默认 1.2）')
    return parser


def main(argv=None) -> int:
    args = _parser().parse_args(argv)

    try:
        years = parse_year_range(args.from_year, args.to_year)
    except ValueError as e:
        print(f'参数错误：{e}')
        return 1

    _load_env()
    _anchor_sqlite_urls()
    try:
        from app.core.database import get_db
    except ModuleNotFoundError as e:
        print(
            f'缺少依赖 {e.name}：请用后端虚拟环境运行——'
            'cd backend && pdm run python ../scripts/backfill_fund_history_holdings.py'
        )
        return 2

    with get_db() as db:
        codes = resolve_target_codes(db, args.codes, args.limit)
        if not codes:
            print('目标池为空 —— 无需处理（不退化全库）。用 --codes 显式指定。')
            return 0

        shown = ', '.join(codes[:10]) + ('…' if len(codes) > 10 else '')
        print(f'目标 {len(codes)} 只（{years[0]}~{years[1]}）：{shown}')
        if not args.apply:
            print('[dry-run] 未写库。加 --apply 执行。')
            return 0

        summary = backfill_codes(db, codes, years, overwrite=args.overwrite, sleep=args.sleep)

    print(
        f'完成：{summary["hit_codes"]}/{summary["codes"]} 只命中，'
        f'写入持仓 {summary["holdings_rows"]} 行 / 行业 {summary["industry_rows"]} 行'
    )
    if summary['failed']:
        print(f'失败 {len(summary["failed"])} 只：{", ".join(summary["failed"][:10])}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
