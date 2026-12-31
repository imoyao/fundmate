# -*- coding: utf-8 -*-
"""QDII 流水的 trade_date 被写成 confirm_date：出核对清单 + 只修有铁证的行（#3593）。

## 背景

QDII 场外申赎 T+2 确认。#3565 修净值精度时发现 118001 的卖出（流水 id=242）
金额÷份额反推出 04-14 的官方净值 1.5550，但 trade_date / confirm_date 都记成 04-16。
修完确认日推算（#3592）后存量不会自愈，故单独一轮出清单核对再改。

## 口径：判定靠证据，不靠代码段，也不靠 id 白名单

候选圈定：基金名称含 QDII 特征词（亚洲/标普/纳指/美国/全球/QDII/海外/纳斯达克）
**且** ``date(trade_date) = date(confirm_date)`` 的流水。名称只用于圈定范围（会漏检
也会误收，见 #1661），**不作为判定依据**。

逐条判定（``_decide``，对全部候选一视同仁）：

1. **转托管腿**（``extra.transfer`` 或 ``import_hash`` 带 ``#transfer``）：不动。
   份额是平移过来的，价格继承转出持仓，不是申赎成交价。
2. **LOF**（名称含 ``LOF``）：不动，标注「场内 LOF 当日确认可能合法，待账单核对」。
   场内规则与场外 T+2 不同，没有账单证据不能因为「代码带 QDII」就改。
3. 反推净值 ``implied = (amount-fee)/quantity``，在确认日**之前** WINDOW_DAYS 天内找
   与它最接近的官方净值日；要求 ``|implied-nav|/nav <= IMPLIED_TOL``，且
   ``stored_price == nav``（#3565 已把截断净值修回官方值，这一相等就是铁证），
   且 ``confirm_date`` 当天的官方净值与存值不同（否则本就是当日成交）。
   满足才改 ``trade_date`` → 反推净值日；否则只出清单不动。

反向核对（验收项）：把第 1、2 条护栏去掉后，160723（2 条）和 025162（1 条）会
被第 3 条数值证据误命中——测试用变异验证证明护栏是承重的，不是摆设。

## 与判重的关系

``import_hash`` 是**源行指纹**（``services/common/import_records.compute_record_hash`` 用
confirm_date/symbol/份额/净值；对账单上的 trade_date 仍是源行的 04-16）。本脚本
**只写 ``transactions.trade_date`` 一列**，金额、份额、价格、确认日、import_hash
逐行不变——与 #3565 同一不变量：重导仍命中原指纹，不会因改了库里的日期而重复落账。

## 安全护栏

- 默认 dry-run（只读）；``--apply`` 才写，写前用 SQLite backup API 备份（WAL 库不能 cp）；
- 单事务 + 断言：改动行数 == 计划行数、其余列逐行不变、归属日（confirm_date 优先）不变；
- 幂等：修完 trade_date != confirm_date，候选自动消失，重跑 affected = 0。

## 用法（backend 目录）

    pdm run python scripts/repair_qdii_trade_date.py              # 预览清单
    pdm run python scripts/repair_qdii_trade_date.py --json       # 机读清单
    pdm run python scripts/repair_qdii_trade_date.py --apply      # 真正修复
    pdm run python scripts/repair_qdii_trade_date.py --db /path/invest.db --apply
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Dict, List, Optional, Sequence, Tuple

# 单位约定（与 app/core/money.py 一致）：价格 0.0001 元、金额 分、份额 0.0001 份
PRICE_UNIT = 10000
CENT = 100
SHARE_UNIT = 10000

NAV_QUANT = Decimal('0.0001')
CENT_QUANT = Decimal('0.01')
IMPLIED_TOL = Decimal('0.002')
WINDOW_DAYS = 10

#: 与 services/common/qdii_classifier.py 同源；脚本独立运行不 import app（任何 cwd 可跑）
QDII_NAME_MARKERS = ('QDII', '海外', '亚洲', '标普', '纳指', '纳斯达克', '美国', '全球')
_LOF_MARKER = 'LOF'
_EXCHANGE_PREFIXES = ('SH', 'SZ', 'BJ')

_DEFAULT_DB = os.getenv('DATABASE_URL', 'sqlite:///./invest.db')
COLS = (
    'id, symbol, position_name, type, trade_date, confirm_date, quantity, price, amount, fee, '
    'extra, import_hash, asset_type'
)


@dataclass
class Proposal:
    """一条候选的核对结论。``kind`` = change / keep / (内部) no_candidate。"""

    kind: str
    txn_id: int
    symbol: str
    name: str
    txn_type: str
    trade_date: str
    confirm_date: str
    amount: Optional[Decimal] = None
    shares: Optional[Decimal] = None
    implied: Optional[Decimal] = None
    nav_date: Optional[date] = None
    nav_official: Optional[Decimal] = None
    nav_confirm: Optional[Decimal] = None
    nav_stored: Optional[Decimal] = None
    new_trade_date: Optional[date] = None
    reason: str = ''

    def as_dict(self) -> dict:
        d = asdict(self)
        for key in ('amount', 'shares', 'implied', 'nav_official', 'nav_confirm', 'nav_stored'):
            d[key] = str(self.__dict__[key]) if self.__dict__[key] is not None else None
        for key in ('nav_date', 'new_trade_date'):
            d[key] = self.__dict__[key].isoformat() if self.__dict__[key] else None
        return d


def _resolve_path(db_arg: Optional[str]) -> str:
    url = db_arg or _DEFAULT_DB
    if url.startswith('sqlite:///'):
        url = url.replace('sqlite:///', '', 1)
    if not os.path.isabs(url):
        url = os.path.abspath(url)
    return url


def _backup(path: str) -> str:
    """SQLite backup API：invest.db 有未 checkpoint 的 -wal，cp 会拷到陈旧快照。"""
    stamp = datetime.now().strftime('%Y%m%d%H%M%S')
    bak = f'{path}.bak.{stamp}'
    src = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
    dst = sqlite3.connect(bak)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    return bak


def _dec(value) -> Optional[Decimal]:
    if value is None or value == '':
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def _parse_day(value) -> Optional[date]:
    """trade_date 是 DateTime（可能带时分秒），confirm_date 是 Date。"""
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _bare_code(symbol: str) -> str:
    code = (symbol or '').strip().upper()
    for prefix in _EXCHANGE_PREFIXES:
        if code.startswith(prefix) and len(code) == len(prefix) + 6:
            return code[len(prefix) :]
    return code


def _is_qdii_name(name: str) -> bool:
    return any(marker in (name or '') for marker in QDII_NAME_MARKERS)


def _is_transfer(row: dict) -> bool:
    """转托管/转换腿：extra.transfer 或 import_hash 后缀 #transfer(-out/in)。"""
    extra = str(row.get('extra') or '')
    ih = str(row.get('import_hash') or '')
    return '"transfer"' in extra or '"conversion"' in extra or '#transfer' in ih


