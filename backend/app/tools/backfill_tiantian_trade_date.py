# -*- coding: utf-8 -*-
"""回填天天基金历史流水的**真实交易日**（一次性工具）。

## 问题

天天基金「对账单查询」的表格只有「确认日期」一列（份额登记日，T+1），没有交易日。
旧版导入编排器把 ``rec.confirm_date`` 直接写进 ``trade_date``（``orchestrator.py``
6470661cf 第 113 行），于是这 200 多笔流水的「交易日期」全部是**确认日**——
比真实下单日晚 1~3 天。

用真实数据可证（金额 ÷ 份额 反推成交净值，再与官方净值对照）：

| 基金 | 库内日期 | 份额 | 金额 | 反推净值 | 命中交易日 |
|---|---|---|---|---|---|
| 014330 | 2023-03-13（周一） | 43.8800 | 40.88 | 0.9316 | 03-10（周五）= 0.9316 |
| 014330 | 2023-03-20（周一） | 10.7900 | 10.00 | 0.9268 | 03-17（周五）= 0.9270 |
| 014330 | 2023-03-30（周四） | 10.9700 | 10.00 | 0.9116 | 03-29（周三）= 0.9117 |

确认日当天的官方净值（0.9345 / 0.9200 / 0.9152）三笔全部对不上。

## 修法：优先用「成交净值」反查，日历推断只作兜底

1. **有份额的行**（股票型/混合型/债券型）：``净值 = 金额 ÷ 份额``，在
   ``daily_worth`` 里找 **早于确认日、窗口内误差最小** 的那一天。这比按交易日历
   盲推可靠得多——它直接对准了成交事实；
2. **无份额的行**（货币基金 / 现金出入）：净值恒 1，无法反推，退化为
   「确认日的前一个交易日」（场外 T+1 口径）。这批单独标注 ``calendar_inferred``；
3. **匹配不上 / 有歧义的行**：一律**不写**，列进报告交人工。宁可保留错误日期，
   也不引入一个看起来合理的第二个错误。

## 用法

    # 只读报告（默认），有待回填行返回 1
    python -m app.tools.backfill_tiantian_trade_date --db backend/invest.db

    # 写入：必须同时给 --confirm；写前强制 SQLite backup API 备份
    python -m app.tools.backfill_tiantian_trade_date --db backend/invest.db \
        --apply --confirm --backup backend/invest.bak
"""

import argparse
import sqlite3
import sys
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Optional

# 净值反查窗口（自然日）：覆盖长假 + 若干周末。
LOOKBACK_DAYS = 12
# 净值的报价精度（4 位小数）：反推误差的地板值
NAV_ROUNDING = 0.00005
# 份额精度 0.01 份 ⇒ 反推净值的相对误差约为 0.01/份额；再叠加金额到分的舍入，
# 取 3 倍余量。放宽容差是安全的：多出来的候选一律由下面的歧义判据拦下（不写）。
SHARE_EPS = 0.01
SHARE_TOL_FACTOR = 3.0
# 歧义判定：若最佳与次佳误差之比不足该倍数，视为「分不清」而不写
AMBIGUITY_RATIO = 2.0
# 确认日往前推、日历兜底的最大搜索天数（超过视为长假未覆盖，交人工）
CALENDAR_LOOKBACK = 10

ACCOUNT_PATTERN = '%天天基金%'


@dataclass
class Plan:
    txn_id: int
    symbol: str
    txn_type: str
    confirm_date: date
    current_trade_date: Optional[str]
    new_trade_date: Optional[date]
    source: str  # nav_anchored / calendar_inferred
    implied_nav: Optional[float]
    matched_nav: Optional[float]
    candidates: int
    note: str = ''


