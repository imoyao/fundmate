# -*- coding: utf-8 -*-
"""修复场外基金分红流水的 ``asset_type``：``stock`` → 持仓的 ``fund`` / ``money_fund``（#3627）。

## 为什么需要这个脚本

``position_service.process_dividend`` / ``_create_dividend_cash_txn`` 落分红流水时
用的是 ``_get_asset_type(data)``，**没有把已知持仓的品种传进去**。分红请求体常不带
``type``，而 ``_get_asset_type`` 在缺场所信息时对任何 6 位数字码都推成 ``stock``
（该函数 docstring 自己记着 ``004369 → stock`` 这个已知误判）。

后果有两层，都不是日志噪声：

1. **身份键分家**：流水 ``symbol_norm`` 落成 ``EXCHANGE:SZ003834``，持仓是
   ``OTC:003834`` —— 同一只基金在库里两个身份，按身份聚合的读侧（清仓周期 / 对账）
   永远闭合不上。这是 #2773 为「卖出」修过的同一个坑，分红路径当时漏了；
2. **假名录缺口**：``held_symbols`` 的白名单含 ``stock`` ⇒ 基金码被当成场内标的
   ⇒ ``missing_catalog_symbols`` 算缺口 ⇒ 补录 job 拿场内接口反复查、反复失败
   （本机实测 14 个码 / 76 行，``securities_backfill`` 每轮 14/14 FAILED）。

代码侧已由本卡修掉（只防新增），存量不会自愈 —— 所以需要这个脚本跑一次。

## 判据：四条同时成立才动

- ``transactions.type == 'dividend'``（只修分红行；买卖行的品种本来就是对的）；
- ``transactions.asset_type == 'stock'``（落错的那一类）；
- ``positions`` 里同一 ``symbol`` 的持仓品种是 ``fund`` / ``money_fund``（场外）；
- ``transactions.symbol`` 是**裸 6 位码**且当前 ``symbol_norm`` 是 ``EXCHANGE:...``
  —— 只修「身份被写歪」的行。带交易所前缀的场内 LOF/ETF 分红（真实场内身份）
  一律跳过：改它会真的把身份键从 EXCHANGE 翻成 OTC。

同一 ``symbol`` 若在多个账本里各有一行持仓且品种不一致，**跳过并报出**，不猜。

## 不变量

- 只改 ``asset_type`` 与 ``symbol_norm`` 两列；金额 / 份额 / 日期 / ``import_hash``
  等一律不动（改完逐列比对冻结列）；
- 幂等：修完重跑命中 0 行；
- 默认 dry-run，``--apply`` 才写，且写前自动备份 DB 文件。

## 用法（backend 目录）

    python scripts/repair_fund_dividend_asset_type.py           # 预览
    python scripts/repair_fund_dividend_asset_type.py --apply   # 真正修复
"""

from __future__ import annotations

import argparse
import os
import shutil
import sqlite3
import sys
from dataclasses import dataclass
from datetime import datetime
from typing import List, Optional, Tuple

_DEFAULT_DB = os.getenv('DATABASE_URL', 'sqlite:///./invest.db')

#: 写库后必须逐行不变的列（审计原文一个字都不能动）
FROZEN_COLUMNS = (
    'position_id',
    'type',
    'trade_date',
    'confirm_date',
    'quantity',
    'price',
    'amount',
    'fee',
    'realized_pnl',
    'import_hash',
    'ledger_id',
    'position_name',
    'account_name',
    'notes',
    'status',
    'source',
)

_OTC_ASSET_TYPES = ('fund', 'money_fund')


@dataclass
class Proposal:
    """一条待修流水。"""

    txn_id: int
    symbol: str
    old_asset_type: str
    new_asset_type: str
    old_symbol_norm: str
    new_symbol_norm: str


@dataclass
class Skipped:
    """一条被判据挡下的候选（必须报出来，不能静默）。"""

    txn_id: int
    symbol: str
    reason: str


def _db_path(raw: str) -> str:
    """``sqlite:///./invest.db`` → ``./invest.db``；已是路径则原样返回。"""
    text = (raw or '').strip()
    if text.startswith('sqlite:///'):
        return text[len('sqlite:///') :]
    if text.startswith('sqlite://'):
        return text[len('sqlite://') :]
    return text


def _is_bare_code(symbol: str) -> bool:
    """场外基金按约定存**裸 6 位码**（`core/venues`）；带前缀的一律不动。"""
    return len(symbol) == 6 and symbol.isdigit()