def _load_candidates(conn: sqlite3.Connection) -> List[dict]:
    """圈定范围：名称含 QDII 特征词，且交易日期与确认日期同日。"""
    rows = conn.execute(
        f'SELECT {COLS} FROM transactions '
        'WHERE trade_date IS NOT NULL AND confirm_date IS NOT NULL '
        '  AND quantity > 0 AND price > 0 AND amount > 0 '
        'ORDER BY id'
    ).fetchall()
    names = {code: name for code, name in conn.execute('SELECT fund_code, name FROM funds')}
    picked: List[dict] = []
    for row in rows:
        d = dict(zip(COLS.split(', '), row))
        name = names.get(_bare_code(d['symbol'])) or (d['position_name'] or '')
        d['name'] = name
        if not _is_qdii_name(name):
            continue
        if _parse_day(d['trade_date']) != _parse_day(d['confirm_date']):
            continue
        picked.append(d)
    return picked


def _load_navs(
    conn: sqlite3.Connection, codes: Sequence[str], lo: date, hi: date
) -> Dict[str, List[Tuple[date, Decimal]]]:
    series: Dict[str, List[Tuple[date, Decimal]]] = {}
    unique = sorted({c for c in codes if c})
    for start in range(0, len(unique), 500):
        chunk = unique[start : start + 500]
        sql = (
            'SELECT fund_code, date, unit_nav FROM daily_worth '
            f'WHERE fund_code IN ({",".join("?" * len(chunk))}) '
            'AND date >= ? AND date <= ? AND unit_nav IS NOT NULL'
        )
        for code, raw_day, raw_nav in conn.execute(sql, [*chunk, lo.isoformat(), hi.isoformat()]):
            nav, day = _dec(raw_nav), _parse_day(raw_day)
            if nav is None or nav <= 0 or day is None:
                continue
            series.setdefault(str(code), []).append((day, nav))
    return series


