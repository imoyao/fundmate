# -*- coding: utf-8 -*-
"""经理对比接入华泰综合评分（#4304）回归网。

判据重点：
1. 有 ``ManagerScore`` htbr 快照 → ``htbr_score`` 出值（percent/rank/peer_count/as_of），
   与 watchlist 卡片同一真相源同一提取口径，**零上游调用**；
2. 缺快照 → 经 ``manager_score.ensure_background_fetch`` 懒加载闸门丢后台线程
   （系统 Key，``usage_ledger`` 管额度），信封 ``score_pending`` 列出经理编码；
3. 近期失败（``FAILURE_TTL`` 内）→ 不重试、不进 pending，页面诚实「—」；
4. 坏 payload / 缺 overall 维度 → 兜底 ``None``，绝不 500。

⚠️ 一律不触网：``manager_score._start_background`` 在本文件内被 monkeypatch 替换。
⚠️ ``_claim``/``_FAILED`` 是模块级全局态：每个用例用**独立经理编码**，杜绝跨用例串味。
"""

from __future__ import annotations

import pytest

from app.services.manager import manager_compare as mc
from app.services.manager import manager_score as ms

HTBR_PAYLOAD = {
    'provider': 'htbr',
    'as_of': '2026-12-25',
    'dimensions': [
        {'key': 'overall', 'label': '综合评分', 'percent': 85.5, 'rank': 12, 'peer_count': 800},
        {'key': 'profitability', 'label': '盈利能力', 'percent': 70.0, 'rank': 100, 'peer_count': 800},
    ],
}


@pytest.fixture(autouse=True)
def _no_background(monkeypatch):
    """后台线程一律替换为记录器：断言「派发谁、用什么 provider」，绝不触网。"""
    started: list = []
    monkeypatch.setattr(
        ms, '_start_background', lambda bind, mgr_code, provider, user_id: started.append((mgr_code, provider))
    )
    yield started


@pytest.fixture(autouse=True)
def _cleanup_globals():
    """兜底清理全局 inflight / 失败态（正常用例自带释放，这里防用例失败后污染后续）。"""
    yield
    for key in list(ms._INFLIGHT):
        if str(key[0]).startswith('m4304'):
            ms._INFLIGHT.pop(key, None)
    for key in list(ms._FAILED):
        if str(key[0]).startswith('m4304'):
            ms._FAILED.pop(key, None)


def _seed_manager(db, code: str):
    from app.domains.funds.models import Manager

    exists = db.query(Manager).filter(Manager.mgr_code == code).first()
    if exists is None:
        db.add(Manager(mgr_code=code, name=f'经理{code[-1].upper()}'))
        db.commit()


def _seed_score(db, mgr_code: str, payload, provider: str = 'htbr'):
    from app.domains.funds.models import ManagerScore

    db.add(ManagerScore(mgr_code=mgr_code, provider=provider, payload_json=payload, as_of='2026-12-25'))
    db.commit()


def _build(db, monkeypatch, codes: str):
    """把持仓 / 代表作 / 风格序列三个重查询替换为空实现：本文件只钉评分块与信封。"""

    def _holdings(_db, mgr_code):
        return {'fund_code': None, 'basis': None, 'empty_reason': None}

    monkeypatch.setattr(mc, 'build_manager_holdings', _holdings)
    monkeypatch.setattr(mc, 'build_manager_representative', lambda _db, _mgr_id: {'fund_code': None})
    monkeypatch.setattr(mc, 'get_fund_style_history', lambda *a, **k: {'points': []})
    return mc.build_manager_compare(db, codes)


def _col(data, mgr_code):
    return next(c for c in data['managers'] if c['mgr_code'] == mgr_code)


# ── 有快照：出值 + 零派发 ──


def test_有快照_出值与watchlist同源(db, monkeypatch, _no_background):
    a, b = 'm4304a', 'm4304b'
    _seed_manager(db, a)
    _seed_manager(db, b)
    _seed_score(db, a, HTBR_PAYLOAD)
    _seed_score(db, b, HTBR_PAYLOAD)
    data = _build(db, monkeypatch, f'MGR_{a.upper()},MGR_{b.upper()}')
    assert _col(data, a)['htbr_score'] == {'percent': 85.5, 'rank': 12, 'peer_count': 800, 'as_of': '2026-12-25'}
    # 两列都有快照走快路径：绝不派发后台
    assert data['score_pending'] == []
    assert _no_background == []


def test_无overall维度_兜底None且派发(db, monkeypatch):
    a, b = 'm4304c', 'm4304d'
    _seed_manager(db, a)
    _seed_manager(db, b)
    _seed_score(db, a, {'provider': 'htbr', 'dimensions': [{'key': 'sharpe', 'percent': 1.0}]})
    data = _build(db, monkeypatch, f'MGR_{a.upper()},MGR_{b.upper()}')
    assert _col(data, a)['htbr_score'] is None
    # 库里有行但没有 overall 维度 → 照样视为缺失，丢后台重取
    assert data['score_pending'] == [a, b]


def test_坏payload_兜底None不500(db, monkeypatch):
    a, b = 'm4304e', 'm4304f'
    _seed_manager(db, a)
    _seed_manager(db, b)
    _seed_score(db, a, ['not-a-dict'])
    data = _build(db, monkeypatch, f'MGR_{a.upper()},MGR_{b.upper()}')
    assert _col(data, a)['htbr_score'] is None
    assert data['score_pending'] == [a, b]


# ── 缺快照：懒加载闸门派发 ──


def test_无快照_派发后台进score_pending(db, monkeypatch, _no_background):
    a, b = 'm4304g', 'm4304h'
    _seed_manager(db, a)
    _seed_manager(db, b)
    data = _build(db, monkeypatch, f'MGR_{a.upper()},MGR_{b.upper()}')
    assert _col(data, b)['htbr_score'] is None
    assert data['score_pending'] == [a, b]
    # 真实闸门（非 mock）：经 _claim 抢占后起后台线程，provider 固定 htbr、系统 Key（user_id=None）
    assert sorted(_no_background) == [(a, 'htbr'), (b, 'htbr')]


def test_近期失败_不重试不进pending(db, monkeypatch, _no_background):
    a, b = 'm4304i', 'm4304j'
    _seed_manager(db, a)
    _seed_manager(db, b)
    # 模拟刚才那次后台拉取失败：失败结论已记入 _FAILED（FAILURE_TTL 内直接复用）
    ms._release((a, 'htbr'), failure=('error', '上游暂不可用'))
    data = _build(db, monkeypatch, f'MGR_{a.upper()},MGR_{b.upper()}')
    assert _col(data, a)['htbr_score'] is None
    # a 近期失败不再重试；b 无失败记录照常派发
    assert data['score_pending'] == [b]
    assert [item for item in _no_background if item[0] == a] == []


def test_派发异常不影响对比主流程(db, monkeypatch):
    a, b = 'm4304k', 'm4304l'
    _seed_manager(db, a)
    _seed_manager(db, b)
    monkeypatch.setattr(ms, 'ensure_background_fetch', lambda *a2, **k: (_ for _ in ()).throw(RuntimeError('boom')))
    data = _build(db, monkeypatch, f'MGR_{a.upper()},MGR_{b.upper()}')
    # 评分派发炸了也不让对比页 500，诚实回空
    assert all(c.get('htbr_score') is None for c in data['managers'])
    assert data['score_pending'] == []
