# -*- coding: utf-8 -*-
"""回填天天基金自选投顾的存量空名称（2026-12-23 补名修复上线前的遗留数据）。

背景（根因）：
上游 ``TTFUND_FAVOR_ZX`` 的 ``tg_query`` 只返回投顾码（如 ``FP14LGN``）不带名称。
补名模块 ``services/watchlist/watchlist_sync_advisor_names.py`` 于 2026-12-23 21:11 才上线，
而当天 20:08 已同步落库的 27 条 ``source='connector:ttfund'`` 组合行 ``name`` 落成空串，
且 ``advisor_portfolios`` 目录里也无这些码 → 展示链「快照 → 反查链 → symbol」两级落空，
界面只剩编码。本脚本一次性补齐这类存量行的 ``watchlist.name`` 快照与投顾目录行。

复用 ``backfill_empty_advisor_names``：本地目录优先，缺失才按 TGCODE 查天天基金公开
接口 ``FundIATGInfoAggr`` 取 ``TGNAME`` 并按需回填 ``platform='TIANTIAN'`` 目录；查不到
名称的保持空串，绝不编造。幂等，重跑 filled=0。

用法（backend 目录）：
    pdm run python scripts/backfill_ttfund_advisor_names.py            # DRY-RUN（默认，只统计）
    pdm run python scripts/backfill_ttfund_advisor_names.py --apply    # 备份后执行修复
    pdm run python scripts/backfill_ttfund_advisor_names.py --db <path># 指定库文件

安全措施：
- 默认 DRY-RUN，不写库；
- --apply 前把受影响行的 (symbol, family_id, name) 备份到
  ``watchlist_advisor_name_backup_<date>``，备份表保留不删；
- 只改 ``watchlist.name`` 空串的天天自选投顾行 + 按需补 ``advisor_portfolios``，
  不碰任何其它字段 / 其它来源 / 手工条目。
"""

from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from datetime import date
from pathlib import Path

DEFAULT_DB = Path(__file__).resolve().parent.parent / 'invest.db'
BACKUP_TABLE = 'watchlist_advisor_name_backup_{date}'


def _connect_sa(db_path: Path):
    """复用应用 ORM 会话，确保补名口径与线上完全一致。"""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    os.environ['APP_ENV'] = 'development'
    os.environ['DEV_DATABASE_URL'] = f'sqlite:///{db_path}'

    engine = create_engine(f'sqlite:///{db_path}')
    return sessionmaker(bind=engine)()


def _target_rows(db_path: Path):
    """只读列出待补行（DRY-RUN 与 --apply 共用同一判据）。"""
    conn = sqlite3.connect(f'file:{db_path}?mode=ro', uri=True)
    try:
        return conn.execute(
            'SELECT symbol, family_id, name FROM watchlist '
            "WHERE asset_type='portfolio' AND source='connector:ttfund' "
            "AND (name IS NULL OR TRIM(name)='') ORDER BY symbol"
        ).fetchall()
    finally:
        conn.close()


def dry_run(db_path: Path) -> int:
    from app.services.watchlist.watchlist_sync_advisor_names import fetch_ttfund_advisor_name

    rows = _target_rows(db_path)
    conn = sqlite3.connect(f'file:{db_path}?mode=ro', uri=True)
    try:
        catalog = dict(conn.execute('SELECT code, name FROM advisor_portfolios').fetchall())
    finally:
        conn.close()
    print(f'[DRY-RUN] 待补天天自选投顾空名称行 {len(rows)} 条（库：{db_path}）')
    filled = 0
    for symbol, family_id, _name in rows:
        name = (catalog.get(symbol) or '').strip() or (fetch_ttfund_advisor_name(symbol) or '')
        if name:
            filled += 1
            print(f'  {symbol} (family={family_id}) -> {name}')
        else:
            print(f'  {symbol} (family={family_id}) -> [查不到名称，保持空串]')
    print(f'[DRY-RUN] 可补 {filled}/{len(rows)} 条；加 --apply 执行修复')
    return 0


def apply_fix(db_path: Path) -> int:
    from app.services.watchlist.watchlist_sync_advisor_names import backfill_empty_advisor_names

    rows = _target_rows(db_path)
    if not rows:
        print('[SKIP] 无待补行，已是最新')
        return 0

    table = BACKUP_TABLE.format(date=date.today().isoformat().replace('-', ''))
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            f'CREATE TABLE IF NOT EXISTS {table} '
            '(symbol TEXT, family_id INTEGER, name TEXT, backed_up_at TEXT DEFAULT CURRENT_TIMESTAMP)'
        )
        conn.executemany(f'INSERT INTO {table} (symbol, family_id, name) VALUES (?, ?, ?)', rows)
        conn.commit()
        print(f'[BACKUP] {len(rows)} 行已备份到 {table}')
    finally:
        conn.close()

    with _connect_sa(db_path) as session:
        out = backfill_empty_advisor_names(session, commit=True)
    print(f'[OK] 扫描 {out["scanned"]} 行，回填名称 {out["filled"]} 行')
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description='回填天天基金自选投顾的存量空名称')
    parser.add_argument('--apply', action='store_true', help='备份后执行修复（默认只做 DRY-RUN）')
    parser.add_argument('--db', type=Path, default=DEFAULT_DB, help='SQLite 库文件路径')
    args = parser.parse_args()
    if not args.db.exists():
        print(f'[ERR] 库文件不存在：{args.db}', file=sys.stderr)
        return 2
    return apply_fix(args.db) if args.apply else dry_run(args.db)


if __name__ == '__main__':
    raise SystemExit(main())