def _decide(row: dict, navs: Dict[str, List[Tuple[date, Decimal]]]) -> Proposal:
    """逐条判定：返回 change（可被 --apply 修改）或 keep（只出清单）。"""
    day, confirm = _parse_day(row['trade_date']), _parse_day(row['confirm_date'])
    base = Proposal(
        kind='keep',
        txn_id=int(row['id']),
        symbol=row['symbol'] or '',
        name=row.get('name') or '',
        txn_type=row['type'] or '',
        trade_date=str(row['trade_date'])[:10],
        confirm_date=str(row['confirm_date'])[:10],
        amount=(Decimal(int(row['amount'])) / Decimal(CENT)).quantize(CENT_QUANT),
        shares=(Decimal(int(row['quantity'])) / Decimal(SHARE_UNIT)).quantize(NAV_QUANT),
        nav_stored=(Decimal(int(row['price'])) / Decimal(PRICE_UNIT)).quantize(NAV_QUANT),
    )
    if day is None or confirm is None:
        base.reason = '日期缺失'
        return base

    if _is_transfer(row):
        base.reason = '转托管/转换腿：份额平移、价格继承，非申赎成交价，不动'
        return base
    if _LOF_MARKER in base.name.upper():
        base.reason = '场内 LOF 当日确认可能合法，待账单核对；不因代码带 QDII 就改'
        return base

    fee = _dec(row.get('fee')) or Decimal(0)
    net = (Decimal(int(row['amount'])) - int(fee)) / Decimal(CENT)
    base.implied = (net / base.shares).quantize(NAV_QUANT, rounding=ROUND_HALF_UP)

    series = navs.get(_bare_code(base.symbol), [])
    # 只看确认日之前的净值：反推日必须严格早于 confirm_date
    earlier = [(d, nav) for d, nav in series if 0 < (confirm - d).days <= WINDOW_DAYS]
    if not earlier:
        base.reason = f'确认日前 {WINDOW_DAYS} 天窗口内无官方净值'
        return base
    nav_date, nav_official = min(earlier, key=lambda it: (abs(it[1] - base.implied), -it[0].toordinal()))
    base.nav_date, base.nav_official = nav_date, nav_official
    base.nav_confirm = next((nav for d, nav in series if d == confirm), None)

    deviation = abs(base.implied - nav_official) / nav_official
    if deviation > IMPLIED_TOL:
        base.reason = (
            f'反推净值 {base.implied} 与 {nav_date} 官方 {nav_official} 相差 {deviation:.2%}，证据不足，待账单核对'
        )
        return base
    if base.nav_stored != nav_official:
        base.reason = (
            f'存值 {base.nav_stored} != {nav_date} 官方 {nav_official}（不符合 #3565 精度修复口径），'
            '不能断定 trade_date 被写成确认日'
        )
        return base
    if base.nav_confirm is not None and abs(base.nav_confirm - nav_official) <= IMPLIED_TOL * nav_official:
        base.reason = '确认日净值 == 反推净值，无法区分当日成交与 T+2，不动'
        return base

    base.kind = 'change'
    base.new_trade_date = nav_date
    base.reason = (
        f'金额÷份额={base.implied} == {nav_date} 官方 {nav_official}（确认日 {confirm} 官方 '
        f'{base.nav_confirm or "-"}）；存值同源 ⇒ trade_date 被写成确认日，改回 {nav_date}'
    )
    return base


def _fmt(value) -> str:
    return '-' if value is None else str(value)


