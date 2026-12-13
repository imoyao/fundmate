# -*- coding: utf-8 -*-
"""存量流水回填净值溯源：给已被提精度修过的行补 ``extra.nav_basis`` / ``nav_source``。

## 为什么需要这个脚本

``#3565`` 的三件事是分三步落地的，中间断了一环：

1. ``scripts/repair_fund_nav_precision.py``（PR #3566）把存量 **134 行**被截断成 2 位的
   净值改回官方 4 位值 —— 只写 ``transactions.price``；
2. ``#3573`` 让**导入链路**在容差提精度时不丢源列原值：``nav_basis='implied'`` +
   ``nav_source``（被覆盖前的 2 位净值）写进 ``transactions.extra``；
3. 但第 1 步是脚本直改，**没走导入链路**，所以那 134 行 ``extra`` 仍是空的。

结果：用户能看到的只有「现在是 1.5550」，看不到「原来记的是 1.56、为什么改」。
本脚本只补这一列溯源，不碰任何数值。

## 判据：只回填「确实被覆盖过」的行，不猜

``nav_source`` 的语义是**被覆盖前的源列净值**，它只存在于修复前的快照里 ——
现库无论怎么扫都推不出来（现值本身没有「原来是多少」的信息）。因此判据只有一个：

- ``baseline``（修复前备份）里同 ``id`` 的 ``price`` **与现库不同** ⇒ 这行被 PR1 改过；
- 且现值能在 ``daily_worth`` 里按确认日 ± ``WINDOW_DAYS`` 天**精确命中**官方净值
  ⇒ 改的确实是官方值（不满足就说明现值被别的操作动过，列为待人工，不写）；
- 且现 ``extra`` **不含** ``nav_basis`` ⇒ 未回填过（幂等，重跑 0 行）。

刻意**不**用「``price % 100 != 0`` 即 4 位精度」这类现库自证判据：用户手工录入的
真 4 位净值同样没有 ``extra``，把它标成 ``implied`` 等于伪造一段不存在的覆盖历史。

## 不变量（写库前后逐列断言，任一不符整体回滚）

- ``price`` / ``amount`` / ``quantity`` / ``import_hash`` **一个都不动**；
  ``import_hash`` 是源行指纹，动了就破坏重导判重（与 PR1 同一条红线）；
- 非目标行的 ``extra`` 一字不改；
- ``extra`` 只做**合并**：既有键（若有）原样保留，只加 ``nav_basis`` / ``nav_source``；
- 幂等：``--apply`` 后重跑 backfill = 0 行。

## 用法（backend 目录）

    pdm run python scripts/backfill_fund_nav_source.py \\
        --baseline invest.db.bak.20261211120933              # 预览
    pdm run python scripts/backfill_fund_nav_source.py \\
        --baseline invest.db.bak.20261211120933 --apply      # 真正回填

``--baseline`` 必填：它是唯一能证明「原来是多少」的证据，不猜默认路径。
"""

from __future__ import annotations

import argparse
import json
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
#: 源列净值精度（券商/天天基金「确认净值」列只有 2 位），``nav_source`` 按它落库
SOURCE_NAV_QUANT = Decimal('0.01')
#: 净值日回看窗口（自然日）：覆盖 QDII T+2 与春节/国庆长假，与 PR1 脚本同口径
WINDOW_DAYS = 10
#: 与导入链路（services/importer/value_consistency）同一个取值，前端按它展示「估算净值」
NAV_BASIS_IMPLIED = 'implied'
_EXCHANGE_PREFIXES = ('SH', 'SZ', 'BJ')

_DEFAULT_DB = os.getenv('DATABASE_URL', 'sqlite:///./invest.db')

#: 写库后必须逐行不变的列（``import_hash`` 被动了就等于拆掉重导判重）
FROZEN_COLUMNS = ('price', 'amount', 'quantity', 'import_hash', 'symbol', 'type')


