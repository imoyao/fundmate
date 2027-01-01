# -*- coding: utf-8 -*-
"""详情页冷基金「准备中」判定（#4313）。

三件事：

1. **语义契约**：``perf_backfill_pending`` / ``profile_backfill_pending`` 返回 True =
   「准备中」（数据没到且未被负缓存判死），False = 已就绪 / 确实没有 / 关停。
   关键判据：True **不要求本轮刚派发**——回补在途时后续请求也是 True，否则前端
   轮询在第二次请求就被掐断。
2. **两路互斥**：优先 #4308（``ensure_fund_metrics``，净值+快照一次到位）；未合并
   （ImportError）回退 #2120 单净值路径。用 ``sys.modules`` 注入假模块分别驱动两条
   路径（dev 上 #4308 天然缺席，回退路径不用注入就能测）。
3. **信封透传**：``fund-performance`` 的 insufficient 早退路径与 ``fund-profile``
   都带 ``nav_pending``，且窗口盖住时恒 False。

⚠️ fund_performance / fund_profile 的信封测试沿用本目录既有 mock 体例（MagicMock
db + 模型名分派）；4308 路径测试注入假模块，不碰真实 ``fund_metrics_on_demand``。
"""

from __future__ import annotations

import sys
from datetime import date, timedelta
from unittest.mock import MagicMock

from app.services.fund import fund_nav_on_demand as nav_mod
from app.services.fund.fund_detail_pending import (
    perf_backfill_pending,
    profile_backfill_pending,
)

D0 = date(2025, 1, 1)


def _series(values, start=D0):
    return [(start + timedelta(days=i), v) for i, v in enumerate(values)]


class _Fake4308:
    """假 #4308 模块：enabled / _is_negative / ensure_fund_metrics 三件套可编排。"""

    def __init__(self, *, on=True, negative=False, raise_on_ensure=False):
        self.on = on
        self.negative = negative
        self.raise_on_ensure = raise_on_ensure
        self.ensure_calls: list = []

    def enabled(self):
        return self.on

    def _is_negative(self, code):
        return self.negative

    def ensure_fund_metrics(self, db, code):
        self.ensure_calls.append(code)
        if self.raise_on_ensure:
            raise RuntimeError('boom')
        return True


def _inject_4308(monkeypatch, fake: _Fake4308) -> None:
    monkeypatch.setitem(sys.modules, 'app.services.fund.fund_metrics_on_demand', fake)


def _without_4308(monkeypatch) -> None:
    """模拟 #4308 未落地：sys.modules 置 None 让 ``import`` 抛 ImportError（走回退路径）。

    #4308 合并进 dev 后不能再靠「模块天然缺席」到达回退路径，必须显式注入。
    """
    monkeypatch.setitem(sys.modules, 'app.services.fund.fund_metrics_on_demand', None)


# ── perf_backfill_pending：回退路径（注入「#4308 缺席」） ────────────


def test_perf_回退路径_透传触发器返回值(monkeypatch):
    _without_4308(monkeypatch)
    seen = {}

    def _fake_trigger(code, points, window_start):
        seen['args'] = (code, points, window_start)
        return True

    monkeypatch.setattr(nav_mod, 'maybe_trigger_nav_backfill', _fake_trigger)
    ws = D0 - timedelta(days=100)
    pts = _series([])
    assert perf_backfill_pending(MagicMock(), '000001', points=pts, window_start=ws) is True
    assert seen['args'][0] == '000001'
    assert seen['args'][2] == ws


def test_perf_回退路径_窗口盖住_False(monkeypatch):
    _without_4308(monkeypatch)
    monkeypatch.setattr(nav_mod, 'maybe_trigger_nav_backfill', lambda *a: False)
    # 序列首点早于窗口起点（盖得住）→ 触发器内部判定不触发 → False
    pts = _series([1.0, 1.01])
    assert perf_backfill_pending(MagicMock(), '000001', points=pts, window_start=D0) is False


def test_perf_空码_False():
    assert perf_backfill_pending(MagicMock(), '  ', points=[], window_start=D0) is False


# ── perf_backfill_pending：#4308 路径（注入假模块） ───────────────────


def test_4308路径_窗口盖不住_准备中且派发(monkeypatch):
    fake = _Fake4308()
    _inject_4308(monkeypatch, fake)
    pts = _series([])  # 空序列 = 盖不住任何窗口
    out = perf_backfill_pending(MagicMock(), '000001', points=pts, window_start=D0)
    assert out is True
    assert fake.ensure_calls == ['000001']


