# -*- coding: utf-8 -*-
"""趋势跟踪策略参数回测（离线实验脚本，只读本地 invest.db）。

回答两个问题
    1) 调慢窗口 / 加确认 / 加缓冲带，能否显著降噪且不牺牲收益？
    2) 结论是只对「当前 145 只持仓」成立，还是对全库长历史基金也一样？
       （参数应选在稳定区间——不能对某个持仓集合过拟合。）

口径（全部可复算）
    - 净值：daily_worth.unit_nav（升序）。
    - 信号：T 日收盘按均线状态判定，T+1 日用 T+1 净值切换（无前视：T 日收益归旧仓位）。
    - 判定与 strategies/trend.py 一致：nav>fast 且 fast>slow → buy；nav>fast → hold；
      nav>slow → reduce；否则 sell。
    - 降噪开关（只作用于卖出侧）：
        confirm：nav < slow*(1-band) 连续 confirm 个交易日才进入 sell；
        band：跌破 slow 的缓冲比例（0.02 = 2%）。
      进入 sell 后，nav 回到 slow 上方即恢复。
    - 费用：用 fee_ratios(redeem)+redeem_rules 按「距买入日天数」取档扣赎回费；
      每次卖出按当次持有的起始买入日计档（买入费无数据不计）。
      费率缺失的基金用保守档兜底并单独标注样本数。
    - 指标：年新触发离场次数、离场天数占比、10 日内回归率（假跌破）、扣费后
      累计收益、买入持有、超额、最大回撤、赎回费拖累。

运行：
    cd backend && pdm run python scripts/backtest_trend_params.py --universe both
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import statistics
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Iterable, Sequence

DB_DEFAULT = Path(__file__).resolve().parents[1] / 'invest.db'
MAIN_DB = Path('D:/codes/fundmate/backend/invest.db')  # worktree 里无 invest.db（gitignore），回退主库
GENERIC_TIERS = ((7, 0.015), (365, 0.005))  # 无费率数据时兜底：7 天内 1.5%，之后 0.5%

# ---------------------------------------------------------------- 纯函数


def sma(values: Sequence[float], window: int) -> list[float | None]:
    out: list[float | None] = []
    run = 0.0
    for i, v in enumerate(values):
        run += v
        if i >= window:
            run -= values[i - window]
        out.append(run / window if i >= window - 1 else None)
    return out


@dataclass(frozen=True)
class Params:
    fast: int
    slow: int
    confirm: int = 1
    band: float = 0.0

    def label(self) -> str:
        bits = [f'{self.fast}/{self.slow}']
        if self.confirm > 1:
            bits.append(f'确认{self.confirm}日')
        if self.band > 0:
            bits.append(f'缓冲{self.band * 100:.0f}%')
        return ' + '.join(bits)


def state_series(nav: Sequence[float], p: Params) -> list[str | None]:
    """逐日状态。返回 None 表示预热期（slow 未成形），不参与统计与持仓。"""
    f, s = sma(nav, p.fast), sma(nav, p.slow)
    out: list[str | None] = []
    below_streak = 0
    in_sell = False
    for i, v in enumerate(nav):
        fv, sv = f[i], s[i]
        if fv is None or sv is None:
            below_streak = 0
            in_sell = False
            out.append(None)
            continue
        if v > fv and fv > sv:
            raw = 'buy'
        elif v > fv:
            raw = 'hold'
        elif v > sv:
            raw = 'reduce'
        else:
            raw = 'sell'
        if v < sv * (1 - p.band):
            below_streak += 1
        else:
            below_streak = 0
        if raw == 'sell' and below_streak < p.confirm:
            raw = 'reduce'  # 未确认：降级为「走弱」而非离场
        if raw == 'sell':
            in_sell = True
        elif in_sell and v > sv * (1 - p.band):
            in_sell = False
        out.append('sell' if in_sell else raw)
    return out


def buy_hold_mdd(nav: Sequence[float]) -> float:
    peak = nav[0]
    mdd = 0.0
    for v in nav:
        peak = max(peak, v)
        if peak > 0:
            mdd = max(mdd, (peak - v) / peak)
    return mdd * 100


@dataclass(frozen=True)
class DonchianParams:
    """海龟/Donchian 通道突破（交叉验证规则，与原均线规则互不依赖）。

    入场：收盘价创 entry_window 日新高；离场：收盘价创 exit_window 日新低。
    无均线、无确认日、无缓冲带——用来确认「确认日有效」是否只是均线规则的特例。
    """
    entry: int = 20
    exit: int = 10

    def label(self) -> str:
        return f'海龟 {self.entry}/{self.exit}'


def donchian_state_series(nav: Sequence[float], p: DonchianParams) -> list[str | None]:
    """逐日状态（None=预热期）。信号 T 日收盘生成，T+1 日执行（无前视）。"""
    out: list[str | None] = []
    peak = len(nav) - 1
    held = False
    for i in range(peak + 1):
        if i < max(p.entry, p.exit):
            out.append(None)
            continue
        window_hi = max(nav[i - p.entry:i])
        window_lo = min(nav[i - p.exit:i])
        if not held and nav[i] > window_hi:
            held = True
        elif held and nav[i] < window_lo:
            held = False
        out.append('hold' if held else 'sell')
    return out


def backtest_states(nav: Sequence[float], dates: Sequence[date], st: Sequence[str | None],
                    tiers: Sequence[tuple[int, float]]) -> dict:
    """给定逐日状态序列执行回测（与 backtest_one 的仓位/费用口径完全一致）。"""
    ret = 1.0
    peak = 1.0
    mdd = 0.0
    pos = 0.0
    buy_idx = 0
    sells = 0
    fee_paid = 0.0

    for i in range(1, len(nav)):
        today = st[i - 1]  # T-1 收盘判定，T 日持有该仓位（无前视）
        if today is None:
            continue
        want = 0.0 if today == 'sell' else 1.0
        day_ret = (nav[i] - nav[i - 1]) / nav[i - 1]
        ret *= 1 + want * day_ret
        if want != pos:
            if want == 0.0:
                days = (dates[i] - dates[buy_idx]).days
                fee = 0.0
                for end, rate in tiers:
                    if days < end:
                        fee = rate
                        break
                ret *= (1 - fee)
                fee_paid += fee
                sells += 1
            else:
                buy_idx = i
        pos = want
        peak = max(peak, ret)
        mdd = max(mdd, (peak - ret) / peak)

    bh = (nav[-1] / nav[0] - 1) if nav and nav[0] else 0.0
    valid = [x for x in st if x is not None]
    entries = sum(1 for i in range(1, len(st)) if st[i] == 'sell' and st[i - 1] != 'sell')
    whip = []
    for i in range(1, len(st)):
        if st[i] == 'sell' and st[i - 1] != 'sell' and i + 10 < len(st):
            whip.append(1 if st[i + 10] != 'sell' else 0)
    return {
        'ret': (ret - 1) * 100,
        'bh': bh * 100,
        'excess': (ret - 1) * 100 - bh * 100,
        'mdd': mdd * 100,
        'bh_mdd': buy_hold_mdd(nav),
        'sells': sells,
        'fee': fee_paid * 100,
        'sell_days': sum(1 for x in valid if x == 'sell'),
        'valid_days': len(valid),
        'entries': entries,
        'whip': whip,
    }


def backtest_one(nav: Sequence[float], dates: Sequence[date], p: Params,
                 tiers: Sequence[tuple[int, float]]) -> dict:
    """均线规则入口：保持原调用签名不变，供既有网格复用。"""
    return backtest_states(nav, dates, state_series(nav, p), tiers)


# ---------------------------------------------------------------- 取数


def _connect_ro(db: Path) -> sqlite3.Connection:
    """只读连接。Windows 路径含反斜杠，URI 必须用 POSIX 形式，否则 sqlite 打不开。"""
    return sqlite3.connect(f'file:{db.as_posix()}?mode=ro', uri=True)


def load_funds(db: Path, mode: str, min_points: int) -> dict[str, list[tuple[date, float]]]:
    c = _connect_ro(db)
    if mode == 'holdings':
        raw_syms = [r[0] for r in c.execute(
            "select distinct symbol from positions where family_id=1 and quantity>0")]
        codes = []
        for sym in raw_syms:
            digits = ''.join(ch for ch in (sym or '') if ch.isdigit())
            if len(digits) >= 6:
                codes.append(digits[-6:])
        codes = sorted(set(codes))
    else:
        codes = [r[0] for r in c.execute(
            'select fund_code from daily_worth group by fund_code having count(*) >= ?',
            (min_points,))]
    out: dict[str, list[tuple[date, float]]] = {}
    for code in codes:
        rows = c.execute(
            'select date, unit_nav from daily_worth where fund_code=? and unit_nav is not null '
            'order by date asc', (code,)).fetchall()
        out[code] = [(date.fromisoformat(d), float(v)) for d, v in rows]
    c.close()
    return out


def load_tiers(db: Path) -> dict[str, tuple[tuple[int, float], ...]]:
    c = _connect_ro(db)
    raw: dict[str, list[tuple[int, float]]] = defaultdict(list)
    for code, end, rate in c.execute(
        "select f.fund_code, r.end_day, f.rate from fee_ratios f "
        "join redeem_rules r on r.id=f.redeem_rule_id where f.fee_type='redeem'"):
        raw[code].append((end if end is not None else 10**9, float(rate)))
    c.close()
    out = {}
    for k, v in raw.items():
        v = sorted(v)
        # 若末档不是开区间，补一个 10**9 兜底（保持与 fee 表语义一致）
        if not v or v[-1][0] < 10**9:
            v = v + [(10**9, v[-1][1] if v else 0.005)]
        out[k] = tuple(v)
    return out


# ---------------------------------------------------------------- 汇总


def summarize(name: str, res: list[dict]) -> dict:
    if not res:
        return {'name': name, 'n': 0}
    eps = [r['entries'] / (r['valid_days'] / 244) for r in res if r['valid_days'] > 60]
    whips = [x for r in res for x in r['whip']]
    shares = [r['sell_days'] / r['valid_days'] for r in res if r['valid_days']]
    return {
        'name': name,
        'n': len(res),
        'ret': round(statistics.mean(r['ret'] for r in res), 2),
        'bh': round(statistics.mean(r['bh'] for r in res), 2),
        'excess': round(statistics.mean(r['excess'] for r in res), 2),
        'win_hold': round(sum(1 for r in res if r['ret'] > r['bh']) / len(res) * 100, 1),
        'mdd': round(statistics.mean(r['mdd'] for r in res), 2),
        'bh_mdd': round(statistics.mean(r['bh_mdd'] for r in res), 2),
        'sell_share': round(statistics.mean(shares) * 100, 1) if shares else None,
        'entry_per_year': round(statistics.mean(eps), 2) if eps else None,
        'whip10': round(sum(whips) / len(whips) * 100, 1) if whips else None,
        'fee': round(statistics.mean(r['fee'] for r in res), 2),
    }


def run_grid(funds: dict[str, list[tuple[date, float]]],
             tiers: dict[str, tuple[tuple[int, float], ...]],
             params: Iterable[Params],
             start: str | None = None, end: str | None = None,
             half: str | None = None) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for p in params:
        res = []
        for code, pts in funds.items():
            if start or end:
                pts = [(d, v) for d, v in pts
                       if (not start or d.isoformat() >= start) and (not end or d.isoformat() <= end)]
            if half:
                mid = len(pts) // 2
                pts = pts[:mid] if half == 'first' else pts[mid:]
            if len(pts) < 80:
                continue
            nav = [v for _, v in pts]
            dates = [d for d, _ in pts]
            res.append(backtest_one(nav, dates, p, tiers.get(code, GENERIC_TIERS)))
        out[p.label()] = summarize(p.label(), res)
    return out


def run_donchian_grid(funds: dict[str, list[tuple[date, float]]],
                      tiers: dict[str, tuple[tuple[int, float], ...]],
                      params: Iterable[DonchianParams],
                      start: str | None = None, end: str | None = None) -> dict[str, dict]:
    """海龟规则的网格执行（复用 run_grid 的取数/汇总口径，只替换状态生成器）。"""
    out: dict[str, dict] = {}
    for p in params:
        res = []
        for code, pts in funds.items():
            if start or end:
                pts = [(d, v) for d, v in pts
                       if (not start or d.isoformat() >= start) and (not end or d.isoformat() <= end)]
            if len(pts) < 80:
                continue
            nav = [v for _, v in pts]
            dates = [d for d, _ in pts]
            res.append(backtest_states(nav, dates, donchian_state_series(nav, p),
                                       tiers.get(code, GENERIC_TIERS)))
        out[p.label()] = summarize(p.label(), res)
    return out


HDR = (f"{'参数':<24}{'只数':>5}{'触发/年':>8}{'离场%':>7}{'10日回归%':>9}"
       f"{'收益%':>8}{'持有%':>8}{'超额%':>8}{'回撤%':>7}{'费%':>6}")


def print_table(title: str, table: dict[str, dict]) -> None:
    print(f'\n-- {title}')
    print(HDR)
    for k, s in table.items():
        if not s['n']:
            continue
        print(f"{k:<24}{s['n']:>5}{str(s['entry_per_year']):>8}{s['sell_share']:>7}"
              f"{str(s['whip10']):>9}{s['ret']:>8}{s['bh']:>8}{s['excess']:>8}{s['mdd']:>7}{s['fee']:>6}")


DONCHIAN_PARAMS = [
    DonchianParams(20, 10),   # 经典海龟：20 日突破入场、10 日反向突破离场
    DonchianParams(55, 20),   # 海龟长周期：55/20
    DonchianParams(20, 5),    # 更灵敏的离场
    DonchianParams(60, 20),   # 更钝化的通道
]

PARAMS = [
    Params(20, 60),
    Params(20, 90),
    Params(20, 120),
    Params(20, 180),
    Params(20, 250),
    Params(60, 120),
    Params(60, 250),
    Params(20, 60, confirm=3),
    Params(20, 60, confirm=5),
    Params(20, 60, band=0.02),
    Params(20, 60, band=0.03),
    Params(20, 60, band=0.05),
    Params(20, 120, confirm=3, band=0.02),
]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--db', default=None)
    ap.add_argument('--universe', default='both', choices=['holdings', 'all', 'both'])
    ap.add_argument('--min-points', type=int, default=500)
    ap.add_argument('--rule', default='both', choices=['ma', 'donchian', 'both'])
    ap.add_argument('--calendar-split', action='store_true', help='增加按自然年切分的样本外段')
    ap.add_argument('--json', action='store_true')
    args = ap.parse_args()
    db = Path(args.db) if args.db else (DB_DEFAULT if DB_DEFAULT.exists() else MAIN_DB)
    tiers = load_tiers(db)

    universes: list[tuple[str, dict]] = []
    if args.universe in ('holdings', 'both'):
        universes.append(('当前持仓', load_funds(db, 'holdings', 0)))
    if args.universe in ('all', 'both'):
        universes.append((f'全库长历史(>={args.min_points}点)', load_funds(db, 'all', args.min_points)))

    out: dict[str, dict] = {}
    for uname, funds in universes:
        print(f'\n================ {uname} × {len(funds)} 只 ================')
        entry: dict[str, dict] = {}
        if args.rule in ('ma', 'both'):
            full = run_grid(funds, tiers, PARAMS)
            print_table('均线 · 全区间', full)
            halves = {h: run_grid(funds, tiers, PARAMS, half=h) for h in ('first', 'second')}
            print_table('均线 · 前半（各基金样本中点前）', halves['first'])
            print_table('均线 · 后半（各基金样本中点后）', halves['second'])
            entry.update({'ma_full': full, 'ma_first_half': halves['first'], 'ma_second_half': halves['second']})
            if args.calendar_split:
                cal = {
                    '2019-2022': run_grid(funds, tiers, PARAMS, start='2019-01-01', end='2022-12-31'),
                    '2023-2026': run_grid(funds, tiers, PARAMS, start='2023-01-01', end='2026-12-18'),
                }
                print_table('均线 · 2019-2022', cal['2019-2022'])
                print_table('均线 · 2023-2026', cal['2023-2026'])
                entry['ma_calendar'] = cal
        if args.rule in ('donchian', 'both'):
            don = run_donchian_grid(funds, tiers, DONCHIAN_PARAMS)
            print_table('海龟 · 全区间', don)
            entry['donchian_full'] = don
            if args.calendar_split:
                dcal = {
                    '2019-2022': run_donchian_grid(funds, tiers, DONCHIAN_PARAMS,
                                                   start='2019-01-01', end='2022-12-31'),
                    '2023-2026': run_donchian_grid(funds, tiers, DONCHIAN_PARAMS,
                                                   start='2023-01-01', end='2026-12-18'),
                }
                print_table('海龟 · 2019-2022', dcal['2019-2022'])
                print_table('海龟 · 2023-2026', dcal['2023-2026'])
                entry['donchian_calendar'] = dcal
        out[uname] = entry

    if args.json:
        print('\nJSON_BEGIN')
        print(json.dumps(out, ensure_ascii=False))
        print('JSON_END')


if __name__ == '__main__':
    main()
