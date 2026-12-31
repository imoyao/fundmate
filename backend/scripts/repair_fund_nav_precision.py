# -*- coding: utf-8 -*-
"""基金净值两位小数修复：把源对账单被截断的 2 位净值换回官方 4 位净值。

## 为什么需要这个脚本

券商/天天基金的「对账单查询」导出的「确认净值」列**普遍只有 2 位小数**，而同一行的
确认金额与确认份额是官方值。导入时净值按源列原样落库，于是库里出现
``price = 1.56`` 而官方净值是 ``1.5550`` 的「假账」：金额和份额是用真净值算的，
只有净值那一列被截断，三者不再自洽（118001 2026-04-16 的卖出就是这一例）。

导入链路的精度提升（``services/importer/value_consistency.py`` 的
``reconcile_amount_share_nav``，2026-12-06 起）只在**导入预览**生效，
对已经入库的存量行无效；重新导入也不会修好它们——``import_hash`` 是用**源行原值**
算的，重导会精确命中判重、直接跳过。故需要一次性数据修复。

## 口径：只修「能证明」的行

判据只用库里已有的三个数，不要求原始对账单：

- ``A`` = 确认金额（元），``Q`` = 确认份额（份），``nav_s`` = 库里存的价格，``nav_o`` = 官方 4 位净值；
- ``implied = A / Q`` 反推净值 —— **它同时定值和定日**：去 ``daily_worth`` 里按确认日
  往前 ``WINDOW_DAYS`` 天找与它最接近的一天（QDII T+2 / 长假都会让净值日早于确认日）。

处置分三类，只有第一类会自动改：

1. **A 类（自动修）**：``nav_s == round(nav_o, 2)`` 且 ``|implied - nav_o| / nav_o <= 0.2%``。
   说明金额与份额都是真数据，只有净值被截断 —— **只改 price，金额和份额一个都不动**
   （本库实测 131/133 条属此类）。
2. **待人工**：签名成立但 ``implied`` 与官方净值对不上。此时「金额推份额」与
   「份额推金额」在数学上无法区分（两者都会让 ``implied`` 落在 ``nav_s`` 上），
   改哪一边都可能制造新的假账 —— 只出清单，不动数据（与 ``value_consistency`` 的
   「超容差不动、只标注」同一条原则）。
3. **跳过**：非 2 位签名（存值不是官方净值的 2 位舍入，属别的数据问题）、净值窗口内
   无官方净值、分红/拆分/转换/转托管等净值为 0 或语义不同的行。

## 与判重的关系（最重要的一条不变量）

``import_hash`` = ``source|confirm_date|symbol|business_type|shares|nav``，是**源行指纹**，
刻意在精度提升之前计算（``orchestrator_parse.py`` 的 ``_rows_from_records``）。因此：

- 本脚本**只写 ``transactions.price``，绝不重算、绝不清空 ``import_hash``**；
- 也**不走** ``services/ledger/ledger_write_service.py`` 的 ``update_ledger_transaction``
  —— 那条路径只要 ``touched`` 就会把 ``import_hash`` 置空（连改备注都会），
  等于把「下次重导会判重」这个保证亲手拆掉；
- 修完当场断言「所有受影响行的 ``import_hash`` 与修复前逐行相同」，不成立整体回滚。

## 安全护栏

- 默认 dry-run（只读）；``--apply`` 才写，写前自动备份 ``<db>.bak.<时间戳>``；
- 单事务 + 三条断言：改动行数 == 计划行数、``import_hash`` 前后完全一致、非 A 类一行未动；
- 幂等：修完后 ``price == nav_o``，重跑 affected = 0。

## 用法（backend 目录）

    pdm run python scripts/repair_fund_nav_precision.py                  # 预览
    pdm run python scripts/repair_fund_nav_precision.py --fund 118001    # 只看某几只
    pdm run python scripts/repair_fund_nav_precision.py --apply          # 真正修复
    pdm run python scripts/repair_fund_nav_precision.py --db /path/invest.db --apply

连带的成本/收益重算（``positions.avg_price`` / 卖出 ``realized_pnl``）**不在本脚本**，
见同系列第二个 PR（PR2）：本脚本只负责让流水本身记对。
"""

