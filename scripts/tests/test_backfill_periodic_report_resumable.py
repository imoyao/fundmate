#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""定期报告可断点续跑状态机回归网（#4211）。

覆盖：跨窗口页级续抓、整份齐才解析入库、页数预算、连续断连熔断与冷却、
已完整入库报告期跳过。纯标准库，不触网不触库。
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from periodic_report_resume import (  # noqa: E402
    PageStore,
    ResumeRunner,
    ResumeState,
    dynamic_plan,
    has_holder_anchor,
)


def _notice(art_code: str = 'AN202601010000000001', report_date: str = '2025-12-31') -> dict:
    return {'art_code': art_code, 'title': '2025年年度报告', 'report_date': report_date}


class ResumeRunnerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.store = PageStore(self.root / 'pages')
        self.state = ResumeState(self.root / 'state.json')
        self.calls: list[tuple[str, dict]] = []
        self.saved: list[tuple[str, str]] = []
        self.parsed: list[str] = []
        self.fail_pages: set[int] = set()
        self.complete_dates: set[str] = set()
        self.sleeps: list[float] = []

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _fetch(self, url: str, params: dict) -> dict:
        self.calls.append((url, dict(params)))
        if 'JJGG' in url:
            return {'Data': []}
        page = int(params['page_index'])
        if page in self.fail_pages:
            raise ConnectionError('RemoteDisconnected')
        return {'data': {'page_size': 3, 'notice_content': f'第{page}页正文｜' * 700}}

    def _parse_list(self, _payload: dict) -> list[dict]:
        return [_notice()]

    def _parse_report(self, text: str, title: str, art_code: str) -> dict:
        self.parsed.append(text)
        return {'report_date': '2025-12-31', 'report_title': title, 'art_code': art_code}

    def _save_rows(self, code: str, rows: list[dict]) -> tuple[int, int]:
        self.saved.append((code, rows[0]['report_date']))
        return 1, 0

    def _is_complete(self, _code: str, report_date: str) -> bool:
        return report_date in self.complete_dates

    def _runner(self, **kwargs) -> ResumeRunner:
        defaults = dict(
            store=self.store,
            state=self.state,
            fetch_json=self._fetch,
            parse_list=self._parse_list,
            parse_report=self._parse_report,
            save_rows=self._save_rows,
            is_complete=self._is_complete,
            jjgg_url='https://api.fund.eastmoney.com/f10/JJGG',
            ann_url='https://np-cnotice-fund.eastmoney.com/api/content/ann',
            pace=0.0,
            jitter=0.0,
            cooldown=0.0,
            backoff_sec=12.0,
            sleep=self.sleeps.append,
            now=lambda: 1_000_000.0,
        )
        defaults.update(kwargs)
        return ResumeRunner(**defaults)

    def test_resume_across_windows_only_saves_when_all_pages_present(self) -> None:
        first = self._runner(page_budget=2).run(['001217'])
        self.assertEqual(first['status'], 'budget_exhausted')
        self.assertEqual(first['stats']['pages_fetched'], 2)
        self.assertEqual(self.saved, [])
        self.assertTrue(self.store.has_page('AN202601010000000001', 2))
        self.assertFalse(self.store.has_page('AN202601010000000001', 3))

        second = self._runner(page_budget=2).run(['001217'])
        self.assertEqual(second['status'], 'success')
        self.assertEqual(second['stats']['pages_fetched'], 1)
        self.assertEqual(self.saved, [('001217', '2025-12-31')])
        self.assertEqual(len(self.parsed), 1)
        self.assertEqual(
            self.parsed[0],
            '第1页正文｜' * 700 + '第2页正文｜' * 700 + '第3页正文｜' * 700,
        )

        # 已完整入库后再次运行：零正文请求、零重复写
        before = len(self.calls)
        third = self._runner(page_budget=30, is_complete=lambda _c, _d: True).run(['001217'])
        self.assertEqual(third['stats']['complete_skipped'], 1)
        self.assertEqual(self.saved, [('001217', '2025-12-31')])
        self.assertEqual(len(self.calls), before + 1)  # 仅一次 JJGG 列表

    def test_circuit_break_and_cooldown_window(self) -> None:
        self.fail_pages = {1, 2}
        runner = self._runner(page_budget=30)
        outcome = runner.run(['001217'])
        self.assertEqual(outcome['status'], 'circuit_open')
        self.assertEqual(outcome['stats']['network_failures'], 2)
        self.assertEqual(self.saved, [])
        self.assertIn(12.0, self.sleeps)  # 两次尝试之间退避，而非 0.7s 硬撞
        self.assertEqual(self.state.trip_count, 1)
        self.assertEqual(self.state.suggested_cooldown_sec, 180)

        before = len(self.calls)
        cooled = self._runner(page_budget=30).run(['001217'])
        self.assertEqual(cooled['status'], 'cooling_down')
        self.assertEqual(len(self.calls), before)

        self.fail_pages = set()
        forced = self._runner(page_budget=30).run(['001217'], force=True)
        self.assertEqual(forced['status'], 'success')
        self.assertEqual(self.saved, [('001217', '2025-12-31')])

    def test_complete_report_is_skipped_without_any_ann_request(self) -> None:
        self.complete_dates = {'2025-12-31'}
        outcome = self._runner(page_budget=30).run(['001513'])
        self.assertEqual(outcome['status'], 'success')
        self.assertEqual(outcome['stats']['complete_skipped'], 1)
        self.assertEqual(outcome['stats']['pages_fetched'], 0)
        self.assertEqual([url for url, _ in self.calls], ['https://api.fund.eastmoney.com/f10/JJGG'])

    def test_partial_pages_never_call_parse_or_save(self) -> None:
        self.fail_pages = {3}
        outcome = self._runner(page_budget=30).run(['001217'])
        self.assertEqual(outcome['status'], 'circuit_open')
        self.assertEqual(outcome['stats']['network_failures'], 2)
        self.assertEqual(outcome['stats']['pages_fetched'], 2)
        self.assertEqual(self.parsed, [])
        self.assertEqual(self.saved, [])
        self.assertEqual(self.store.full_text('AN202601010000000001', 3), '')

    def test_single_transient_disconnect_self_heals(self) -> None:
        original = self._fetch
        attempts = {'n': 0}

        def flaky(url: str, params: dict) -> dict:
            attempts['n'] += 1
            if attempts['n'] == 2:
                raise ConnectionError('transient')
            return original(url, params)

        outcome = self._runner(page_budget=30, fetch_json=flaky).run(['001217'])
        self.assertEqual(outcome['status'], 'success')
        self.assertEqual(outcome['stats']['network_failures'], 1)
        self.assertEqual(self.saved, [('001217', '2025-12-31')])

    def test_escalating_cooldown_on_repeated_trips(self) -> None:
        self.fail_pages = {1}
        first = self._runner(page_budget=30).run(['001217'])
        self.assertEqual(first['status'], 'circuit_open')
        self.assertEqual(ResumeState(self.root / 'state.json').suggested_cooldown_sec, 180)

        second = self._runner(page_budget=30).run(['001217'], force=True)
        self.assertEqual(second['status'], 'circuit_open')
        self.assertEqual(ResumeState(self.root / 'state.json').suggested_cooldown_sec, 360)
        self.assertEqual(ResumeState(self.root / 'state.json').trip_count, 2)

    def test_done_report_not_rewritten_when_core_fields_missing(self) -> None:
        first = self._runner(page_budget=30).run(['001217'])
        self.assertEqual(first['status'], 'success')
        self.assertEqual(len(self.saved), 1)
        calls_after_first = len(self.calls)

        second = self._runner(page_budget=30).run(['001217'])
        self.assertEqual(second['stats']['complete_skipped'], 1)
        self.assertEqual(second['stats']['pages_fetched'], 0)
        self.assertEqual(len(self.saved), 1)
        self.assertEqual(len(self.calls), calls_after_first + 1)  # 仅 JJGG 列表

    def test_illegal_art_code_rejected(self) -> None:
        with self.assertRaises(ValueError):
            self.store.page_path('../escape', 1)

    def test_anchor_excludes_directory_and_plan_uses_anchor_page(self) -> None:
        directory = '重要提示 §8.1 期末基金份额持有人户数 8.3 从业人员持有本开放式基金份额总量区间 目录 58'
        body = '8.1 期末基金份额持有人户数 414,306 户 本基金基金经理持有本开放式基金 10~50 万份'
        self.assertFalse(has_holder_anchor(directory))
        self.assertTrue(has_holder_anchor(body))
        self.assertEqual(dynamic_plan(23, 20), [1, 2, 3, 19, 20, 21])
        self.assertEqual(dynamic_plan(28, 25), [1, 2, 3, 24, 25, 26])
        self.assertEqual(dynamic_plan(18, 16), [1, 2, 3, 15, 16, 17])

    def test_targeted_detects_anchor_from_tail_and_skips_middle_pages(self) -> None:
        def fetch(url: str, params: dict) -> dict:
            self.calls.append((url, dict(params)))
            if 'JJGG' in url:
                return {'Data': []}
            page = int(params['page_index'])
            text = f'第{page}页正文｜' * 300
            if page == 1:
                text = '重要提示 目录 8.1 期末基金份额持有人户数 8.3 本基金基金经理持有 ' + text
            elif page == 20:
                text += '8.1 期末基金份额持有人户数 414,306 户 '
            elif page == 21:
                text += '本基金基金经理持有本开放式基金 10~50 万份 '
            return {'data': {'page_size': 23, 'notice_content': text}}

        runner = self._runner(fetch_json=fetch, page_budget=30)
        outcome = runner.run(['001217'])
        self.assertEqual(outcome['status'], 'success')
        fetched = {int(p['page_index']) for _u, p in self.calls if 'page_index' in p}
        self.assertNotIn(10, fetched)
        self.assertNotIn(15, fetched)
        self.assertIn(1, fetched)
        self.assertIn(20, fetched)
        self.assertIn(21, fetched)
        self.assertLessEqual(len(fetched), 10)
        self.assertEqual(self.saved, [('001217', '2025-12-31')])
        meta = self.store.load_meta('AN202601010000000001')
        self.assertEqual(meta['anchor_page'], 21)
        self.assertEqual(meta['mode'], 'targeted')

    def test_targeted_falls_back_to_full_when_core_field_missing(self) -> None:
        def fetch(url: str, params: dict) -> dict:
            self.calls.append((url, dict(params)))
            if 'JJGG' in url:
                return {'Data': []}
            page = int(params['page_index'])
            text = f'第{page}页正文｜' * 300
            if page == 1:
                text = '重要提示 目录 8.1 期末基金份额持有人户数 ' + text
            elif page == 20:
                text += '8.1 期末基金份额持有人户数 414,306 户 '
            elif page == 21:
                text += '本基金基金经理持有本开放式基金 10~50 万份 '
            return {'data': {'page_size': 23, 'notice_content': text}}

        parses: list[str] = []

        def parse(text: str, title: str, art_code: str) -> dict:
            parses.append(text)
            if len(parses) == 1:
                return {'report_date': '2025-12-31', 'report_title': title, 'art_code': art_code, 'weighted_avg_nav_profit_rate': None}
            return {'report_date': '2025-12-31', 'report_title': title, 'art_code': art_code, 'weighted_avg_nav_profit_rate': 12.34}

        runner = self._runner(
            fetch_json=fetch,
            parse_report=parse,
            page_budget=40,
            needs_full_fallback=lambda row: row is None or row.get('weighted_avg_nav_profit_rate') is None,
        )
        outcome = runner.run(['001217'])
        self.assertEqual(outcome['status'], 'success')
        self.assertEqual(len(parses), 2)
        self.assertGreater(len(parses[1]), len(parses[0]))
        self.assertEqual(self.store.load_meta('AN202601010000000001')['mode'], 'full')
        self.assertEqual(self.saved, [('001217', '2025-12-31')])


if __name__ == '__main__':
    unittest.main()
