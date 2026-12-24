#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""#4000 一次性迁移：万得系指数日线从韭圈儿换到万得 MCP（真实点位）。

## 为什么必须整段换、不能只补数据

韭圈儿那 6 只 `normalized` 序列在 **2025-09-29 重置了归一化基准**（6 只基金指数当日
全部跳到 1000.00，产出 −57%~−99.8% 的假跌幅）。这**不是缺一天**，是整段尺度变了：
段内绝对点位无意义，跨段累计必错。补一天补不掉结构性缺陷。

另 4 只 `anchored` 是用最新真收盘**反推派生**的，每次重跑全量历史点位会整体漂移。

万得 MCP 给的是**真实点位**（`price_mode='raw'`），实测这 10 只全部 0 异常点、
0 长间隙（`8841425.WI` 在韭圈儿的 217 天断档在万得侧不存在）。

## 为什么必须整段删、而不是 upsert

`index_daily` 的写入语义是 `(index_code, trade_date)` upsert。直接 upsert 会让
「旧段 normalized + 新段 raw」拼在同一条序列里——那正是 #2464 记录的**凭空涨跌**，
且接缝不在固定日期，比原来的脏点更难发现。故本脚本**先按 index_code 删整段再整段写**。

## 安全约束

- 默认 **dry-run**（只预检 + 打印将要发生什么），`--apply` 才写库；
- `--apply` 前用 **SQLite backup API** 备份（库有未 checkpoint 的 `-wal`，直接拷文件会漏最新事务）；
- `--apply` 在**单事务**内完成「删 + 写」，中途失败整体回滚，不会留下删一半的库；
- 写前逐只校验：条数 ≥ `MIN_ROWS`、无 |单日收益| > `MAX_ABS_RETURN` 的异常点、
  末日不早于 `today - STALE_DAYS`。任何一只不过 **整批放弃**（不写半套）。

## 用法

    python scripts/switch_index_daily_source_to_wind.py --db backend/invest.db
    python scripts/switch_index_daily_source_to_wind.py --db backend/invest.db --apply