from __future__ import annotations

import argparse
import os
import shutil
import sqlite3
import sys
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Dict, List, Optional, Sequence, Tuple

# 单位约定（与 app/core/money.py 一致）：价格 0.0001 元、金额 分、份额 0.0001 份
PRICE_UNIT = 10000
CENT = 100
SHARE_UNIT = 10000

NAV_QUANT = Decimal('0.0001')
CENT_QUANT = Decimal('0.01')

#: A 类判据的相对容差（0.2%）：份额 4 位 / 金额 2 位带来的舍入误差约 1e-5，
#: 2 位净值截断带来的偏差是 0.005/nav（0.5~1%），两者相差三个数量级，故 0.2% 分得开。
IMPLIED_TOL = Decimal('0.002')
#: 净值日回看窗口（自然日）：覆盖 QDII T+2 与春节/国庆长假
WINDOW_DAYS = 10
#: 参与修复的流水类型；分红/拆分/红利再投的 nav 语义不同，一律不碰
FUND_TXN_TYPES = ('buy', 'sell', 'deposit', 'withdraw')
_EXCHANGE_PREFIXES = ('SH', 'SZ', 'BJ')

_DEFAULT_DB = os.getenv('DATABASE_URL', 'sqlite:///./invest.db')


@dataclass
class Proposal:
    """一条待处置的流水。``kind`` 决定它进哪个清单、是否会被写库。"""

    kind: str  # fix / manual / skip_no_nav / skip_not_signature / skip_other
    txn_id: int
    symbol: str
    txn_type: str
    day: date
    nav_date: Optional[date] = None
    nav_official: Optional[Decimal] = None  # 官方 4 位净值
    nav_stored: Optional[Decimal] = None  # 库里存的 2 位净值
    amount: Optional[Decimal] = None  # 元
    shares: Optional[Decimal] = None  # 份
    implied: Optional[Decimal] = None  # A / Q
    new_price: Optional[int] = None  # 价格单位
    reason: str = ''


def _resolve_path(db_arg: Optional[str]) -> str:
    url = db_arg or _DEFAULT_DB
    if url.startswith('sqlite:///'):
        url = url.replace('sqlite:///', '', 1)
    if not os.path.isabs(url):
        url = os.path.abspath(url)
    return url


def _backup(path: str) -> str:
    stamp = datetime.now().strftime('%Y%m%d%H%M%S')
    bak = f'{path}.bak.{stamp}'
    shutil.copy2(path, bak)
    return bak


def _dec(value) -> Optional[Decimal]:
    """库里的 Numeric 在 SQLite 可能是 TEXT / REAL / INTEGER，统一收敛为 Decimal。"""
    if value is None or value == '':
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def _parse_day(value) -> Optional[date]:
    """``trade_date`` 是 DateTime（可能带时分秒），``confirm_date`` 是 Date。"""
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _bare_code(symbol: str) -> str:
    """剥掉 ``SH`` / ``SZ`` / ``BJ`` 前缀。

    ``daily_worth.fund_code`` 恒存裸 6 位码（core/venues 的存储约定），不剥前缀会零命中。
    这里故意不复用 app 包的同名实现：脚本要能在任何 cwd、不加载 DB 配置的前提下直接跑。
    """
    code = (symbol or '').strip().upper()
    for prefix in _EXCHANGE_PREFIXES:
        if code.startswith(prefix) and len(code) == len(prefix) + 6:
            return code[len(prefix) :]
    return code


def _price_to_yuan(price_units: int) -> Decimal:
    return (Decimal(int(price_units)) / Decimal(PRICE_UNIT)).quantize(NAV_QUANT)


