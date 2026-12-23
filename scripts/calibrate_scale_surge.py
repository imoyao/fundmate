#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""RF2「规模暴增」两个阈值（+100% / 2 亿元）的**标定与回测**工具（源 CNB #1941 用户提问）。

## 为什么要有这个脚本（它的存在意义是「别留魔法数字」）

`services/analytics/scale_surge.py` 里那两行常量

    SCALE_SURGE_PCT = 100.0
    SCALE_SURGE_MIN_NET_ASSETS_YI = 2.0

在卡面上曾经只有一个数字、没有来历。用户 2026-12-23 的原话：

> 这两个值可以做一个简单的回测吗？或者有其他办法去获取这个值吗？如果没有的话，
> 就用现在的值，然后在备注里给出这两个值当时是如何定义的。不要只给一个魔法数字，
> 这样其他维护者看不懂，也不知道这个数据是从哪里来的。

本脚本就是「当时如何定义」的可复现版本：**不写死结论，每次真去抓样本重算一遍**，
把分位、命中率、前瞻收益三张表打出来。阈值要改，先跑它，再改常量与
`docs/spec/decisions.md` 的 D204 / D205。

## 它做什么（三个问题，对应三个判据）

1. **阈值在分布里的位置**（分位）：份额 4 期增幅的 P50/P75/P80/P90/P95 是多少，
   `+100%` 落在第几分位。
2. **命中率**（会不会天天亮 / 永不触发）：不同阈值 × 有没有 2 亿元地板，
   分别有多少比例的「基金 × 报告期」观测命中。
3. **前瞻区分度**（这个阈值是否指向真事实）：命中之后 **6 / 12 个月**的相对同类超额
   是否更差。用**置换检验**给 p 值，不使用「命中均值看起来更低」这种肉眼判据。

## 口径（有意为之，别顺手改）

- **样本**：东财 `fundcode_search.js` 全量基金代码里 seed 抽样（默认 600 只，
  `--seed 20261223` 固定 ⇒ 可复现），逐只抓 F10 `gmbd` 全史规模数据（不落库）。
- **观测口径**：每只基金跑**滚动窗口**（每个季度对比 4 期之前），不是只看最新一期。
  只看最新一期只有 1 个观测/只，既有幸存偏差、样本量也小到没法做显著性判断。
- **前瞻起点**：报告期 + 90 天，避免未来函数（季报披露有滞后；用报告期当天买入等于
  假装在披露前就知道数据）。
- **超额基准**：**同类 × 同期**中位数（基金类型取东财分类），不是全样本中位数——
  否则「高增基金多是某一类」会被算成阈值有效，其实只是那类基金整体涨跌。
- **净值口径**：`pingzhongdata` 的 `Data_ACWorthTrend`（累计净值），分红不制造假跌幅。

## 用法

    python scripts/calibrate_scale_surge.py                    # 用缓存的样本（无则先抓）
    python scripts/calibrate_scale_surge.py --fetch            # 重新抓样本
    python scripts/calibrate_scale_surge.py --sample 600 --seed 20261223