@dataclass
class Proposal:
    """一条待回填的流水。``kind`` 决定它进哪个清单、是否会被写库。"""

    kind: str  # backfill / skip_done / skip_unchanged / skip_no_match / skip_no_baseline
    txn_id: int
    symbol: str
    txn_type: str
    nav_now: Optional[Decimal] = None  # 现值（4 位，元）
    nav_old: Optional[Decimal] = None  # 修复前值（2 位，元）= nav_source
    extra: Optional[str] = None  # 现 extra 原文（合并时保留既有键）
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
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _bare_code(symbol: str) -> str:
    """剥掉 ``SH`` / ``SZ`` / ``BJ`` 前缀（``daily_worth.fund_code`` 恒存裸 6 位码）。"""
    code = (symbol or '').strip().upper()
    for prefix in _EXCHANGE_PREFIXES:
        if code.startswith(prefix) and len(code) == len(prefix) + 6:
            return code[len(prefix) :]
    return code


def _price_to_yuan(price_units: int) -> Decimal:
    return (Decimal(int(price_units)) / Decimal(PRICE_UNIT)).quantize(NAV_QUANT)


def _source_nav_text(nav_old: Decimal) -> str:
    """``nav_source`` 文本：按源列 2 位精度规范化。

    导入链路里它来自 ``Decimal(str(源列))``，即 ``'1.56'``；存量旧值是定点 15600，
    除以 10000 得 ``1.5600`` —— 必须 quantize 回 2 位才是同一个字符串形态，
    否则同一份溯源在「新导入」和「回填」两条路上长得不一样。
    """
    return f'{nav_old.quantize(SOURCE_NAV_QUANT, rounding=ROUND_HALF_UP)}'


def _load_baseline(baseline_path: str) -> Dict[int, int]:
    """读修复前的 ``id -> price`` 快照（只读打开，避免误写备份）。"""
    conn = sqlite3.connect(f'file:{baseline_path}?mode=ro', uri=True)
    try:
        return {int(r[0]): int(r[1]) for r in conn.execute('SELECT id, price FROM transactions') if r[1] is not None}
    finally:
        conn.close()


def _load_navs(
    conn: sqlite3.Connection, codes: Sequence[str], lo: date, hi: date
) -> Dict[str, List[Tuple[date, Decimal]]]:
    """批量取官方净值序列（只取需要的代码与日期窗口）。"""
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


def _has_nav_basis(extra: Optional[str]) -> bool:
    if not extra:
        return False
    try:
        data = json.loads(extra)
    except (ValueError, TypeError):
        # 坏 JSON 的既有行不碰：合并时会把原文一起吞掉，风险大于收益
        return True
    return isinstance(data, dict) and bool(data.get('nav_basis'))


def _merge_extra(extra: Optional[str], nav_old: Decimal) -> str:
    """把溯源键合并进既有 ``extra``（既有键优先保留，不覆盖）。"""
    data: dict = {}
    if extra:
        try:
            loaded = json.loads(extra)
        except (ValueError, TypeError):
            loaded = None
        if isinstance(loaded, dict):
            data = loaded
    data['nav_basis'] = NAV_BASIS_IMPLIED
    data['nav_source'] = _source_nav_text(nav_old)
    return json.dumps(data, ensure_ascii=False)


