# -*- coding: utf-8 -*-
"""本地万得系点位兜底的断段判据（#4000 后续）。

核心契约：`index_daily` 同一指数可能混有 `normalized` 窗口起点重置
（2025-09-29 全段回 1000）或 `source`/`price_mode` 切换。详情页阶段收益
若把跨段首尾直接比价，会算出 −99.8% 的假跌幅。本模块只取最新连续段，
且查询只取「日期/收盘/来源/口径」四个必需列，不取整行元数据。
"""

from collections import namedtuple
from datetime import date

from app.domains.indices.models import IndexDaily
from app.services.index import index_local_daily as ild

Row = namedtuple('Row', 'trade_date close source price_mode')


class _FakeQuery:
    def __init__(self, cols, rows):
        self.cols = cols
        self._rows = rows

    def filter(self, *_args):
        return self

    def order_by(self, *_args):
        return self

    def all(self):
        return self._rows


class _FakeDB:
    def __init__(self, rows):
        self.rows = rows
        self.cols = None

    def query(self, *cols):
        self.cols = cols
        return _FakeQuery(cols, self.rows)


def _rows(items):
    return [Row(date.fromisoformat(d), c, s, m) for d, c, s, m in items]


def test_read_local_selects_only_needed_metadata():
    """只取日期/收盘/来源/口径四列，不拉整行。"""
    db = _FakeDB(_rows([('2026-12-22', 5400.0, 'wind', 'raw')]))
    out = ild._read_local(db, '881001')

    assert out == [('2026-12-22', 5400.0)]
    assert db.cols == (IndexDaily.trade_date, IndexDaily.close, IndexDaily.source, IndexDaily.price_mode)


def test_normalized_baseline_reset_drops_old_segment():
    """normalized 窗口起点重置回 1000：只留重置后的最新段，不拼 −99.8% 假跌幅。"""
    db = _FakeDB(
        _rows(
            [
                ('2025-09-26', 523876.6, 'jiucaishuo', 'normalized'),
                ('2025-09-29', 1000.0, 'jiucaishuo', 'normalized'),
                ('2025-09-30', 1000.0, 'jiucaishuo', 'normalized'),
                ('2025-10-09', 998.8, 'jiucaishuo', 'normalized'),
            ]
        )
    )
    out = ild._read_local(db, '8841431')

    assert out == [('2025-09-29', 1000.0), ('2025-09-30', 1000.0), ('2025-10-09', 998.8)]


def test_source_mode_switch_keeps_latest_segment_only():
    """换源到 wind/raw 后只取 raw 段；不会与旧 normalized 段拼接。"""
    db = _FakeDB(
        _rows(
            [
                ('2025-09-26', 523876.6, 'jiucaishuo', 'normalized'),
                ('2025-09-29', 1000.0, 'jiucaishuo', 'normalized'),
                ('2025-09-30', 531115.2912, 'wind', 'raw'),
                ('2026-12-22', 540000.0, 'wind', 'raw'),
            ]
        )
    )
    out = ild._read_local(db, '8841431')

    assert out == [('2025-09-30', 531115.2912), ('2026-12-22', 540000.0)]


def test_same_segment_returns_all_points():
    """同来源同口径且无重置：完整返回，不断段。"""
    items = [(f'2026-12-{d:02d}', 5400.0 + d, 'wind', 'raw') for d in range(1, 6)]
    db = _FakeDB(_rows(items))
    assert ild._read_local(db, '881001') == [(f'2026-12-{d:02d}', 5400.0 + d) for d in range(1, 6)]


def test_fetch_daily_series_uses_latest_segment(monkeypatch):
    """端到端：两路直连空时，本地兜底返回最新连续段。"""
    monkeypatch.setattr(ild.direct_feeds, 'fetch_daily_csindex', lambda code: [])
    monkeypatch.setattr(ild.direct_feeds, 'fetch_daily_tencent', lambda symbol: [])
    monkeypatch.setattr(ild, '_is_wind_catalog', lambda db, code: True)
    db = _FakeDB(
        _rows(
            [
                ('2025-09-26', 523876.6, 'jiucaishuo', 'normalized'),
                ('2025-09-29', 1000.0, 'jiucaishuo', 'normalized'),
                ('2025-10-09', 998.8, 'jiucaishuo', 'normalized'),
            ]
        )
    )
    rows, source = ild.fetch_daily_series(db, '8841431', None)

    assert source == 'index_daily'
    assert rows == [('2025-09-29', 1000.0), ('2025-10-09', 998.8)]
