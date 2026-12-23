# -*- coding: utf-8 -*-
"""`check_index_daily_outliers` 按段隔离判据回归网（#4000）。"""

import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import check_index_daily_outliers as chk  # noqa: E402


class ScanSegmentedTest(unittest.TestCase):
    def test_source_switch_is_reported_as_switch_not_outlier(self):
        """跨 (source, price_mode) 的两行不是同一把尺子，单列切换点、不算异常点。"""
        by = {
            '8841431.WI': [
                ('2026-08-20', 1066.1, 'jiucaishuo', 'normalized'),
                ('2026-08-21', 608028.2144, 'wind', 'raw'),
                ('2026-08-24', 1056.4, 'jiucaishuo', 'normalized'),
            ]
        }
        out = chk.scan(by, chk.DEFAULT_THRESHOLD)
        self.assertEqual(out['outliers'], [])
        self.assertEqual(out['gaps'], [])
        self.assertEqual(len(out['switches']), 2)
        self.assertEqual(out['switches'][0]['from'], 'jiucaishuo/normalized')
        self.assertEqual(out['switches'][0]['to'], 'wind/raw')

    def test_intra_segment_jump_still_caught(self):
        """同段内 >30% 的单日跳变必须仍然报异常点（防分段变成放水）。"""
        by = {
            '8841431.WI': [
                ('2026-08-20', 1000.0, 'wind', 'raw'),
                ('2026-08-21', 1500.0, 'wind', 'raw'),
            ]
        }
        out = chk.scan(by, chk.DEFAULT_THRESHOLD)
        self.assertEqual(len(out['outliers']), 1)
        self.assertEqual(out['outliers'][0]['ret_pct'], 50.0)
        self.assertEqual(out['switches'], [])

    def test_cross_segment_gap_not_reported_as_gap(self):
        """跨段的长间隙不作为单段断档上报。"""
        by = {
            '8841431.WI': [
                ('2025-12-18', 500000.0, 'wind', 'raw'),
                ('2026-08-20', 1066.1, 'jiucaishuo', 'normalized'),
            ]
        }
        out = chk.scan(by, chk.DEFAULT_THRESHOLD)
        self.assertEqual(out['gaps'], [])
        self.assertEqual(len(out['switches']), 1)

    def test_whitelist_keeps_real_history(self):
        """C 类真实历史行情仍走白名单豁免。"""
        by = {
            '000001.SH': [
                ('1993-01-04', 814.04, 'tencent', 'raw'),
                ('1994-08-01', 445.64, 'tencent', 'raw'),
            ]
        }
        out = chk.scan(by, chk.DEFAULT_THRESHOLD)
        self.assertEqual(len(out['outliers']), 1)
        self.assertTrue(chk._exempt(out['outliers'][0]))


if __name__ == '__main__':
    unittest.main()
