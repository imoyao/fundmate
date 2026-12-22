# -*- coding: utf-8 -*-
"""存量 `daily_worth.acc_nav` 修复：把异常行逐行对源核准后改回官方累计净值。

## 为什么需要这个脚本

`FundService._persist_navs` 在 2026-12-22（D185）之前落库时写 ``acc_nav = unit_nav``
（两列恒等），而它只拿得到单位净值——等于**编一个累计净值**。分红过的基金因此把分红
算成没发生：``NavService.get_navs_at_or_before`` 明确「区间涨跌幅优先取 acc_nav」，
拿等于 unit 的值去算等于把累计涨幅系统性算低（本机 006717：unit 1.3318 / acc 1.3818）。

新代码已不再编数，但**已经写坏的行还在库里**，本脚本负责把它们改回来。
#3964 扩展了第二类异常：``acc_nav < unit_nav - 0.005``（累计净值反而低于单位净值）。

## 判据：先本地圈定，再逐行对源核准（两道，缺一不写）

第一道（本地，零网络），两条互补口径：
1. **累计净值 = 单位净值 + 累计分红，差额单调不减**，所以「某只基金第一次出现
   `acc - unit >= 0.005` 的日期」之后，任何 ``unit == acc`` 的行都不成立。
   - 0.005 是滤掉「两位小数截断」这类噪声（实测 165517 的 1.05 / 1.049 就是这种）；
   - 只认 ``unit > 0 且 acc > 0``：实测 002863 有一行 ``acc = 0``（脏数据），拿它当
     「首次分红」会把之后 2000 行全判可疑。
2. ``acc_nav < unit_nav - 0.005``（#3964）：必须显式 ``CAST(... AS REAL)``，因为真实库
   两列是 TEXT，直接比较会退化成字符串序，把 110011 这类正常行误圈进来。
   允许 ``acc <= 0`` 入圈，交第二道定性（002863 2016-12-23 的 ``acc = 0`` 即源侧空值）。

第二道（对源核准）：按代码取一次全量历史（东财 pingzhongdata，一次请求/只），逐行比对——
- 源里的单位净值与本地不一致 ⇒ 不是「acc 被顶替」这么简单，进 ``unit_conflict``，**不写**；
- 源里的累计净值与本地一致 ⇒ 本地本来是对的（第一道误报），进 ``unchanged``，**不写**；
- **源里的累计净值也低于单位净值** ⇒ 进 ``source_below_unit``，**不写**：
  2026-12-23 真机核查（#3964）表明这不是写者错列/错位，而是源侧口径：2026-05-30
  的批量回填（13 只 × 153 行，2025-10-13 起）与 2026-12-14 的 163406 均逐行抄自
  东财 ``Data_ACWorthTrend``（LJJZ）；东财官方页面 000264 也显示「单位 0.8920 /
  累计 0.7800」，份额折算 / 分级基金期间 LJJZ 本就低于 DWJZ。按 #3964 边界
  「不做按差额公式推算 acc，只接受权威序列」，此类行不得编数改写。
- 只有「单位净值一致、累计净值不同、且权威累计净值不低于权威单位净值」才写，且**只写 acc_nav**。

## 不变量（写库前后逐项断言，任一不符整体回滚）

- ``unit_nav`` 一个都不动（UPDATE 里带 ``unit_nav = ?`` 作为条件，rowcount 必须为 1）；
- 只增改 ``acc_nav``，不删行、不插行、不碰 ``fund_code`` / ``date``；
- 幂等：``--apply`` 后重跑 = 0 条待改。

## 范围：默认只修用户触达的基金

``positions ∪ watchlist`` 里的代码（裸码归一后再比）。``--all`` 才扩到全库——数据策略
（`docs/spec/data-strategy.md`）里「按需存、不为全市场堆砌」同样适用于修数：
没被触达的基金，修了也没人看，却要付外部请求的代价。

## 用法（backend 目录）

    # 预览（默认 dry-run，不写库；会联网取权威序列）
    pdm run python scripts/backfill_acc_nav.py

    # 预览但不联网（用上次 --authority-out 存下的权威序列）
    pdm run python scripts/backfill_acc_nav.py --authority-json acc_authority.json

    # 真正修数（先整库备份，再逐行写，写后逐项校验）
    pdm run python scripts/backfill_acc_nav.py --apply

``--apply`` 会自动把库复制成 ``invest.db.bak.acc_nav.<时间戳>`` 并打印路径；
``--authority-out`` 可把本次取到的权威序列存成 JSON，供离线与测试复用。
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sqlite3
import sys
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Dict, Iterable, List, Optional, Tuple

#: 直接 `python scripts/backfill_acc_nav.py` 时 sys.path[0] 是 scripts/，`import app` 会失败；
#: 显式把 backend 根加进来（cwd=backend 的用法因此不依赖 PYTHONPATH）。
_BACKEND_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _BACKEND_ROOT not in sys.path:
    sys.path.insert(0, _BACKEND_ROOT)

#: 「累计净值比单位净值高多少」才算「真的分过红」：0.005 元滤掉两位小数截断噪声
DIVIDEND_EPSILON = 0.005
#: 净值比对精度：库里是 6 位小数，源是 4 位，按 4 位对齐
NAV_DIGITS = 4
#: 默认库路径（与 backend 其它脚本一致：cwd = backend）
DEFAULT_DB = 'invest.db'

#: 结果分类（同时是输出清单的键）
BACKFILL = 'backfill'
UNCHANGED = 'unchanged'
UNIT_CONFLICT = 'unit_conflict'
NO_SOURCE = 'no_source'
NO_ACC = 'no_acc'
SOURCE_BELOW_UNIT = 'source_below_unit'


@dataclass
class Proposal:
    fund_code: str
    day: str
    unit_nav: float
    acc_now: float
    acc_src: Optional[float]
    kind: str
    note: str = ''


@dataclass
class Report:
    scanned_codes: List[str] = field(default_factory=list)
    proposals: List[Proposal] = field(default_factory=list)
    authority_source: str = 'remote'

    def by_kind(self, kind: str) -> List[Proposal]:
        return [p for p in self.proposals if p.kind == kind]


# ──────────────────────────────────────────────
# 第一道：本地圈定
# ──────────────────────────────────────────────


def _norm_code(symbol: Optional[str]) -> str:
    text = (symbol or '').strip().upper()
    for prefix in ('SH', 'SZ', 'BJ'):
        if text.startswith(prefix):
            return text[len(prefix) :]
    return text


def touched_codes(conn: sqlite3.Connection) -> set[str]:
    """用户触达过的基金代码（持仓 ∪ 自选，裸码归一）。"""
    codes: set[str] = set()
    for table in ('positions', 'watchlist'):
        try:
            rows = conn.execute(f'select distinct symbol from {table} where symbol is not null').fetchall()
        except sqlite3.OperationalError:  # 表不存在（精简库）→ 当没有触达
            continue
        codes.update(_norm_code(row[0]) for row in rows if row[0])
    codes.discard('')
    return codes


_SUSPECT_SQL = """
with dividend as (
    select fund_code, min(date) as first_dividend
    from daily_worth
    where unit_nav is not null and acc_nav is not null
      and unit_nav > 0 and acc_nav > 0
      and (acc_nav - unit_nav) >= ?
    group by fund_code
)
select w.fund_code, w.date, w.unit_nav, w.acc_nav
from daily_worth w
join dividend d on d.fund_code = w.fund_code
where w.unit_nav is not null and w.acc_nav is not null
  and w.unit_nav = w.acc_nav
  and w.date > d.first_dividend