def _print_checklist(items: Sequence[Proposal]) -> None:
    print('\n=== QDII 存量 trade_date 核对清单 ===')
    if not items:
        print('  没有 trade_date == confirm_date 的 QDII 候选')
        return
    for p in items:
        verdict = '改' if p.kind == 'change' else '不改'
        print(
            f'  id={p.txn_id} {p.symbol} {p.name} {p.txn_type} trade_date={p.trade_date} confirm_date={p.confirm_date}'
        )
        print(
            f'    金额={_fmt(p.amount)} 份额={_fmt(p.shares)} 反推净值={_fmt(p.implied)} '
            f'反推净值日={_fmt(p.nav_date)} 官方={_fmt(p.nav_official)} 存值={_fmt(p.nav_stored)}'
        )
        print(f'    结论={verdict}  依据: {p.reason}')


def main() -> int:
    parser = argparse.ArgumentParser(description='QDII 存量 trade_date 核对与修复（只改 trade_date）')
    parser.add_argument('--db', default=None, help='数据库路径（默认 DATABASE_URL / ./invest.db）')
    parser.add_argument('--apply', action='store_true', help='真正写库（默认只预览）')
    parser.add_argument('--json', action='store_true', help='输出机读 JSON 清单')
    args = parser.parse_args()

    path = _resolve_path(args.db)
    if not os.path.exists(path):
        print(f'数据库文件不存在：{path}', file=sys.stderr)
        return 2

    conn = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
    try:
        candidates = _load_candidates(conn)
        if not candidates:
            print('没有 trade_date == confirm_date 的 QDII 候选，无需修复。')
            return 0
        confirms = [_parse_day(r['confirm_date']) for r in candidates]
        lo = min(d for d in confirms if d) - timedelta(days=WINDOW_DAYS)
        hi = max(d for d in confirms if d)
        navs = _load_navs(conn, [r['symbol'] for r in candidates], lo, hi)
        proposals = [_decide(r, navs) for r in candidates]
    finally:
        conn.close()

    changes = [p for p in proposals if p.kind == 'change']
    if args.json:
        print(json.dumps([p.as_dict() for p in proposals], ensure_ascii=False, indent=2))
    else:
        print(f'目标数据库: {path}')
        _print_checklist(proposals)
        print(f'\n汇总: 候选 {len(proposals)} 行，可改 {len(changes)} 行，保留 {len(proposals) - len(changes)} 行')

    if not args.apply:
        if not args.json:  # JSON 模式必须是纯 JSON，尾注会破坏机读
            print('\n[dry-run] 未写库；要落盘请加 --apply')
        return 0

    if not changes:
        print('\n没有可改的行，不备份也不写库（幂等）。')
        return 0

    bak = _backup(path)
    print(f'\n已备份: {bak}')

    before: Dict[int, tuple] = {}
    writer = sqlite3.connect(f'file:{path}?mode=rw', uri=True)
    try:
        writer.execute('BEGIN IMMEDIATE')
        for p in changes:
            before[p.txn_id] = writer.execute(f'SELECT {COLS} FROM transactions WHERE id=?', (p.txn_id,)).fetchone()
        for p in changes:
            cur = writer.execute(
                'UPDATE transactions SET trade_date=? WHERE id=? AND trade_date=? AND confirm_date=?',
                (p.new_trade_date.isoformat(), p.txn_id, p.trade_date, p.confirm_date),
            )
            if cur.rowcount != 1:
                raise RuntimeError(f'id={p.txn_id} 更新 {cur.rowcount} 行，预期 1 行；整体回滚')
        # 断言：只有 trade_date 变了，其余列逐行一致（归属日走 confirm_date 优先 ⇒ 不变）
        for p in changes:
            old = before[p.txn_id]
            new = writer.execute(f'SELECT {COLS} FROM transactions WHERE id=?', (p.txn_id,)).fetchone()
            assert old is not None and new is not None, f'id={p.txn_id} 行丢失'
            for idx, col in enumerate(COLS.split(', ')):
                if col == 'trade_date':
                    continue
                assert old[idx] == new[idx], f'id={p.txn_id} 的 {col} 被意外改动: {old[idx]!r} -> {new[idx]!r}'
        writer.commit()
    except Exception:
        writer.rollback()
        raise
    finally:
        writer.close()

    print(f'已改 {len(changes)} 行 trade_date；金额/份额/价格/确认日/import_hash 逐行未动。')
    return 0


if __name__ == '__main__':
    sys.exit(main())