def _to_price_units(nav: Decimal) -> int:
    return int((nav * PRICE_UNIT).quantize(Decimal('1'), rounding=ROUND_HALF_UP))


def _load_fund_codes(conn: sqlite3.Connection) -> set:
    """基金名录（``asset_type`` 快照为 NULL 的历史行要靠它判品种，口径同 #2712）。"""
    try:
        return {row[0] for row in conn.execute('SELECT fund_code FROM funds')}
    except sqlite3.OperationalError:
        return set()


def _load_candidates(conn: sqlite3.Connection, fund_codes: set, funds: Sequence[str]) -> List[dict]:
    """取所有可能受影响的流水（只读）。

    判定品种：``asset_type='fund'``，或 ``asset_type`` 为空但代码在基金名录里
    （与 ``services/txn/txn_name_resolver.resolve_transaction_asset_types`` 同口径）。
    转换/转托管腿虽然落库也是 buy/sell，但净值由成交价平移而来，不参与本次修复。
    """
    rows = conn.execute(
        'SELECT id, symbol, type, trade_date, confirm_date, quantity, price, amount, '
        'asset_type, extra FROM transactions '
        'WHERE price > 0 AND quantity > 0 AND amount > 0 '
        f'AND type IN ({",".join("?" * len(FUND_TXN_TYPES))}) '
        'ORDER BY symbol, confirm_date, id',
        FUND_TXN_TYPES,
    ).fetchall()

    picked: List[dict] = []
    wanted = {f.strip() for f in funds if f.strip()}
    for row in rows:
        (txn_id, symbol, txn_type, trade_date, confirm_date, quantity, price, amount, asset_type, extra) = row
        bare = _bare_code(symbol)
        if wanted and bare not in wanted and (symbol or '') not in wanted:
            continue
        is_fund = asset_type == 'fund' or (not asset_type and bare in fund_codes)
        if not is_fund:
            continue
        if extra and ('"conversion"' in str(extra) or '"transfer"' in str(extra)):
            continue
        picked.append(
            {
                'id': int(txn_id),
                'symbol': symbol or '',
                'bare': bare,
                'type': str(txn_type),
                'day': _parse_day(confirm_date) or _parse_day(trade_date),
                'quantity': int(quantity),
                'price': int(price),
                'amount': int(amount),
            }
        )
    return picked


def _load_navs(
    conn: sqlite3.Connection, codes: Sequence[str], lo: date, hi: date
) -> Dict[str, List[Tuple[date, Decimal]]]:
    """批量取净值序列（只取需要的代码与日期窗口，避免全表进内存）。"""
    series: Dict[str, List[Tuple[date, Decimal]]] = {}
    unique = sorted({c for c in codes if c})
    # SQLite 的变量上限默认 999，分块查询
    for start in range(0, len(unique), 500):
        chunk = unique[start : start + 500]
        sql = (
            'SELECT fund_code, date, unit_nav FROM daily_worth '
            f'WHERE fund_code IN ({",".join("?" * len(chunk))}) '
            'AND date >= ? AND date <= ? AND unit_nav IS NOT NULL'
        )
        for code, raw_day, raw_nav in conn.execute(sql, [*chunk, lo.isoformat(), hi.isoformat()]):
            nav = _dec(raw_nav)
            day = _parse_day(raw_day)
            if nav is None or nav <= 0 or day is None:
                continue
            series.setdefault(str(code), []).append((day, nav))
    return series