order by w.fund_code, w.date
"""

#: #3964：累计净值低于单位净值。真实库两列是 TEXT，必须 CAST 成数值再比。
_BELOW_UNIT_SQL = """
select fund_code, date, unit_nav, acc_nav
from daily_worth
where unit_nav is not null and acc_nav is not null
  and cast(unit_nav as real) > 0
  and cast(acc_nav as real) < cast(unit_nav as real) - ?
"""


def find_suspects(conn: sqlite3.Connection, codes: Optional[set[str]] = None) -> List[Tuple[str, str, float, float]]:
    """第一道判据：分红后仍 ``unit == acc`` 的行，以及 ``acc < unit - 0.005`` 的行。

    `codes` 给定时只返回这些代码（触达池）；None = 全库。
    """
    rows = conn.execute(_SUSPECT_SQL, (DIVIDEND_EPSILON,)).fetchall()
    rows.extend(conn.execute(_BELOW_UNIT_SQL, (DIVIDEND_EPSILON,)).fetchall())
    seen = set()
    out: List[Tuple[str, str, float, float]] = []
    for code, day, unit, acc in rows:
        key = (code, str(day)[:10])
        if key in seen:
            continue
        seen.add(key)
        if codes is not None and code not in codes:
            continue
        out.append((code, key[1], float(unit), float(acc)))
    out.sort(key=lambda item: (item[0], item[1]))
    return out


# ──────────────────────────────────────────────
# 第二道：权威序列
# ──────────────────────────────────────────────


def _round4(value: Optional[float]) -> Optional[float]:
    if value is None:
        return None
    return round(float(value), NAV_DIGITS)


def authority_from_remote(code: str) -> List[dict]:
    """按代码取一次全量历史（东财 pingzhongdata），返回 ``[{date, unit_nav, acc_nav}]``。"""
    from app.services.adapters.xalpha_adapter import XalphaAdapter

    records = XalphaAdapter().fetch_fund_nav(code) or []
    out: List[dict] = []
    for row in records:
        day = row.get('date')
        if isinstance(day, datetime):
            day = day.date()
        if isinstance(day, date):
            day = day.isoformat()
        if not day:
            continue
        out.append({'date': str(day)[:10], 'unit_nav': row.get('unit_nav'), 'acc_nav': row.get('acc_nav')})
    return out


def load_authority_file(path: str) -> Dict[str, List[dict]]:
    with open(path, encoding='utf-8') as fh:
        raw = json.load(fh)
    if not isinstance(raw, dict):
        raise SystemExit(
            f'--authority-json 格式错误：顶层应为 {{code: [{{date,unit_nav,acc_nav}}]}}，实际 {type(raw).__name__}'
        )
    return raw


def build_authority(
    codes: Iterable[str], authority_json: Optional[str], authority_out: Optional[str]
) -> Tuple[Dict[str, List[dict]], str]:
    """取每只代码的权威净值序列；返回 `(authority, source_label)`。"""
    codes = list(dict.fromkeys(codes))
    if authority_json:
        data = load_authority_file(authority_json)
        return {code: data.get(code, []) for code in codes}, f'file:{authority_json}'

    authority: Dict[str, List[dict]] = {}
    for code in codes:
        try:
            authority[code] = authority_from_remote(code)
        except Exception as e:  # 单只失败只影响它自己；脚本继续给其它代码出结论
            print(f'  [warn] {code} 取权威序列失败：{e}', file=sys.stderr)
            authority[code] = []
    if authority_out:
        with open(authority_out, 'w', encoding='utf-8') as fh:
            json.dump(authority, fh, ensure_ascii=False, indent=1)
        print(f'权威序列已存：{authority_out}')
    return authority, 'remote'


# ──────────────────────────────────────────────
# 决策
# ──────────────────────────────────────────────


def decide(suspects: List[Tuple[str, str, float, float]], authority: Dict[str, List[dict]]) -> List[Proposal]:
    """逐行对源核准，产出分类清单（只有 `backfill` 会被写库）。"""
    index: Dict[str, Dict[str, Tuple[Optional[float], Optional[float]]]] = {}
    for code, series in authority.items():
        index[code] = {
            row['date']: (_round4(row.get('unit_nav')), _round4(row.get('acc_nav')))
            for row in series
            if row.get('date')
        }

    out: List[Proposal] = []
    for code, day, unit, acc in suspects:
        src = index.get(code, {}).get(day)
        if src is None:
            out.append(Proposal(code, day, unit, acc, None, NO_SOURCE, '源里没有这一天的净值（停更 / 非净值日）'))
            continue
        src_unit, src_acc = src
        if src_unit is None:
            out.append(Proposal(code, day, unit, acc, src_acc, NO_SOURCE, '源里这一天没有单位净值'))
            continue
        if _round4(unit) != src_unit:
            out.append(
                Proposal(
                    code,
                    day,
                    unit,
                    acc,
                    src_acc,
                    UNIT_CONFLICT,
                    f'单位净值本地 {_round4(unit)} ≠ 源 {src_unit}：不是 acc 被顶替这么简单，人工看',
                )
            )
            continue
        if src_acc is None:
            out.append(Proposal(code, day, unit, acc, None, NO_ACC, '源里没有累计净值（货基 / 源侧空值）'))
            continue
        if src_acc < src_unit - DIVIDEND_EPSILON:
            out.append(
                Proposal(
                    code,
                    day,
                    unit,
                    acc,
                    src_acc,
                    SOURCE_BELOW_UNIT,
                    '权威序列累计净值也低于单位净值（份额折算/分级口径）：源语义，不写',
                )
            )
            continue
        if src_acc == _round4(acc):
            out.append(Proposal(code, day, unit, acc, src_acc, UNCHANGED, '本地 acc 本来就是对的（第一道误报）'))
            continue
        reason = 'acc < unit：按权威序列改回' if acc < unit - DIVIDEND_EPSILON else 'acc 被写成 unit：按源改回'
        out.append(Proposal(code, day, unit, acc, src_acc, BACKFILL, reason))
    return out


# ──────────────────────────────────────────────
# 写库
# ──────────────────────────────────────────────


def _backup_db(db_path: str) -> str:
    stamp = datetime.now().strftime('%Y%m%d%H%M%S')
    backup = os.path.abspath(f'{db_path}.bak.acc_nav.{stamp}')
    shutil.copy2(db_path, backup)
    return backup


def apply_proposals(conn: sqlite3.Connection, proposals: List[Proposal]) -> int:
    """只改 `acc_nav`；`unit_nav` 作为 WHERE 条件参与，写后逐行复核。"""
    changed = 0
    for item in proposals:
        if item.kind != BACKFILL or item.acc_src is None:
            continue
        # 真实库两列是 TEXT（'0' vs 0.0 字符串不等），条件必须 CAST 成数值比对；
        # 同时把 unit_nav / acc_now 钉在 WHERE 上，防止并发改动被静默覆盖。
        cur = conn.execute(
            'update daily_worth set acc_nav = ? where fund_code = ? and date = ? '
            'and cast(unit_nav as real) = ? and cast(acc_nav as real) = ?',
            (item.acc_src, item.fund_code, item.day, item.unit_nav, item.acc_now),
        )
        if cur.rowcount != 1:
            raise SystemExit(
                f'写库失败：{item.fund_code} {item.day} 命中 {cur.rowcount} 行（期望 1）；已回滚，请人工核对'
            )
        changed += 1
    conn.commit()
    return changed


def verify(conn: sqlite3.Connection, proposals: List[Proposal]) -> List[str]:
    """写后复核：unit 未动、acc 等于源。返回问题清单（空 = 通过）。"""
    problems: List[str] = []
    for item in proposals:
        if item.kind != BACKFILL:
            continue
        row = conn.execute(
            'select unit_nav, acc_nav from daily_worth where fund_code = ? and date = ?',
            (item.fund_code, item.day),
        ).fetchone()
        if row is None:
            problems.append(f'{item.fund_code} {item.day} 行消失了')
            continue
        if _round4(row[0]) != _round4(item.unit_nav):
            problems.append(f'{item.fund_code} {item.day} unit_nav 被改了：{row[0]}')
        if _round4(row[1]) != item.acc_src:
            problems.append(f'{item.fund_code} {item.day} acc_nav 未写成 {item.acc_src}，实际 {row[1]}')
    return problems


# ──────────────────────────────────────────────
# CLI
# ──────────────────────────────────────────────


def _print_report(report: Report, dry_run: bool) -> None:
    counts = {
        kind: len(report.by_kind(kind))
        for kind in (BACKFILL, UNCHANGED, UNIT_CONFLICT, NO_SOURCE, NO_ACC, SOURCE_BELOW_UNIT)
    }
    scope = '全库' if report.scanned_codes == ['*'] else f'触达池（{len(report.scanned_codes)} 只）'
    print(f'范围：{scope}  权威来源：{report.authority_source}')
    print(
        '结论：待修 {backfill} 行 | 本地本来就对 {unchanged} | 单位净值冲突 {unit_conflict} | '
        '源缺该日 {no_source} | 源无累计净值 {no_acc} | 源累计低于单位 {source_below_unit}'.format(**counts)
    )
    for kind in (BACKFILL, UNIT_CONFLICT, NO_SOURCE, NO_ACC, SOURCE_BELOW_UNIT):
        items = report.by_kind(kind)
        if not items:
            continue
        print(f'\n[{kind}] {len(items)} 行（前 10）：')
        for item in items[:10]:
            print(
                f'  {item.fund_code} {item.day}  unit={item.unit_nav}  acc={item.acc_now}'
                f' -> {item.acc_src}  {item.note}'
            )
    if report.by_kind(UNCHANGED):
        print(f'\n[unchanged] {len(report.by_kind(UNCHANGED))} 行：本地 acc 与源一致，不写（第一道误报）')
    print('\n（dry-run，未写库）' if dry_run else '')


def run(args: argparse.Namespace) -> int:
    if not os.path.exists(args.db):
        raise SystemExit(f'库文件不存在：{args.db}')
    conn = sqlite3.connect(args.db)
    try:
        touched = touched_codes(conn)
        scope_codes = None if args.all else touched
        suspects = find_suspects(conn, scope_codes)
        report = Report(scanned_codes=['*'] if args.all else sorted(touched))

        if not suspects:
            report.authority_source = 'n/a'
            _print_report(report, dry_run=not args.apply)
            return 0

        codes = sorted({code for code, *_ in suspects})
        authority, source = build_authority(codes, args.authority_json, args.authority_out)
        report.authority_source = source
        report.proposals = decide(suspects, authority)

        if not args.apply:
            _print_report(report, dry_run=True)
            return 0

        to_write = report.by_kind(BACKFILL)
        _print_report(report, dry_run=False)
        if not to_write:
            print('没有需要写的行，未动库。')
            return 0

        backup = _backup_db(args.db)
        print(f'已备份：{backup}')
        changed = apply_proposals(conn, to_write)
        problems = verify(conn, to_write)
        print(f'已写入 {changed} 行（只改 acc_nav）。')
        if problems:
            print('复核失败，请用上面的备份回滚：', file=sys.stderr)
            for line in problems[:20]:
                print('  ' + line, file=sys.stderr)
            return 1
        print('复核通过：unit_nav 未动，acc_nav 与权威序列一致。重跑本脚本应报「待修 0 行」。')
        return 0
    finally:
        conn.close()


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description='按权威序列核准并修复存量异常 acc_nav（等于/低于单位净值）')
    parser.add_argument('--db', default=DEFAULT_DB, help=f'SQLite 库路径（默认 {DEFAULT_DB}，cwd=backend）')
    parser.add_argument('--apply', action='store_true', help='真正写库（默认 dry-run；写前自动整库备份）')
    parser.add_argument('--all', action='store_true', help='扩到全库（默认只修 positions ∪ watchlist 触达的基金）')
    parser.add_argument('--authority-json', default=None, help='离线权威序列 JSON（{code: [{date,unit_nav,acc_nav}]}）')
    parser.add_argument('--authority-out', default=None, help='把本次取到的权威序列写到该 JSON（供离线复跑）')
    return run(parser.parse_args(argv))


if __name__ == '__main__':
    sys.exit(main())