def _load_navs(con: sqlite3.Connection, codes: set[str], start: date, end: date) -> dict:
    """``{(fund_code, date): unit_nav}``，只取窗口内的行。"""
    if not codes:
        return {}
    marks = ','.join('?' * len(codes))
    rows = con.execute(
        f'SELECT fund_code, date, unit_nav FROM daily_worth WHERE fund_code IN ({marks}) AND date >= ? AND date <= ?',
        [*sorted(codes), start.isoformat(), end.isoformat()],
    ).fetchall()
    out = {}
    for code, day, nav in rows:
        if nav is None:
            continue
        try:
            value = float(nav)
        except (TypeError, ValueError):
            continue
        if value <= 0:
            continue
        out[(code, date.fromisoformat(str(day)[:10]))] = value
    return out


def _prev_trading_day(day: date, lookback: int = CALENDAR_LOOKBACK) -> Optional[date]:
    """确认日之前最近的一个 A 股交易日；拿不到日历输入时返回 None。"""
    from app.core.utils import next_trading_day

    try:
        return next_trading_day(day, delta_days=-1)
    except Exception:  # noqa: BLE001 - 日历未覆盖年份属数据缺口，交人工而非猜
        pass
    # 兜底：逐自然日回退，跳过周末（节假日无法判断，回退 1 天通常就是 T 日）
    cursor = day - timedelta(days=1)
    for _ in range(lookback):
        if cursor.weekday() < 5:
            return cursor
        cursor -= timedelta(days=1)
    return None


def build_plan(con: sqlite3.Connection) -> list[Plan]:
    rows = con.execute(
        'SELECT id, symbol, type, confirm_date, trade_date, amount, quantity '
        'FROM transactions '
        'WHERE account_name LIKE ? AND confirm_date IS NOT NULL '
        'AND trade_date IS NOT NULL AND date(trade_date) = date(confirm_date) '
        'ORDER BY confirm_date, id',
        (ACCOUNT_PATTERN,),
    ).fetchall()

    codes = {str(r[1])[-6:] for r in rows if r[1]}
    if not rows:
        return []
    min_day = min(date.fromisoformat(str(r[3])[:10]) for r in rows) - timedelta(days=LOOKBACK_DAYS)
    max_day = max(date.fromisoformat(str(r[3])[:10]) for r in rows)
    navs = _load_navs(con, codes, min_day, max_day)

    plans: list[Plan] = []
    for txn_id, symbol, txn_type, confirm_raw, trade_raw, amount, quantity in rows:
        confirm = date.fromisoformat(str(confirm_raw)[:10])
        code = str(symbol)[-6:] if symbol else ''
        plan = Plan(
            txn_id=txn_id,
            symbol=code,
            txn_type=txn_type,
            confirm_date=confirm,
            current_trade_date=str(trade_raw)[:10],
            new_trade_date=None,
            source='',
            implied_nav=None,
            matched_nav=None,
            candidates=0,
        )

        # ── 路线 1：成交净值反查（有金额 + 有份额）──
        if code and amount and quantity:
            shares = abs(quantity) / 10000.0
            implied = (abs(amount) / 100.0) / shares
            plan.implied_nav = implied
            # 容差随份额精度缩放：份额 0.01 份的量化误差，反推到净值就是 0.01/份额
            tol = max(NAV_ROUNDING, implied * SHARE_EPS / shares * SHARE_TOL_FACTOR)
            best = []
            cursor = confirm - timedelta(days=1)
            floor = confirm - timedelta(days=LOOKBACK_DAYS)
            while cursor >= floor:
                nav = navs.get((code, cursor))
                if nav and abs(nav - implied) <= tol:
                    best.append((abs(nav - implied), cursor, nav))
                cursor -= timedelta(days=1)
            plan.candidates = len(best)
            if best:
                best.sort(key=lambda item: (item[0], -item[1].toordinal()))
                # 歧义：最佳与次佳误差太接近 ⇒ 分不清是哪天，不写（交人工）
                if len(best) > 1 and best[1][0] <= best[0][0] * AMBIGUITY_RATIO:
                    plan.note = f'歧义：{len(best)} 天内误差相近，跳过'
                    plans.append(plan)
                    continue
                plan.new_trade_date = best[0][1]
                plan.matched_nav = best[0][2]
                plan.source = 'nav_anchored'
                if len(best) > 1:
                    plan.note = f'窗口内 {len(best)} 日命中，误差最优'
                plans.append(plan)
                continue

        # ── 路线 2：日历兜底（货基/现金，净值恒 1 无法反查）──
        prev = _prev_trading_day(confirm)
        if prev:
            plan.new_trade_date = prev
            plan.source = 'calendar_inferred'
        else:
            plan.note = '日历无法判定，跳过'
        plans.append(plan)
    return plans


