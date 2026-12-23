# -*- coding: utf-8 -*-
"""回归网：``scripts/calibrate_scale_surge.py``（RF2 阈值标定 / 回测工具）。

这个脚本的存在理由是**不留魔法数字**：``services/analytics/scale_surge.py`` 里那两行
常量必须能被「重跑一遍」复核。所以本文件钉的不是「数字对不对」（那是决策记录的职责），
而是**统计方法本身对不对**——方法错了，重跑出来的表会把错误阈值盖上一个「实测」的章。

四条判据：

1. **滚动窗口**：观测数 = Σ(每只有效期数 − 4)，不是「每只 1 个」；份额为 0 / 缺失的
   期**跳过**（不补 0、不当成「没暴增」）——与生产 ``build_scale_surge`` 同口径。
2. **命中率**：``floor=None`` 时确实不设地板（否则「加了地板才有区分度」这条最贵的
   结论就无从对照）。
3. **分位**：``percentile_rank`` 是左闭口径（``< value`` 的占比）。
4. **前瞻不制造未来函数**：起点 = 报告期 + 90 天；覆盖不足的样本被丢弃而不是拿
   短窗口充数；同类同期样本 < 5 只时不算超额（薄样本的中位数是噪音）。

外加两条**变异探针**：把「滞后 90 天」抹掉、把「同类同期」换成「全样本同期」——
两者都会让阈值看起来更有效，正是最容易犯的错；探针能转红才证明判据有牙。

⚠️ 用 ``unittest.TestCase`` 写法：``scripts_test`` job 跑的是
``python -m unittest discover``，只收 ``TestCase`` 子类，pytest 风格裸函数不会被收集。
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import unittest
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SCRIPT_PATH = _REPO_ROOT / 'scripts' / 'calibrate_scale_surge.py'


def _load_script():
    spec = importlib.util.spec_from_file_location('calibrate_scale_surge', _SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


CAL = _load_script()


def _nav(points):
    """[(date, value)] → [[ms, value]]（脚本内部形态）。"""
    return [
        [int(dt.datetime(d.year, d.month, d.day, tzinfo=dt.timezone.utc).timestamp() * 1000), v]
        for d, v in points
    ]


def _obs(code, report_date, growth=10.0, assets=5.0, kind='股票型'):
    return {
        'code': code,
        'report_date': report_date,
        'growth': growth,
        'assets': assets,
        'type': kind,
    }


def _period(labels, shares, assets=None):
    """造一组 F10 `gmbd` 行（升序）。`labels` = ['2024-12-31', ...]。"""
    out = []
    for i, day in enumerate(labels):
        stock = shares[i] if i < len(shares) else None
        held = assets[i] if assets and i < len(assets) else 0.0
        out.append({'d': day, 'shares': stock, 'assets': held})
    return out


def _flat_nav(start, days, ret=0.0, step=30):
    """造一条**够密**的净值序列（覆盖检查要求 tail 落在窗口末端，稀疏序列会被丢弃）。"""
    points = []
    for k in range(0, days + step, step):
        points.append((start + dt.timedelta(days=k), 1.0 + ret * k / days))
    return _nav(points)


class RollingObservationsTest(unittest.TestCase):
    def test_window_is_rolling_not_latest_only(self):
        """6 期数据 → 6 − 4 = **2** 条观测，不是「每只 1 条」。"""
        rows = _period(
            ['2024-03-31', '2024-06-30', '2024-09-30', '2024-12-31', '2025-03-31', '2025-06-30'],
            [10.0, 10.0, 10.0, 10.0, 20.0, 40.0],
        )
        obs = CAL.rolling_observations({'A': rows}, {'A': {'type': '股票型'}})
        self.assertEqual(len(obs), 2)
        self.assertEqual([round(o['growth']) for o in obs], [100, 300])

    def test_insufficient_periods_yield_no_observation(self):
        """恰好 4 期 → 0 条（要 5 期才够比一次）。"""
        rows = _period(
            ['2024-03-31', '2024-06-30', '2024-09-30', '2024-12-31'],
            [10.0, 10.0, 10.0, 10.0],
        )
        self.assertEqual(CAL.rolling_observations({'A': rows}, {}), [])

    def test_missing_or_zero_base_shares_skipped_not_zero_filled(self):
        """份额为 0 / None 的期**跳过**：不是「增长 0%」，也不能拿它当分母。"""
        rows = _period(
            ['2023-12-31', '2024-03-31', '2024-06-30', '2024-09-30', '2024-12-31', '2025-03-31'],
            [10.0, 10.0, 10.0, 10.0, 0.0, 20.0],
        )
        obs = CAL.rolling_observations({'A': rows}, {})
        # i=4 的 base=2023-12-31(10) 但 latest=2024-12-31 份额 0 ⇒ 该期本身为 0 不参与
        # i=5 的 base=2024-03-31(10) → latest=2025-03-31(20) ⇒ 唯一可用：+100%
        self.assertEqual(len(obs), 1)
        self.assertEqual(obs[0]['report_date'], '2025-03-31')
        self.assertEqual(round(obs[0]['growth']), 100)

        # 分母（4 期前）为 0 ⇒ 除不出有意义的增长率，跳过而不是补 0
        rows2 = _period(
            ['2023-12-31', '2024-03-31', '2024-06-30', '2024-09-30', '2024-12-31', '2025-03-31'],
            [0.0, 10.0, 10.0, 10.0, 20.0, 30.0],
        )
        self.assertEqual(
            [o['report_date'] for o in CAL.rolling_observations({'A': rows2}, {})], ['2025-03-31']
        )

    def test_duplicate_report_dates_do_not_inflate_window(self):
        """上游同一天重复行只算一期（否则 4 期窗口会被同一期占满）。"""
        rows = _period(
            ['2024-03-31', '2024-06-30', '2024-09-30', '2024-12-31', '2025-03-31'],
            [10.0, 10.0, 10.0, 10.0, 20.0],
        )
        rows.append({'d': '2025-03-31', 'shares': 21.0, 'assets': 0.0})  # 同日后写覆盖
        obs = CAL.rolling_observations({'A': rows}, {})
        self.assertEqual(len(obs), 1)
        self.assertEqual(round(obs[0]['growth']), 110)

    def test_type_carried_from_meta(self):
        """`type` 必须跟着观测走——前瞻比较要按同类同期分组，缺了就只能比全样本。"""
        rows = _period(
            ['2024-03-31', '2024-06-30', '2024-09-30', '2024-12-31', '2025-03-31'],
            [10.0, 10.0, 10.0, 10.0, 20.0],
        )
        obs = CAL.rolling_observations({'A': rows}, {'A': {'type': '指数型-股票'}})
        self.assertEqual(obs[0]['type'], '指数型-股票')


class HitRateTest(unittest.TestCase):
    def _rows(self):
        return [
            {'growth': 120.0, 'assets': 5.0},  # 两项都过
            {'growth': 120.0, 'assets': 0.5},  # 只有地板挡住
            {'growth': 30.0, 'assets': 50.0},  # 只有增幅不够
            {'growth': 80.0, 'assets': 1.0},  # 都不够
        ]

    def test_with_floor_requires_both_conditions(self):
        self.assertAlmostEqual(CAL.hit_rate(self._rows(), 100.0, 2.0), 25.0)

    def test_floor_none_means_no_floor(self):
        """`floor=None` 是**无地板**不是「地板 0」之外的另一条路：读数必须更高。"""
        self.assertAlmostEqual(CAL.hit_rate(self._rows(), 100.0, None), 50.0)

    def test_floor_is_inclusive(self):
        """边界取 `>=`（2.0 恰好在线上要算命中）。"""
        obs = [{'growth': 100.0, 'assets': 2.0}, {'growth': 100.0, 'assets': 1.99}]
        self.assertAlmostEqual(CAL.hit_rate(obs, 100.0, 2.0), 50.0)

    def test_empty_returns_none_not_zero(self):
        """空样本返回 None：报 0% 会被读成「永不触发」的结论。"""
        self.assertIsNone(CAL.hit_rate([], 100.0, 2.0))


class PercentileRankTest(unittest.TestCase):
    def test_left_closed_rank(self):
        """`+100%` 在 [50, 100, 200] 里的分位 = 1/3 = 33.3%（小于它的占比）。"""
        self.assertAlmostEqual(CAL.percentile_rank([50, 100, 200], 100), 100 / 3)

    def test_above_max_is_100(self):
        self.assertAlmostEqual(CAL.percentile_rank([1, 2, 3], 99), 100.0)

    def test_empty_is_none(self):
        self.assertIsNone(CAL.percentile_rank([], 1))


class ForwardExcessTest(unittest.TestCase):
    """前瞻口径：滞后 90 天 / 丢弃覆盖不足 / 同类同期分组。"""

    def test_lag_blocks_lookahead(self):
        """净值在报告期后 30 天就涨完了、再横盘 —— 若没有 90 天滞后，会把这 50% 算成命中组收益。"""
        report = '2025-03-31'
        start = dt.date(2025, 3, 31)
        a_points = [(start, 1.0), (start + dt.timedelta(days=30), 1.5)]
        a_points += [(start + dt.timedelta(days=30 + k), 1.5) for k in range(30, 400, 30)]
        nav = [{'code': 'A', 'nav': _nav(a_points)}]
        obs = [_obs('A', report)]
        peers = [
            _obs(f'P{i}', report)
            for i in range(6)
        ]
        nav += [
            {
                'code': f'P{i}',
                'nav': _flat_nav(start, 400, 0.0),
            }
            for i in range(6)
        ]
        nav_map = {row['code']: row['nav'] for row in nav}
        rows = CAL.forward_excess(obs + peers, nav_map, 180)
        by_code = {r['code']: r for r in rows}
        # 滞后 90 天后买入（1.5 已到），180 天窗口内横盘 ⇒ 收益 ≈ 0，不是 +50%
        self.assertAlmostEqual(by_code['A']['fwd'], 0.0, places=6)

    def test_short_coverage_is_dropped_not_used(self):
        """净值只到窗口一半 ⇒ 丢弃，不拿短窗口充数。"""
        report = '2025-03-31'
        start = dt.date(2025, 3, 31)
        nav = {'A': _nav([(start, 1.0), (start + dt.timedelta(days=120), 1.2)])}
        self.assertEqual(CAL.forward_excess([_obs('A', report)], nav, 365), [])

    def test_thin_peer_group_gets_no_excess(self):
        """同类同期只有 4 只（<5）⇒ 不算超额：4 只的中位数是噪音。"""
        report = '2025-03-31'
        start = dt.date(2025, 3, 31)
        nav = {c: _flat_nav(start, 400, 0.1) for c in ('A', 'B', 'C', 'D')}
        obs = [_obs(c, report) for c in ('A', 'B', 'C', 'D')]
        self.assertEqual(CAL.forward_excess(obs, nav, 180), [])

    def test_excess_is_relative_to_same_type_not_whole_sample(self):
        """超额必须**减同类同期中位数**：同类都涨 30% 时不产生超额。"""
        report = '2025-03-31'
        start = dt.date(2025, 3, 31)
        nav, obs = {}, []
        for i in range(4):
            code = f'BOND{i}'
            nav[code] = _flat_nav(start, 400, 0.0)
            obs.append(_obs(code, report, kind='债券型'))
        nav['STOCK'] = _flat_nav(start, 400, 0.30)
        obs.append(_obs('STOCK', report, kind='股票型'))
        codes = ['BOND0', 'BOND1', 'BOND2', 'BOND3', 'STOCK']
        rows = CAL.forward_excess(obs, nav, 180)
        by_code = {r['code']: r for r in rows if r['code'] in codes}
        # 股票型只有它一只 → 同类样本不足，被剔除（这正是「不能比全样本」的保护）
        self.assertNotIn('STOCK', by_code)


class MutationProbesTest(unittest.TestCase):
    """变异探针：把统计口径改坏，必须能被上面的判据抓住。"""

    def test_probe_removing_lag_changes_conclusion(self):
        """抹掉 90 天滞后 ⇒ 前瞻起点变成报告期当天，收益从 ≈0 变成 +50%（错结论）。"""
        report = '2025-03-31'
        start = dt.date(2025, 3, 31)
        # A：报告期后 30 天就把 50% 涨完，之后横盘（季报披露前就涨完了）
        a_points = [(start, 1.0), (start + dt.timedelta(days=30), 1.5)]
        a_points += [(start + dt.timedelta(days=30 + k), 1.5) for k in range(30, 400, 30)]
        nav = {'A': _nav(a_points)}
        obs = [_obs('A', report)]
        # 凑够同类同期样本（>=5 才不算薄样本），净值横盘
        for i in range(5):
            code = f'P{i}'
            nav[code] = _flat_nav(start, 400, 0.0)
            obs.append(_obs(code, report))

        original = CAL.FORWARD_LAG_DAYS
        try:
            CAL.FORWARD_LAG_DAYS = 0
            mutated = {r['code']: r for r in CAL.forward_excess(obs, nav, 180)}
        finally:
            CAL.FORWARD_LAG_DAYS = original

        self.assertIn('A', mutated, '变异探针前提失效：无滞后时应当算得出收益')
        # 无滞后 ⇒ 买在 1.0、180 天后是 1.5 ⇒ +50%（旧口径会得出「命中组更好」）
        self.assertGreater(mutated['A']['fwd'], 40)

        # 恢复滞后后同一份数据 ⇒ 起点落在 1.5 之后，收益 ≈0
        kept = {r['code']: r for r in CAL.forward_excess(obs, nav, 180)}
        self.assertAlmostEqual(kept['A']['fwd'], 0.0, places=4)

    def test_probe_global_median_would_hide_type_effect(self):
        """把「同类同期」换成「全样本同期」⇒ 同类厚样本的场景下超额由 +0 变成负（错）。"""
        report = '2025-03-31'
        start = dt.date(2025, 3, 31)
        nav, obs = {}, []
        for i in range(5):
            code = f'BOND{i}'
            nav[code] = _flat_nav(start, 400, 0.0)
            obs.append(_obs(code, report, kind='债券型'))
        for i in range(5):
            code = f'STOCK{i}'
            nav[code] = _flat_nav(start, 400, 0.5)
            obs.append(_obs(code, report, kind='股票型'))
        rows = CAL.forward_excess(obs, nav, 180)
        bond_rows = [r for r in rows if r['code'].startswith('BOND')]
        self.assertEqual(len(bond_rows), 5, '债券组应当算得出超额')
        for r in bond_rows:
            # 同类同期中位数是 0% ⇒ 超额就是它自己的收益 0%；
            # 若错比「全样本同期」（中位数 0.5 ⇒ 50%），超额会变成 -50pp
            self.assertAlmostEqual(r['excess'], 0.0, places=6)


class PermutationPvalueTest(unittest.TestCase):
    def test_obvious_separation_is_significant(self):
        hit = [-5.0] * 40
        rest = [5.0] * 200
        self.assertLess(CAL.permutation_pvalue(hit, rest, rounds=500), 0.05)

    def test_identical_groups_are_not_significant(self):
        same = [1.0] * 60
        self.assertGreater(CAL.permutation_pvalue(same, same, rounds=500), 0.5)

    def test_empty_group_returns_none(self):
        self.assertIsNone(CAL.permutation_pvalue([], [1.0], rounds=10))


if __name__ == '__main__':
    unittest.main()