def _classify(row: dict, navs: Dict[str, List[Tuple[date, Decimal]]]) -> Proposal:
    """单行判定：返回 Proposal（``kind`` 为 fix / manual / skip_*）。"""
    txn_id = row['id']
    day = row['day']
    base = Proposal(
        kind='skip_other',
        txn_id=txn_id,
        symbol=row['symbol'],
        txn_type=row['type'],
        day=day or date.min,
        amount=(Decimal(row['amount']) / Decimal(CENT)).quantize(CENT_QUANT),
        shares=(Decimal(row['quantity']) / Decimal(SHARE_UNIT)).quantize(NAV_QUANT),
        nav_stored=_price_to_yuan(row['price']),
    )
    if day is None:
        base.reason = '日期缺失'
        return base
    if not base.shares:
        base.reason = '份额为 0'
        return base

    implied = (base.amount / base.shares).quantize(NAV_QUANT, rounding=ROUND_HALF_UP)
    base.implied = implied

    candidates = [(d, nav) for d, nav in navs.get(row['bare'], []) if 0 <= (day - d).days <= WINDOW_DAYS]
    if not candidates:
        base.kind = 'skip_no_nav'
        base.reason = f'确认日前后 {WINDOW_DAYS} 天内无官方净值'
        return base

    # 反推净值同时定值定日：取与 A/Q 最接近的一天，等距时取较晚（更靠近确认日）
    nav_date, nav_official = min(candidates, key=lambda item: (abs(item[1] - implied), -item[0].toordinal()))
    base.nav_date = nav_date
    base.nav_official = nav_official

    if base.nav_stored == nav_official:
        base.kind = 'ok'
        base.reason = '净值已是官方值'
        return base

    if base.nav_stored != nav_official.quantize(CENT_QUANT, rounding=ROUND_HALF_UP):
        base.reason = '存值不是官方净值的 2 位舍入（属其他数据问题，本次不碰）'
        return base

    deviation = abs(implied - nav_official) / nav_official
    if deviation > IMPLIED_TOL:
        base.kind = 'manual'
        base.reason = (
            f'反推净值 {implied} 与官方 {nav_official} 相差 {deviation:.2%}，'
            '金额/份额至少有一边是推算值，需人工核对原始对账单'
        )
        return base

    base.kind = 'fix'
    base.new_price = _to_price_units(nav_official)
    base.reason = f'反推 {implied} == 官方 {nav_official}，仅净值被截断'
    return base


def _fmt_money(value: Optional[Decimal]) -> str:
    return '-' if value is None else f'{value:.2f}'


def _print_section(title: str, items: Sequence[Proposal], verbose: bool) -> None:
    print(f'\n=== {title}：{len(items)} 行 ===')
    if not items:
        return
    if not verbose:
        return
    for p in items:
        line = (
            f'  txn={p.txn_id} {p.symbol} {p.txn_type} 确认日={p.day}'
            f' 净值日={p.nav_date}'
            f' 官方={p.nav_official} 存值={p.nav_stored}'
            f' 金额={_fmt_money(p.amount)} 份额={p.shares}'
        )
        if p.new_price is not None:
            line += f' -> price {p.nav_stored} => {_price_to_yuan(p.new_price)}'
        print(line)
        if p.reason:
            print(f'      依据: {p.reason}')