def collect(conn: sqlite3.Connection) -> Tuple[List[Proposal], List[Skipped]]:
    """枚举候选并给出改写方案；不做任何写入。"""
    rows = conn.execute(
        """
        select t.id, t.symbol, t.asset_type, t.symbol_norm, p.type as position_type
        from transactions t
        join positions p on p.symbol = t.symbol
        where t.type = 'dividend'
          and t.asset_type = 'stock'
          and p.type in ('fund', 'money_fund')
        order by t.id
        """
    ).fetchall()

    proposals: List[Proposal] = []
    skipped: List[Skipped] = []
    proposed_ids: set[int] = set()
    seen: dict[int, str] = {}
    conflicted: dict[int, str] = {}

    for txn_id, symbol, old_type, old_norm, position_type in rows:
        symbol = (symbol or '').strip()
        # 同一 symbol 多账本持仓品种不一致：先记下冲突，最后统一跳过
        if seen.get(txn_id) and seen[txn_id] != position_type:
            conflicted[txn_id] = f'同一 symbol 的持仓品种不一致（{seen[txn_id]} vs {position_type}）'
            continue
        seen[txn_id] = position_type

    for txn_id, symbol, old_type, old_norm, position_type in rows:
        symbol = (symbol or '').strip()
        if txn_id in conflicted:
            skipped.append(Skipped(txn_id, symbol, conflicted[txn_id]))
            continue
        if txn_id in proposed_ids:
            continue  # join 展开了多行持仓，只处理一次
        if not _is_bare_code(symbol):
            skipped.append(Skipped(txn_id, symbol, 'symbol 不是裸 6 位码（场内身份，不动）'))
            continue
        if not str(old_norm or '').startswith('EXCHANGE:'):
            skipped.append(Skipped(txn_id, symbol, f'symbol_norm 已是 {old_norm!r}，无需改'))
            continue
        proposed_ids.add(txn_id)
        proposals.append(
            Proposal(
                txn_id=txn_id,
                symbol=symbol,
                old_asset_type=old_type,
                new_asset_type=position_type,
                old_symbol_norm=old_norm,
                new_symbol_norm=f'OTC:{symbol}',
            )
        )

    # 被跳过项去重（join 展开会重复出现）
    deduped: dict[int, Skipped] = {}
    for item in skipped:
        deduped.setdefault(item.txn_id, item)
    return proposals, list(deduped.values())


def _snapshot(conn: sqlite3.Connection, txn_id: int) -> Optional[dict]:
    cols = ', '.join(FROZEN_COLUMNS)
    row = conn.execute(f'select {cols} from transactions where id = ?', (txn_id,)).fetchone()
    return None if row is None else dict(zip(FROZEN_COLUMNS, row))


def apply(conn: sqlite3.Connection, proposals: List[Proposal]) -> int:
    """单事务写入，逐行断言冻结列未变、身份键已改对。返回实际改动行数。"""
    before = {p.txn_id: _snapshot(conn, p.txn_id) for p in proposals}
    changed = 0
    with conn:  # 单事务：任一行断言失败即整体回滚
        for p in proposals:
            cur = conn.execute(
                'update transactions set asset_type = ?, symbol_norm = ? where id = ?',
                (p.new_asset_type, p.new_symbol_norm, p.txn_id),
            )
            if cur.rowcount != 1:
                raise RuntimeError(f'id={p.txn_id} 更新行数 {cur.rowcount}，拒绝继续（已回滚）')
            row = conn.execute('select asset_type, symbol_norm from transactions where id = ?', (p.txn_id,)).fetchone()
            if row != (p.new_asset_type, p.new_symbol_norm):
                raise RuntimeError(f'id={p.txn_id} 写后回读不一致 {row!r}（已回滚）')
            if _snapshot(conn, p.txn_id) != before[p.txn_id]:
                raise RuntimeError(f'id={p.txn_id} 冻结列被改动（已回滚）')
            changed += 1
    return changed


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description='把场外基金分红流水的 asset_type 修回持仓品种（#3627）')
    parser.add_argument('--db', default=_DEFAULT_DB, help='数据库（默认取 DATABASE_URL / ./invest.db）')
    parser.add_argument('--apply', action='store_true', help='真正写库（默认只预览）')
    args = parser.parse_args(argv)

    path = _db_path(args.db)
    if not os.path.exists(path):
        print(f'找不到数据库：{path}', file=sys.stderr)
        return 2

    conn = sqlite3.connect(path)
    try:
        proposals, skipped = collect(conn)
        print(f'候选 {len(proposals)} 行待修，跳过 {len(skipped)} 行')
        for p in proposals:
            print(
                f'  #{p.txn_id} {p.symbol}: {p.old_asset_type} → {p.new_asset_type}'
                f' | {p.old_symbol_norm} → {p.new_symbol_norm}'
            )
        for s in skipped:
            print(f'  跳过 #{s.txn_id} {s.symbol}: {s.reason}')

        if not proposals:
            print('没有待修行（幂等：已修过或本库无此形态）')
            return 0
        if not args.apply:
            print('\n预览模式，未写库。确认无误后加 --apply。')
            return 0

        backup = f'{path}.bak-{datetime.now().strftime("%Y%m%d%H%M%S")}'
        shutil.copy2(path, backup)
        print(f'已备份 → {backup}')

        changed = apply(conn, proposals)
        print(f'已修 {changed} 行')

        # 修完必须归零，否则说明判据漏了口径
        leftover, _ = collect(conn)
        if leftover:
            print(f'⚠ 仍有 {len(leftover)} 行命中判据，需人工复核', file=sys.stderr)
            return 1
        print('复检：命中 0 行（幂等）')
        return 0
    finally:
        conn.close()


if __name__ == '__main__':
    raise SystemExit(main())