"""

import argparse
import datetime as dt
import pathlib
import sqlite3
import sys
from typing import Any, Dict, List, Tuple

#: 与 `services/manager/manager_returns.DEFAULT_MAX_ABS_RETURN` 同口径（A 股指数单日
#: ±30% 不可能；2024-02 微盘 −13.7% 是真行情，阈值必须高于它）
MAX_ABS_RETURN = 0.30
#: 条数下限：本批最短的是 889033（2,254 条）；1,000 足以把「只取到近一年」挡下来
MIN_ROWS = 1000
#: 末日陈旧阈值（自然日）
STALE_DAYS = 10


def _load_env() -> None:
    """加载 `.env`（只在环境变量缺失时补）。

    显式给候选路径而不是裸 `load_dotenv()`：后者的 `find_dotenv()` 从**脚本文件所在目录**
    向上找（本仓是 `scripts/`，不是后端目录），在 `backend/` 下运行也找不到 `backend/.env`。
    也不写死绝对路径——那是把本机布局固化进仓库。
    """
    try:
        from dotenv import load_dotenv  # noqa: PLC0415
    except ImportError:
        return
    cwd = pathlib.Path.cwd()
    for candidate in (cwd / '.env', cwd / 'backend' / '.env'):
        if candidate.exists():
            load_dotenv(candidate)
            return


def _load_wind_codes() -> List[str]:
    """目标清单**从代码里读**，不在脚本里另抄一份。

    抄一份的后果：job 以后再加目标，脚本与 job 就会静默分叉，谁也不知道该信哪个。
    """
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'backend'))
    from app.services.sync.jobs.index_daily_job import WIND_MCP_INDEX_CODES  # noqa: PLC0415

    return sorted(WIND_MCP_INDEX_CODES)


def _fetch(codes: List[str]) -> Dict[str, List[Dict[str, Any]]]:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'backend'))
    from app.services.adapters import wind_index  # noqa: PLC0415

    if not wind_index.is_available():
        raise SystemExit('WIND_MCP_TOKEN / WIND_MCP_URL 未配置，无法换源')
    result = wind_index.fetch_index_daily_many(codes, full_sync=True)
    for code, message in (result.get('errors') or {}).items():
        print(f'  ✗ {code} 取数失败: {message}')
    return result.get('rows') or {}


def _validate(code: str, rows: List[Dict[str, Any]]) -> List[str]:
    """返回该只的问题清单（空 = 通过）。任何一条不过就整批放弃。"""
    problems: List[str] = []
    if len(rows) < MIN_ROWS:
        problems.append(f'条数 {len(rows)} < {MIN_ROWS}')
    if not rows:
        return problems
    last = rows[-1]['trade_date']
    if (dt.date.today() - last).days > STALE_DAYS:
        problems.append(f'末日 {last} 已陈旧 > {STALE_DAYS} 天')
    bad = []
    for prev, cur in zip(rows, rows[1:]):
        before, now = prev.get('close'), cur.get('close')
        if not before or not now or before <= 0:
            continue
        r = now / before - 1
        if abs(r) > MAX_ABS_RETURN:
            bad.append((cur['trade_date'], round(r * 100, 2)))
    if bad:
        problems.append(f'{len(bad)} 个异常点，首个 {bad[0]}')
    return problems


def _existing_summary(con: sqlite3.Connection, code: str) -> str:
    row = con.execute(
        'select count(*), min(trade_date), max(trade_date) from index_daily where index_code = ?', (code,)
    ).fetchone()
    if not row or not row[0]:
        return '库内 0 条'
    modes = con.execute(
        'select price_mode, source, count(*) from index_daily where index_code = ? group by 1,2', (code,)
    ).fetchall()
    mode_text = ' / '.join(f'{m}({s}) {n}' for m, s, n in modes)
    return f'库内 {row[0]} 条 {row[1]}~{row[2]} [{mode_text}]'


def backup(db_path: pathlib.Path) -> pathlib.Path:
    """SQLite backup API（含未 checkpoint 的 WAL 事务）。"""
    stamp = dt.datetime.now().strftime('%Y%m%d-%H%M%S')
    dest = db_path.with_name(f'{db_path.name}.backup-indexsrc-{stamp}')
    src = sqlite3.connect(f'file:{db_path.as_posix()}?mode=rw', uri=True)
    try:
        dst = sqlite3.connect(str(dest))
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()
    return dest


def _apply(con: sqlite3.Connection, payload: Dict[str, List[Dict[str, Any]]]) -> Tuple[int, int]:
    """单事务：逐只删整段 + 整段写入。返回 `(删除行数, 写入行数)`。"""
    deleted = inserted = 0
    with con:  # 事务边界
        for code, rows in payload.items():
            deleted += con.execute('delete from index_daily where index_code = ?', (code,)).rowcount
            con.executemany(
                'insert into index_daily (index_code, trade_date, close, ret_pct, source, price_mode)'
                ' values (?, ?, ?, null, ?, ?)',
                [(code, r['trade_date'].isoformat(), r['close'], 'wind', 'raw') for r in rows],
            )
            inserted += len(rows)
    return deleted, inserted


def main() -> int:
    parser = argparse.ArgumentParser(description='万得系指数日线换源到万得 MCP（#4000）')
    parser.add_argument('--db', default='backend/invest.db', help='SQLite 库路径')
    parser.add_argument('--apply', action='store_true', help='真正写库（默认 dry-run）')
    args = parser.parse_args()

    db_path = pathlib.Path(args.db)
    if not db_path.exists():
        print(f'库不存在: {db_path}')
        return 2

    _load_env()
    codes = _load_wind_codes()
    print(f'目标 {len(codes)} 只（来自 index_daily_job.WIND_MCP_INDEX_CODES）')

    payload = _fetch(codes)
    missing = [c for c in codes if c not in payload]
    if missing:
        print(f'✗ 未取到：{missing}——整批放弃（不写半套）')
        return 1

    con = sqlite3.connect(f'file:{db_path.as_posix()}?mode=rw', uri=True)
    try:
        failed = False
        print()
        for code in codes:
            rows = payload[code]
            problems = _validate(code, rows)
            mark = '✓' if not problems else '✗'
            print(f'  {mark} {code:<12} 万得 {len(rows):>5} 条 {rows[0]["trade_date"]}~{rows[-1]["trade_date"]}')
            print(f'      {_existing_summary(con, code)}')
            if problems:
                failed = True
                for p in problems:
                    print(f'      ! {p}')
        if failed:
            print('\n校验未通过，未写库。')
            return 1

        if not args.apply:
            print('\n[dry-run] 未写库。加 --apply 执行「备份 → 逐只删整段 → 整段写入」。')
            return 0

        bpath = backup(db_path)
        print(f'\n已备份: {bpath}')
        deleted, inserted = _apply(con, payload)
        print(f'完成: 删除 {deleted} 行 / 写入 {inserted} 行')

        print('\n迁移后口径分布：')
        for code, mode, source, n, lo, hi in con.execute(
            'select index_code, price_mode, source, count(*), min(trade_date), max(trade_date)'
            ' from index_daily group by 1,2,3 order by 1'
        ):
            print(f'  {code:<12} {mode:<10} {source:<10} {n:>5}  {lo}~{hi}')
        return 0
    finally:
        con.close()


if __name__ == '__main__':
    sys.exit(main())