def test_4308路径_窗口盖住_False但派发已发生(monkeypatch):
    """窗口盖住 = 数据就绪（False），但快照缺失的焐热派发照发（fire-and-forget）。"""
    fake = _Fake4308()
    _inject_4308(monkeypatch, fake)
    pts = _series([1.0, 1.01], start=D0)  # 首点 = 窗口起点 → 盖住
    out = perf_backfill_pending(MagicMock(), '000001', points=pts, window_start=D0)
    assert out is False
    assert fake.ensure_calls == ['000001']


def test_4308路径_负缓存_确实没有_零派发(monkeypatch):
    fake = _Fake4308(negative=True)
    _inject_4308(monkeypatch, fake)
    out = perf_backfill_pending(MagicMock(), '000001', points=_series([]), window_start=D0)
    assert out is False
    assert fake.ensure_calls == []


def test_4308路径_关停_False(monkeypatch):
    fake = _Fake4308(on=False)
    _inject_4308(monkeypatch, fake)
    out = perf_backfill_pending(MagicMock(), '000001', points=_series([]), window_start=D0)
    assert out is False
    assert fake.ensure_calls == []


def test_4308路径_ensure异常_False(monkeypatch):
    fake = _Fake4308(raise_on_ensure=True)
    _inject_4308(monkeypatch, fake)
    out = perf_backfill_pending(MagicMock(), '000001', points=_series([]), window_start=D0)
    assert out is False


# ── profile_backfill_pending ─────────────────────────────────────────


def test_profile_净值缺失_4308路径_准备中(monkeypatch):
    fake = _Fake4308()
    _inject_4308(monkeypatch, fake)
    assert profile_backfill_pending(MagicMock(), '000001', navs_missing=True) is True
    assert fake.ensure_calls == ['000001']


def test_profile_净值在场_False零派发(monkeypatch):
    fake = _Fake4308()
    _inject_4308(monkeypatch, fake)
    assert profile_backfill_pending(MagicMock(), '000001', navs_missing=False) is False
    assert fake.ensure_calls == []


def test_profile_回退路径_无序列可判_恒False(monkeypatch):
    """回退路径下 profile 场景没有序列/窗口，保持诚实「—」、不派发不报准备中。"""
    _without_4308(monkeypatch)
    called = []
    monkeypatch.setattr(nav_mod, 'maybe_trigger_nav_backfill', lambda *a, **k: called.append(1) or True)
    assert profile_backfill_pending(MagicMock(), '000001', navs_missing=True) is False
    assert called == []


def test_profile_空码_False():
    assert profile_backfill_pending(MagicMock(), '', navs_missing=True) is False


# ── 信封透传（fund-performance / fund-profile） ───────────────────────


class _FundType:
    def __init__(self, name):
        self.name = name


class _Fund:
    def __init__(self, name):
        self.fund_type = _FundType(name)


class _DailyWorth:
    def __init__(self, d, acc_nav):
        self.date = d
        self.acc_nav = acc_nav
        self.unit_nav = None


def _fake_perf_db(daily_rows):
    """test_fund_performance 体例的最小复刻：Fund / DailyWorth 两条查询分派。"""
    db = MagicMock()
    fund_q = MagicMock()
    fund_q.filter.return_value.first.return_value = _Fund('股票型')
    dw_q = MagicMock()
    dw_q.filter.return_value.order_by.return_value.all.return_value = daily_rows

    def _query(model, *rest):
        name = getattr(model, '__name__', '')
        if name == 'Fund':
            return fund_q
        if name == 'DailyWorth':
            return dw_q
        return MagicMock()

    db.query.side_effect = _query
    return db


def test_perf信封_insufficient早退仍带_nav_pending(monkeypatch):
    from app.services.fund import fund_performance as fp
    from app.services.fund.fund_performance import build_fund_performance

    monkeypatch.setattr(fp, 'perf_backfill_pending', lambda *a, **k: True)
    out = build_fund_performance(_fake_perf_db([]), '110020')
    assert out is not None
    assert out['applicable'] is False and out['basis'] == 'insufficient'
    assert out['nav_pending'] is True


def test_perf信封_窗口盖住_nav_pending为False(monkeypatch):
    from app.services.fund import fund_performance as fp
    from app.services.fund.fund_performance import build_fund_performance

    monkeypatch.setattr(fp, 'perf_backfill_pending', lambda *a, **k: False)
    out = build_fund_performance(_fake_perf_db([]), '110020')
    assert out['nav_pending'] is False
