#!/usr/bin/env python
"""手工回填 `fund_holdings` / `fund_industry_allocs` 的历史季报期次（#4066 后续）。

## 与月度调度 job 的分工（#4066）

- **日常补缺**：每月 1 日 03:00 的低频 job `fund_history_holdings` 会自动找出目标池里
  缺历史期次的基金、只补缺失年份（补齐后常态零外部请求）；
- **本脚本**：手工一次性 / 按需回填——显式指定 `--codes` 或年份范围（`--from-year` /
  `--to-year`），适合首次批量补齐、或补池外基金。两者共用
  `app.services.sync.fund_holdings_history` 的补缺规划与明细写入逻辑（单一口径）。

## 为什么不改 `fund_position_job`

1. `fund_position_job.py` 在 `scripts/guard_service_size.py` 的 BASELINE 里（只减不增）；
2. 该 job 的 `_apply_equity_position` 会把派生标量 `funds.equity_position` 写成**最新一期**
   的行业合计。历史回填按期写旧期，**绝不能让旧期覆盖最新期标量**——故本脚本（以及月度
   补缺 job）只写两张明细表，**不写 `funds.equity_position`**。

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
    """解析 `--from-year` / `--to-year`：缺省 = `[当前年 - 2, 当前年]`。"""
    this_year = date.today().year if current_year is None else int(current_year)
    start = this_year - DEFAULT_YEAR_SPAN if from_year is None else int(from_year)
    end = this_year if to_year is None else int(to_year)
    if start > end:
        raise ValueError(f'起始年份 {start} 晚于结束年份 {end}')
    return start, end


def resolve_target_codes(db, codes_arg: str, limit: int = DEFAULT_LIMIT) -> list[str]:
    """目标池：`--codes` 显式指定，否则持仓 ∪ 自选（`resolve_targets()['fund']`）。

    空池返回 `[]`（调用方据此直接退出）——**绝不**退化为 `funds` 全表。
    """
    if codes_arg and codes_arg.strip():
        raw = [c.strip() for c in codes_arg.split(',') if c.strip()]
    else:
        from app.services.sync.orchestrator import DataSyncOrchestrator

        raw = list(DataSyncOrchestrator(db).resolve_targets().get('fund') or [])
    seen = set()
    codes = []
    for code in raw:
        if code and code not in seen:
            seen.add(code)
            codes.append(code)
    return codes[:limit]


def _fetch_holdings_history(fund_code: str, year: int):
    from app.services.adapters.akshare_adapter.fund_history import fetch_fund_top_holdings_history

    return fetch_fund_top_holdings_history(fund_code, year)


def _fetch_industry_history(fund_code: str, year: int):
    from app.services.adapters.akshare_adapter.fund_history import fetch_fund_industry_allocation_history

    return fetch_fund_industry_allocation_history(fund_code, year)


def existing_periods(db, model, fund_code):
    """延迟导入服务层实现（避免脚本顶层 import app 触发依赖，保持缺依赖时仍可打印提示）。"""
    from app.services.sync.fund_holdings_history import existing_periods as _impl

    return _impl(db, model, fund_code)


def select_missing_periods(periods, existing, overwrite: bool = False):
    from app.services.sync.fund_holdings_history import select_missing_periods as _impl

    return _impl(periods, existing, overwrite)


def persist_history(db, fund_code, holdings_records, industry_records, overwrite: bool = False):
    from app.services.sync.fund_holdings_history import persist_history as _impl

    return _impl(db, fund_code, holdings_records, industry_records, overwrite)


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
    """对给定基金逐只回填 `years` 内全部历史期次（写库 + 逐只 commit）。"""
    load_holdings = fetch_holdings or _fetch_holdings_history
    load_industry = fetch_industry or _fetch_industry_history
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
