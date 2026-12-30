#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""#4000 巡检：`index_daily` 里的异常点与断档。

判据只有两条，都来自「这条序列能不能被下游直接用来算收益」：

1. **同一 `(source, price_mode)` 段内相邻两日收益 |r| > 30%**。A 股指数有涨跌停与
   分散效应，单日 ±30% 不可能；基金指数同理。（2024-02 微盘单日 −13.7% 是**真实**
   行情，故阈值必须高于它。）跨 `(source, price_mode)` 的两行**不是同一把尺子**，
   相除没有收益语义，不计入异常点，但单列为「源归属切换点」告警清单，不隐藏混源。
2. **同一段内相邻两日间隔 > 30 自然日**。断档本身不造假，但「跨档当单日」会造出
   一个不存在的巨幅收益（`8841425.WI` 实测 217 天断档 → 被算成单日 +37%）。

## 为什么要有白名单，而不是调阈值

上证 1993-01-04 **+671.60%** 是真实行情（当日放开限价），而 2025-09-29 `885001.WI`
的 −91.56% 是数据错误（韭圈儿重置归一化基准）。两者在「单日极值」这个维度上完全一样：
放宽阈值会漏脏点，收紧会误伤真实历史。**阈值法区分不了「真暴涨」与「数据错误」**，
所以真实历史必须逐条登记豁免并写明理由。

## 用法

    python scripts/check_index_daily_outliers.py                    # 默认库
    python scripts/check_index_daily_outliers.py --db <path>
    python scripts/check_index_daily_outliers.py --json             # 机器可读
    python scripts/check_index_daily_outliers.py --threshold 0.25

存在**未豁免**的异常点时退出码 = 1（可当 CI 门禁 / cron 告警）。
"""

import argparse
import importlib.util
import json
import pathlib
import sqlite3
import sys
from collections import defaultdict
from typing import Dict, List

# 判定口径单一来源：本地巡检（local_checks）与本脚本共用同一份 scan / 白名单。
# 按文件路径加载而非 `from app.services import ...`：CI 的 scripts job 用裸 Python
# （没有后端 venv 的 python-dotenv），经 `app/__init__.py` 导入会 ModuleNotFoundError；
# 该模块顶层只依赖标准库，直接加载即可独立运行。
_check_path = pathlib.Path(__file__).resolve().parents[1] / 'backend' / 'app' / 'services' / 'index' / 'index_daily_outlier_check.py'
_spec = importlib.util.spec_from_file_location('index_daily_outlier_check', _check_path)
ocheck = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ocheck)

DEFAULT_THRESHOLD = ocheck.DEFAULT_THRESHOLD
MAX_GAP_DAYS = ocheck.MAX_GAP_DAYS
WHITELIST = ocheck.WHITELIST
scan = ocheck.scan
_exempt = ocheck.exempt


def _load(db_path: pathlib.Path) -> Dict[str, List[tuple]]:
    con = sqlite3.connect(f'file:{db_path.as_posix()}?mode=ro', uri=True)
    try:
        rows = con.execute(
            'select index_code, trade_date, close, source, price_mode from index_daily'
            ' order by index_code, trade_date'
        ).fetchall()
    finally:
        con.close()
    by: Dict[str, List[tuple]] = defaultdict(list)
    for code, d, close, source, mode in rows:
        by[code].append((d, close, source, mode))
    return by


def main() -> int:
    parser = argparse.ArgumentParser(description='index_daily 异常点 / 断档巡检（#4000）')
    parser.add_argument('--db', default='backend/invest.db', help='SQLite 库路径')
    parser.add_argument('--threshold', type=float, default=DEFAULT_THRESHOLD, help='单日收益阈值（小数）')
    parser.add_argument('--json', action='store_true', help='输出 JSON')
    args = parser.parse_args()

    db_path = pathlib.Path(args.db)
    if not db_path.exists():
        print(f'库不存在: {db_path}')
        return 2

    by = _load(db_path)
    findings = scan(by, args.threshold)
    unexempt = [x for x in findings['outliers'] if not _exempt(x)]
    exempted = [x for x in findings['outliers'] if _exempt(x)]

    if args.json:
        print(
            json.dumps(
                {
                    'index_count': len(by),
                    'row_count': sum(len(v) for v in by.values()),
                    'outliers': findings['outliers'],
                    'unexempt': unexempt,
                    'exempted': exempted,
                    'gaps': findings['gaps'],
                    'switches': findings['switches'],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 1 if unexempt else 0

    print(f'扫描 {len(by)} 个指数 / {sum(len(v) for v in by.values())} 行（阈值 |{args.threshold:.0%}|）')
    print(f'异常点 {len(findings["outliers"])} 个（其中白名单豁免 {len(exempted)}）')
    print(f'源归属切换点 {len(findings["switches"])} 处（混源接缝，不并入异常点）')

    if findings['outliers']:
        print()
        print(f'{"code":<12} {"date":<12} {"ret%":>9} {"prev":>12} {"close":>12} {"mode":<11} {"source":<11} 状态')
        for x in findings['outliers']:
            status = '豁免' if _exempt(x) else '**未豁免**'
            print(
                f'{x["index_code"]:<12} {x["date"][:10]:<12} {x["ret_pct"]:>9.2f} {x["prev_close"]:>12.2f}'
                f' {x["close"]:>12.2f} {str(x["price_mode"]):<11} {str(x["source"]):<11} {status}'
            )

    if findings['gaps']:
        print()
        print(f'断档 {len(findings["gaps"])} 处（> {MAX_GAP_DAYS} 自然日）：')
        for g in findings['gaps']:
            print(f'  {g["index_code"]:<12} {g["from"]} → {g["to"]}  {g["days"]} 天  [{g["source"]}/{g["price_mode"]}]')

    if findings['switches']:
        print()
        print('源归属切换点（同日两套尺度，待用万得真实点位覆盖）：')
        for s in findings['switches'][:15]:
            print(f'  {s["index_code"]:<12} {s["date"][:10]:<12} {s["from"]} → {s["to"]}')
        if len(findings['switches']) > 15:
            print(f'  ... 其余 {len(findings["switches"]) - 15} 处（用 --json 查看全量）')
        print('  修复：python scripts/repair_index_daily_wind_upsert.py --apply（幂等覆盖，不删整段）')

    if unexempt:
        print(f'\n✗ {len(unexempt)} 个未豁免异常点 —— 数据源可能有新脏点，或需要补白名单理由。')
        return 1
    print('\n✓ 无未豁免异常点。')
    return 0


if __name__ == '__main__':
    sys.exit(main())
