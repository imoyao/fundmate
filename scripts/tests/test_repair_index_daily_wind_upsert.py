# -*- coding: utf-8 -*-
"""`repair_index_daily_wind_upsert` 幂等覆盖单测（#4000）。"""

import datetime as dt
import pathlib
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import repair_index_daily_wind_upsert as repair  # noqa: E402


class RepairIndexDailyWindUpsertTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = sqlite3.connect(str(pathlib.Path(self.tmp.name) / 'test.db'))
        self.db.execute(
            'create table index_daily ('
            ' index_code text, trade_date text, close real, ret_pct real,'
            ' source text, price_mode text,'
            ' primary key (index_code, trade_date))'
        )
        self.db.executemany(
            'insert into index_daily values (?, ?, ?, null, ?, ?)',
            [
                ('8841431.WI', '2026-12-19', 1000.0, 'jiucaishuo', 'normalized'),
                ('8841431.WI', '2026-12-20', 500.0, 'wind', 'raw'),
                ('000001.SH', '2026-12-19', 3300.0, 'tencent', 'raw'),
            ],
        )
        self.db.commit()
        self.rows = [
            {'trade_date': dt.date(2026, 12, 19), 'close': 555.1},
            {'trade_date': dt.date(2026, 12, 20), 'close': 9999.0},
            {'trade_date': dt.date(2026, 12, 21), 'close': 557.3},
        ]

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def test_plan_distinguishes_wrong_value_existing_and_missing(self):
        updates, inserts, keep = repair.plan_for_code(self.db, '8841431.WI', self.rows)
        self.assertEqual(len(updates), 1)
        self.assertEqual(updates[0][0], 555.1)
        self.assertEqual(len(inserts), 1)
        self.assertEqual(inserts[0][1], '2026-12-21')
        self.assertEqual(keep, 1)

    def test_upsert_overwrites_wrong_rows_only_and_is_idempotent(self):
        updated, inserted = repair.upsert(self.db, {'8841431.WI': self.rows})
        self.assertEqual((updated, inserted), (1, 1))

        got = {
            (code, day): (close, source, mode)
            for code, day, close, source, mode in self.db.execute(
                'select index_code, trade_date, close, source, price_mode from index_daily'
            )
        }
        self.assertEqual(got[('8841431.WI', '2026-12-19')], (555.1, 'wind', 'raw'))
        self.assertEqual(got[('8841431.WI', '2026-12-20')], (500.0, 'wind', 'raw'))
        self.assertEqual(got[('8841431.WI', '2026-12-21')], (557.3, 'wind', 'raw'))
        self.assertEqual(got[('000001.SH', '2026-12-19')], (3300.0, 'tencent', 'raw'))
        self.assertEqual(self.db.execute('select count(*) from index_daily').fetchone()[0], 4)

        self.assertEqual(repair.upsert(self.db, {'8841431.WI': self.rows}), (0, 0))


if __name__ == '__main__':
    unittest.main()