退出码：0 = 跑完；2 = 样本为空 / 依赖缺失（结论不可信，不得当成通过）。
"""

import argparse
import datetime as dt
import json
import pathlib
import random
import re
import statistics
import sys
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

_CACHE_DIR = pathlib.Path('/tmp/calib')
_FUNDCODE_URL = 'http://fund.eastmoney.com/js/fundcode_search.js'
_GMBD_URL = 'https://fundf10.eastmoney.com/FundArchivesDatas.aspx'
_PINGZHONG_URL = 'https://fund.eastmoney.com/pingzhongdata/{code}.js'
_UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'
_HDR = {'User-Agent': _UA}

#: 与 `services/analytics/scale_surge.py` 一致的常量（改阈值时两边一起改）
LOOKBACK_QUARTERS = 4
THRESHOLD_PCT = 100.0
MIN_NET_ASSETS_YI = 2.0
#: 前瞻起点滞后（自然日）：季报披露滞后，>= 报告期当天交易 = 未来函数
FORWARD_LAG_DAYS = 90
#: 前瞻窗口（自然日）
FORWARD_WINDOWS = (180, 365)
#: 置换检验次数
PERMUTATIONS = 5000


# ── 取数（真抓，带缓存避免每次重跑都打一遍上游） ──────────────────────────


def _fetch_fundcodes():
    """全量基金代码 + 类型（东财公开 js，一次请求换全市场）。"""
    import requests

    resp = requests.get(_FUNDCODE_URL, headers=_HDR, timeout=20)
    resp.raise_for_status()
    rows = json.loads(re.search(r'\[\s*\[.*\]\s*\]', resp.text, re.S).group(0))
    return {r[0]: {'name': r[2], 'type': r[3]} for r in rows if r and r[0].isdigit()}


def _parse_gmbd_table(text):
    """F10 `gmbd` 响应 → 行列表。按**表头文案**匹配列（同生产解析器的纪律）。"""
    header_map = {
        '日期': 'd',
        '期间申购（亿份）': 'sub',
        '期间赎回（亿份）': 'red',
        '期末总份额（亿份）': 'shares',
        '期末净资产（亿元）': 'assets',
    }
    row_re = re.compile(r'<tr>(.*?)</tr>', re.S)
    cell_re = re.compile(r'<t[dh][^>]*>(.*?)</t[dh]>', re.S)
    tag_re = re.compile(r'<[^>]+>')
    header = {}
    out = []
    for row in row_re.findall(text or ''):
        cells = [tag_re.sub('', c).replace('&nbsp;', ' ').strip() for c in cell_re.findall(row)]
        if not cells:
            continue
        if not header:
            header = {i: header_map[n] for i, n in enumerate(cells) if n in header_map}
            continue
        item = {}
        for i, key in header.items():
            if i >= len(cells):
                continue
            raw = cells[i].replace(',', '').replace('%', '').strip()
            if key == 'd':
                item['d'] = raw
            else:
                try:
                    item[key] = float(raw)
                except ValueError:
                    item[key] = None
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', item.get('d') or ''):
            continue
        out.append(item)
    return out


def _fetch_scale_series(codes, workers=6):
    """逐只抓 F10 `gmbd` 全史规模（每只 1 次请求）。失败静默跳过（由调用方报保有率）。"""
    import requests

    out, lock, done = {}, threading.Lock(), [0]

    def one(code):
        try:
            resp = requests.get(
                _GMBD_URL,
                params={'type': 'gmbd', 'code': code},
                headers={**_HDR, 'Referer': f'https://fundf10.eastmoney.com/gmbd_{code}.html'},
                timeout=15,
            )
            rows = _parse_gmbd_table(resp.text)
            if rows:
                with lock:
                    out[code] = rows
        except Exception:  # noqa: BLE001 - 单只失败不打断整批（标定不是生产链路）
            pass
        with lock:
            done[0] += 1
            if done[0] % 50 == 0:
                print(f'  ..规模史 {done[0]}/{len(codes)}，已得 {len(out)}', flush=True)

    with ThreadPoolExecutor(max_workers=workers) as ex:
        for code in codes:
            ex.submit(one, code)
            time.sleep(0.05)
    return out


def _fetch_nav_series(codes, workers=6):
    """逐只抓累计净值序列（`Data_ACWorthTrend`），仅回测用、不落库。"""
    import requests

    out, lock, done = {}, threading.Lock(), [0]
    pattern = re.compile(r'Data_ACWorthTrend\s*=\s*(\[.*?\]);', re.S)

    def one(code):
        try:
            resp = requests.get(
                _PINGZHONG_URL.format(code=code),
                headers={**_HDR, 'Referer': 'https://fund.eastmoney.com/'},
                timeout=15,
            )
            m = pattern.search(resp.text)
            if m:
                arr = json.loads(m.group(1))
                out[code] = [[int(x[0]), x[1]] for x in arr if x[1] is not None]
        except Exception:  # noqa: BLE001
            pass
        with lock:
            done[0] += 1
            if done[0] % 50 == 0:
                print(f'  ..净值 {done[0]}/{len(codes)}，已得 {len(out)}', flush=True)

    with ThreadPoolExecutor(max_workers=workers) as ex:
        for code in codes:
            ex.submit(one, code)
            time.sleep(0.05)
    return out


def _load_or_fetch(args):
    """样本：缓存优先；`--fetch` 或无缓存则真抓（写回缓存供下次重跑）。"""
    _CACHE_DIR.mkdir(parents=True, exist_ok=True)
    scale_f = _CACHE_DIR / 'scale.json'
    nav_f = _CACHE_DIR / 'nav.json'
    meta_f = _CACHE_DIR / 'codes_meta.json'
    if scale_f.exists() and nav_f.exists() and meta_f.exists() and not args.fetch:
        print(f'样本取自缓存 {_CACHE_DIR}（--fetch 重新抓）')
        return (
            json.load(open(scale_f)),
            json.load(open(nav_f)),
            json.load(open(meta_f)),
        )

    meta = _fetch_fundcodes()
    codes = sorted(meta)
    rnd = random.Random(args.seed)
    sample = rnd.sample(codes, min(args.sample, len(codes)))
    print(f'样本 {len(sample)} 只（全量 {len(codes)}，seed={args.seed}）；抓规模史…')
    scale = _fetch_scale_series(sample)
    print(f'规模史到手 {len(scale)} 只；抓净值…')
    nav = _fetch_nav_series(sorted(scale))
    json.dump(scale, open(scale_f, 'w'))
    json.dump(nav, open(nav_f, 'w'))
    json.dump(meta, open(meta_f, 'w'), ensure_ascii=False)
    return scale, nav, meta


# ── 纯计算（无 IO，可单测） ────────────────────────────────────────────────


def rolling_observations(scale, meta):
    """每只基金跑**滚动窗口** → 观测列表（`code / report_date / growth / assets / type`）。

    份额为 0 / 缺失的期直接跳过（不补 0、不当成「没暴增」）——与生产
    `build_scale_surge` 的降级口径一致。
    """
    obs = []
    for code, rows in scale.items():
        deduped = {r['d']: r for r in rows if r.get('d')}
        ordered = [deduped[d] for d in sorted(deduped)]
        for i in range(LOOKBACK_QUARTERS, len(ordered)):
            base, latest = ordered[i - LOOKBACK_QUARTERS], ordered[i]
            base_shares, latest_shares = base.get('shares'), latest.get('shares')
            if not base_shares or not latest_shares or base_shares <= 0:
                continue
            obs.append(
                {
                    'code': code,
                    'report_date': latest['d'],
                    'growth': (latest_shares / base_shares - 1.0) * 100.0,
                    'assets': latest.get('assets'),
                    'type': (meta.get(code) or {}).get('type', '?'),
                }
            )
    return obs


def percentile_rank(values, value):
    """`value` 在 `values` 里的分位（0~100，左闭）。"""
    ordered = sorted(values)
    if not ordered:
        return None
    return sum(1 for v in ordered if v < value) / len(ordered) * 100.0


def hit_rate(obs, threshold=THRESHOLD_PCT, floor=MIN_NET_ASSETS_YI):
    """命中率：`share_growth_pct >= threshold` 且（floor 为 None 时不设）`net_assets >= floor`。"""
    if not obs:
        return None
    hits = sum(
        1
        for o in obs
        if o['growth'] >= threshold and (floor is None or (o['assets'] or 0) >= floor)
    )
    return hits / len(obs) * 100.0


def _nav_at_or_before(series, day):
    """序列里 <= day 的最后一个点（升序序列）。"""
    prev = None
    for ts, value in series:
        d = dt.date.fromtimestamp(ts / 1000)
        if d > day:
            break
        prev = (d, value)
    return prev


def forward_excess(obs, nav, days):
    """观测 → 前瞻 `days` 天的**相对同类同期中位数**的超额（百分点）。

    Returns: `[{**obs, 'fwd', 'excess'}]`；覆盖不足 / 无净值的观测被丢弃（不补 0）。
    """
    series_by_code = {c: sorted(map(tuple, v)) for c, v in nav.items()}
    rows = []
    for o in obs:
        series = series_by_code.get(o['code'])
        if not series:
            continue
        start = dt.date.fromisoformat(o['report_date']) + dt.timedelta(days=FORWARD_LAG_DAYS)
        head = _nav_at_or_before(series, start)
        tail = _nav_at_or_before(series, start + dt.timedelta(days=days))
        if not head or not tail or head[1] <= 0:
            continue
        # 覆盖不足（净值序列到不了那么远）时丢掉，而不是拿一段短窗口充数
        if (tail[0] - head[0]).days < days * 0.6:
            continue
        rows.append({**o, 'fwd': ((tail[1] / head[1]) - 1.0) * 100.0})

    by_peer = defaultdict(list)
    for r in rows:
        by_peer[(r['type'], r['report_date'])].append(r['fwd'])
    out = []
    for r in rows:
        peers = by_peer[(r['type'], r['report_date'])]
        if len(peers) < 5:  # 同类同期样本太薄，超额没有意义
            continue
        out.append({**r, 'excess': r['fwd'] - statistics.median(peers)})
    return out


def permutation_pvalue(hit, rest, rounds=PERMUTATIONS, seed=7):
    """置换检验：两组均值的差是否可能纯由随机分组产生（双侧）。

    不追「命中均值看起来更低」这种肉眼判据——样本量 200 上下时，均值差 1pp
    完全可能是噪声。
    """
    if not hit or not rest:
        return None
    observed = abs(statistics.fmean(hit) - statistics.fmean(rest))
    pool = list(hit) + list(rest)
    n = len(hit)
    rnd = random.Random(seed)
    extreme = 0
    for _ in range(rounds):
        rnd.shuffle(pool)
        if abs(statistics.fmean(pool[:n]) - statistics.fmean(pool[n:])) >= observed:
            extreme += 1
    return extreme / rounds


# ── 报告 ──────────────────────────────────────────────────────────────────


def _label(threshold, floor):
    return f'≥ +{threshold:.0f}%' + ('' if floor is None else f' 且 ≥ {floor:.0f} 亿元')


def _print_report(obs, navs):
    print(f'\n滚动观测 {len(obs)} 条 / 覆盖 {len({o["code"] for o in obs})} 只基金')
    print('（口径：份额 4 期增幅 = 最新一期 vs 4 期前；滚动窗口，不是只看最新一期）')

    growths = [o['growth'] for o in obs]
    print('\n## 1. 阈值在分布里的位置')
    for p in (50, 75, 80, 90, 95):
        ordered = sorted(growths)
        print(f'  P{p} = {ordered[min(len(ordered) - 1, int(len(ordered) * p / 100))]:+.1f}%')
    print(f'  +100% 落在第 {percentile_rank(growths, THRESHOLD_PCT):.1f} 分位')

    print('\n## 2. 命中率（会不会天天亮 / 永不触发）')
    for threshold in (50, 100, 150, 200):
        for floor in (None, MIN_NET_ASSETS_YI):
            print(f'  {_label(threshold, floor):28s} {hit_rate(obs, threshold, floor):5.1f}%')

    for days in FORWARD_WINDOWS:
        rows = forward_excess(obs, navs, days)
        if not rows:
            print(f'\n## 3. 前瞻 {days} 天：无可用样本')
            continue
        print(
            f'\n## 3. 前瞻 {days} 天（T+{FORWARD_LAG_DAYS} 天买入，同类同期中位数超额；'
            f'可比样本 {len(rows)}）'
        )
        for threshold in (50, 100, 150, 200):
            for floor in (None, MIN_NET_ASSETS_YI):
                hit = [r['excess'] for r in rows if _hit(r, threshold, floor)]
                rest = [r['excess'] for r in rows if not _hit(r, threshold, floor)]
                if not hit:
                    print(f'  {_label(threshold, floor):28s} n=0')
                    continue
                p = permutation_pvalue(hit, rest)
                print(
                    f'  {_label(threshold, floor):28s} n={len(hit):4d} '
                    f'超额均值 {statistics.fmean(hit):+6.2f}pp  中位 {statistics.median(hit):+6.2f}pp  '
                    f'未命中均值 {statistics.fmean(rest):+6.2f}pp  p≈{p:.3f}'
                )


def _hit(row, threshold, floor):
    return row['growth'] >= threshold and (floor is None or (row['assets'] or 0) >= floor)


def main():
    parser = argparse.ArgumentParser(description='RF2 规模暴增阈值标定与回测（#1941）')
    parser.add_argument('--fetch', action='store_true', help='强制重新抓样本（默认用缓存）')
    parser.add_argument('--sample', type=int, default=600, help='抽样只数（默认 600）')
    parser.add_argument('--seed', type=int, default=20261223, help='抽样种子（固定即可复现）')
    args = parser.parse_args()

    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, 'reconfigure', None)
        if reconfigure is not None:
            try:
                reconfigure(encoding='utf-8')
            except (AttributeError, ValueError, OSError):
                pass

    try:
        scale, navs, meta = _load_or_fetch(args)
    except ImportError as exc:
        print(f'[FAIL] 缺依赖：{exc}（需要 requests）', file=sys.stderr)
        return 2
    if not scale or not navs:
        print('[FAIL] 样本为空——结论不可信（不猜）', file=sys.stderr)
        return 2

    _print_report(rolling_observations(scale, meta), navs)
    return 0


if __name__ == '__main__':
    sys.exit(main())