def _build_proposals(conn: sqlite3.Connection, baseline: Dict[int, int], baseline_label: str) -> List[Proposal]:
    """按「baseline 旧值 ≠ 现值」圈范围，再逐行证实与排重。"""
    rows = conn.execute(
        'SELECT id, symbol, type, confirm_date, trade_date, price, extra FROM transactions WHERE price > 0 ORDER BY id'
    ).fetchall()

    proposals: List[Proposal] = []
    for txn_id, symbol, txn_type, confirm_date, trade_date, price, extra in rows:
        txn_id = int(txn_id)
        nav_now = _price_to_yuan(int(price))
        base = Proposal(
            kind='skip_unchanged', txn_id=txn_id, symbol=symbol or '', txn_type=str(txn_type or ''), nav_now=nav_now
        )

        old_price = baseline.get(txn_id)
        if old_price is None:
            base.kind = 'skip_no_baseline'
            base.reason = f'{baseline_label} 中无此 id（修复后新增的行，没有「被覆盖前」的值）'
            proposals.append(base)
            continue
        nav_old = _price_to_yuan(old_price)
        base.nav_old = nav_old
        if old_price == int(price):
            base.kind = 'skip_unchanged'
            base.reason = '现值与修复前一致（未被 PR1 改过）'
            proposals.append(base)
            continue

        base.extra = extra
        if _has_nav_basis(extra):
            base.kind = 'skip_done'
            base.reason = 'extra 已有 nav_basis（已回填，幂等跳过）'
            proposals.append(base)
            continue

        day = _parse_day(confirm_date) or _parse_day(trade_date)
        if day is None:
            base.kind = 'skip_no_match'
            base.reason = '确认日/交易日缺失，无法定位净值日'
            proposals.append(base)
            continue

        base.kind = 'backfill'
        proposals.append(base)

    # 第二段：证实现值确实是官方值（反查 daily_worth，避免把「后来又被手改过」的行标错）
    pending = [p for p in proposals if p.kind == 'backfill']
    if pending:
        days = []
        for p in pending:
            row = conn.execute('SELECT confirm_date, trade_date FROM transactions WHERE id=?', (p.txn_id,)).fetchone()
            day = _parse_day(row[0]) or _parse_day(row[1])
            if day:
                days.append(day)
        lo = min(days) - timedelta(days=WINDOW_DAYS)
        hi = max(days) + timedelta(days=WINDOW_DAYS)
        navs = _load_navs(conn, [_bare_code(p.symbol) for p in pending], lo, hi)

        for p in pending:
            row = conn.execute('SELECT confirm_date, trade_date FROM transactions WHERE id=?', (p.txn_id,)).fetchone()
            day = _parse_day(row[0]) or _parse_day(row[1])
            series = navs.get(_bare_code(p.symbol), [])
            hits = [nav for d, nav in series if day and 0 <= (day - d).days <= WINDOW_DAYS and nav == p.nav_now]
            if not hits:
                p.kind = 'skip_no_match'
                p.reason = f'现值 {p.nav_now} 在确认日 ± {WINDOW_DAYS} 天的官方净值里找不到，疑似被别的操作改过'
    return proposals


def _fmt(nav: Optional[Decimal]) -> str:
    return '-' if nav is None else f'{nav}'


def _print_section(title: str, items: Sequence[Proposal], verbose: bool) -> None:
    print(f'\n=== {title}：{len(items)} 行 ===')
    if not items or not verbose:
        return
    for p in items:
        line = f'  txn={p.txn_id} {p.symbol} {p.txn_type} 现值={_fmt(p.nav_now)}'
        if p.nav_old is not None:
            line += f' 修复前={_fmt(p.nav_old)}'
        print(line)
        if p.reason:
            print(f'      依据: {p.reason}')