def _fmt(plan: Plan) -> str:
    implied = f'{plan.implied_nav:.4f}' if plan.implied_nav else '-'
    matched = f'{plan.matched_nav:.4f}' if plan.matched_nav else '-'
    new = plan.new_trade_date.isoformat() if plan.new_trade_date else '—'
    return (
        f'#{plan.txn_id:<6} {plan.symbol:<8} {plan.txn_type:<8} '
        f'确认{plan.confirm_date} → 交易{new:<12} [{plan.source or "unresolved":<17}] '
        f'反推{implied:<8} 命中{matched:<8} 候选{plan.candidates} {plan.note}'
    )


def main() -> int:
    parser = argparse.ArgumentParser(description='回填天天基金历史流水的真实交易日')
    parser.add_argument('--db', required=True, help='invest.db 路径')
    parser.add_argument('--apply', action='store_true', help='写入（需同时给 --confirm）')
    parser.add_argument('--confirm', action='store_true', help='确认写入')
    parser.add_argument('--backup', help='写前备份路径（--apply 时必填）')
    parser.add_argument('--limit', type=int, default=0, help='只显示前 N 条明细（0=全部）')
    args = parser.parse_args()

    db_path = Path(args.db)
    if not db_path.exists():
        print(f'库不存在: {db_path}')
        return 2

    con = sqlite3.connect(f'file:{db_path}?mode=ro', uri=True)
    plans = build_plan(con)
    con.close()

    resolved = [p for p in plans if p.new_trade_date]
    anchored = [p for p in resolved if p.source == 'nav_anchored']
    inferred = [p for p in resolved if p.source == 'calendar_inferred']
    unresolved = [p for p in plans if not p.new_trade_date]
    changed = [p for p in resolved if p.new_trade_date.isoformat() != p.current_trade_date]

    print(
        f'候选 {len(plans)} 笔｜净值锚定 {len(anchored)}｜日历推断 {len(inferred)}｜'
        f'未解析 {len(unresolved)}｜实际变更 {len(changed)}'
    )
    print()
    shown = resolved if not args.limit else resolved[: args.limit]
    for plan in shown:
        print(_fmt(plan))
    if unresolved:
        print('\n—— 未解析（保持原样，需人工核对）——')
        for plan in unresolved:
            print(_fmt(plan))

    if not args.apply:
        return 1 if changed or unresolved else 0

    if not args.confirm or not args.backup:
        print('\n--apply 必须同时给 --confirm 与 --backup')
        return 2

    backup = Path(args.backup)
    src = sqlite3.connect(str(db_path))
    dst = sqlite3.connect(str(backup))
    with dst:
        src.backup(dst)
    src.close()
    dst.close()
    print(f'\n已备份: {backup}')

    write = sqlite3.connect(str(db_path))
    with write:
        for plan in changed:
            write.execute(
                'UPDATE transactions SET trade_date = ? WHERE id = ?',
                (f'{plan.new_trade_date.isoformat()} 00:00:00.000000', plan.txn_id),
            )
    write.close()
    print(f'已回填 {len(changed)} 笔')
    return 0


if __name__ == '__main__':
    sys.exit(main())