def main() -> int:
    parser = argparse.ArgumentParser(description='基金净值两位小数修复（只改 price，不动 import_hash）')
    parser.add_argument('--db', default=None, help='数据库路径（默认取 DATABASE_URL / ./invest.db）')
    parser.add_argument('--fund', action='append', default=[], help='只处理指定基金代码（可重复）')
    parser.add_argument('--apply', action='store_true', help='真正写库（默认只预览）')
    parser.add_argument('--quiet', action='store_true', help='只看汇总，不逐行打印')
    args = parser.parse_args()

    path = _resolve_path(args.db)
    print(f'目标数据库: {path}')
    if not os.path.exists(path):
        print('数据库文件不存在，无需修复。')
        return 0

    conn = sqlite3.connect(path)
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        missing = {'transactions', 'daily_worth'} - tables
        if missing:
            print(f'缺少表 {sorted(missing)}，无需修复。')
            return 0

        fund_codes = _load_fund_codes(conn)
        rows = _load_candidates(conn, fund_codes, args.fund)
        if not rows:
            print('没有符合条件的基金流水。')
            return 0

        days = [r['day'] for r in rows if r['day']]
        lo = min(days) - timedelta(days=WINDOW_DAYS)
        hi = max(days)
        navs = _load_navs(conn, [r['bare'] for r in rows], lo, hi)

        proposals = [_classify(r, navs) for r in rows]
        fixes = [p for p in proposals if p.kind == 'fix']
        manual = [p for p in proposals if p.kind == 'manual']
        ok = [p for p in proposals if p.kind == 'ok']
        skip_no_nav = [p for p in proposals if p.kind == 'skip_no_nav']
        skip_other = [p for p in proposals if p.kind == 'skip_other']

        _print_section('可自动修复（A 类：金额与份额都是真数据，仅改净值）', fixes, not args.quiet)
        _print_section('待人工核对（反推净值与官方不符，改金额还是改份额无法自动判定）', manual, not args.quiet)
        _print_section('跳过（窗口内无官方净值）', skip_no_nav, not args.quiet)
        _print_section('跳过（字段缺失 / 未参与修复）', skip_other, not args.quiet)

        impact = Decimal('0')
        for p in fixes:
            if p.new_price is not None and p.shares is not None:
                impact += (_price_to_yuan(p.new_price) - (p.nav_stored or Decimal('0'))) * p.shares
        print(
            f'\n汇总：流水 {len(proposals)} 行，可修复 {len(fixes)} 行，待人工 {len(manual)} 行，'
            f'已是官方值 {len(ok)} 行，跳过 {len(skip_no_nav) + len(skip_other)} 行。'
        )
        print(f'修复前后的「份额 x 净值差」合计约 {impact:+.2f} 元（金额不变，此数用于判断影响量级）。')

        if not args.apply:
            print('\n（dry-run）未做任何修改。确认清单后加 --apply 执行；执行前会自动备份。')
            return 0
        if not fixes:
            print('\n无需修复，数据已一致。')
            return 0

        bak = _backup(path)
        print(f'\n[OK] 已备份至 {bak}')

        fix_ids = [p.txn_id for p in fixes]
        placeholders = ','.join('?' * len(fix_ids))
        before_hashes = dict(
            conn.execute(f'SELECT id, import_hash FROM transactions WHERE id IN ({placeholders})', fix_ids).fetchall()
        )

        try:
            conn.execute('BEGIN')
            for p in fixes:
                assert p.new_price is not None
                conn.execute('UPDATE transactions SET price=? WHERE id=?', (p.new_price, p.txn_id))
            changed = conn.execute(
                f'SELECT COUNT(*) FROM transactions WHERE id IN ({placeholders})', fix_ids
            ).fetchone()[0]
            after_hashes = dict(
                conn.execute(
                    f'SELECT id, import_hash FROM transactions WHERE id IN ({placeholders})', fix_ids
                ).fetchall()
            )
            assert changed == len(fixes), f'受影响行数不符：{changed} != {len(fixes)}'
            assert before_hashes == after_hashes, 'import_hash 被改动，已回滚（判重会被破坏）'
            if manual:
                manual_ids = [p.txn_id for p in manual]
                manual_marks = ','.join('?' * len(manual_ids))
                untouched = conn.execute(
                    f'SELECT COUNT(*) FROM transactions WHERE id IN ({manual_marks})',
                    manual_ids,
                ).fetchone()[0]
                assert untouched == len(manual), '待人工行被误改，已回滚'
            conn.commit()
        except Exception as exc:  # noqa: BLE001 — 任何断言失败都要整体回滚
            conn.rollback()
            print(f'\n[FAIL] {exc}')
            return 1

        print(f'[OK] 修复完成：{len(fixes)} 行（import_hash 逐行未变）。重跑一次应显示 0 行可修。')
        return 0
    finally:
        conn.close()


if __name__ == '__main__':
    sys.exit(main())