def main() -> int:
    parser = argparse.ArgumentParser(description='存量流水回填净值溯源（只写 extra，不动数值）')
    parser.add_argument('--db', default=None, help='数据库路径（默认取 DATABASE_URL / ./invest.db）')
    parser.add_argument('--baseline', required=True, help='修复前备份库路径（唯一能证明「原来是多少」的证据）')
    parser.add_argument('--apply', action='store_true', help='真正写库（默认只预览）')
    parser.add_argument('--quiet', action='store_true', help='只看汇总，不逐行打印')
    args = parser.parse_args()

    path = _resolve_path(args.db)
    baseline_path = os.path.abspath(args.baseline)
    print(f'目标数据库: {path}')
    print(f'修复前快照: {baseline_path}')
    if not os.path.exists(path):
        print('数据库文件不存在，无需回填。')
        return 0
    if not os.path.exists(baseline_path):
        print(f'[FAIL] 找不到修复前快照 {baseline_path}；没有它无法证明「被覆盖前的净值」。')
        return 2

    baseline = _load_baseline(baseline_path)
    if not baseline:
        print('[FAIL] 修复前快照里没有流水，无法回填。')
        return 2

    conn = sqlite3.connect(path)
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        missing = {'transactions', 'daily_worth'} - tables
        if missing:
            print(f'缺少表 {sorted(missing)}，无需回填。')
            return 0

        proposals = _build_proposals(conn, baseline, os.path.basename(baseline_path))
        todo = [p for p in proposals if p.kind == 'backfill']
        done = [p for p in proposals if p.kind == 'skip_done']
        no_match = [p for p in proposals if p.kind == 'skip_no_match']
        unchanged = [p for p in proposals if p.kind in ('skip_unchanged', 'skip_no_baseline')]

        _print_section('待回填（修复前值与现值不同，且现值已证实为官方净值）', todo, not args.quiet)
        _print_section('待人工（现值对不上官方净值，可能被别的操作改过）', no_match, not args.quiet)
        _print_section('已回填（幂等跳过）', done, not args.quiet)

        print(
            f'\n汇总：流水 {len(proposals)} 行，待回填 {len(todo)} 行，已回填 {len(done)} 行，'
            f'待人工 {len(no_match)} 行，未受影响 {len(unchanged)} 行。'
        )

        if not args.apply:
            print('\n（dry-run）未做任何修改。确认清单后加 --apply 执行；执行前会自动备份。')
            return 0
        if not todo:
            print('\n无需回填，溯源已齐。')
            return 0

        bak = _backup(path)
        print(f'\n[OK] 已备份至 {bak}')

        cols = ', '.join(FROZEN_COLUMNS)
        ids = [p.txn_id for p in todo]
        placeholders = ','.join('?' * len(ids))
        before = {r[0]: tuple(r[1:]) for r in conn.execute(f'SELECT id, {cols} FROM transactions')}
        before_others_extra = {
            r[0]: r[1]
            for r in conn.execute(
                f'SELECT id, extra FROM transactions WHERE id NOT IN ({placeholders})', ids
            ).fetchall()
        }

        try:
            conn.execute('BEGIN')
            for p in todo:
                assert p.nav_old is not None
                conn.execute('UPDATE transactions SET extra=? WHERE id=?', (_merge_extra(p.extra, p.nav_old), p.txn_id))

            after = {r[0]: tuple(r[1:]) for r in conn.execute(f'SELECT id, {cols} FROM transactions')}
            assert before == after, '冻结列被改动，已回滚（price/金额/份额/import_hash 一律不动）'
            after_others_extra = {
                r[0]: r[1]
                for r in conn.execute(
                    f'SELECT id, extra FROM transactions WHERE id NOT IN ({placeholders})', ids
                ).fetchall()
            }
            assert before_others_extra == after_others_extra, '非目标行的 extra 被改动，已回滚'

            touched = 0
            for txn_id, extra in conn.execute(
                f'SELECT id, extra FROM transactions WHERE id IN ({placeholders})', ids
            ).fetchall():
                data = json.loads(extra or '{}')
                assert data.get('nav_basis') == NAV_BASIS_IMPLIED, f'txn={txn_id} nav_basis 未落库'
                assert data.get('nav_source'), f'txn={txn_id} nav_source 为空'
                touched += 1
            assert touched == len(todo), f'回填行数不符：{touched} != {len(todo)}'
            conn.commit()
        except Exception as exc:  # noqa: BLE001 — 任何断言失败都要整体回滚
            conn.rollback()
            print(f'\n[FAIL] {exc}')
            return 1

        print(f'[OK] 回填完成：{len(todo)} 行（数值列与 import_hash 逐行未变）。重跑一次应显示 0 行待回填。')
        return 0
    finally:
        conn.close()


if __name__ == '__main__':
    sys.exit(main())
