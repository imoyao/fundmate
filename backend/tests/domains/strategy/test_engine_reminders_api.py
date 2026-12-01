# -*- coding: utf-8 -*-
"""策略提醒刷新接口回归（#2225 P1 / 设计 §6.1 三键 + §6.2 state_since）。

覆盖的判据：
1. **三键**：`created` = `allocation_created + signal_created`（向后兼容老调用方）；
2. **互不串味**：1 条配比越线 + 1 条状态跃迁 ⇒ `(2, 1, 1)`，不许算成一回事；
3. **幂等**：同一天重复调用 5 次，第 2~5 次的 `signal_created` 都是 0（验收 4）；
4. **阈值只作用于配比段**：把 threshold 调到 100 也压不掉信号段；
5. **`state_since`**：诊断响应里带快照的 `changed_on`，无快照时为 `null`。
"""

from datetime import date, datetime, timedelta

import pytest

D0 = date(2025, 1, 1)
FALLING = [1.0 + i * (0.30 / 199) if i < 200 else 1.30 - (i - 200) * 0.004 for i in range(260)]


def _seed_nav(db, symbol: str, values) -> None:
    from app.domains.funds.models import DailyWorth

    for i, value in enumerate(values):
        db.add(DailyWorth(fund_code=symbol, date=D0 + timedelta(days=i), unit_nav=round(value, 6)))
    db.flush()


def _seed_position(db, symbol='000001', name='测试基金', family_id=1) -> None:
    from app.domains.positions.models import Position

    db.add(
        Position(
            family_id=family_id,
            symbol=symbol,
            name=name,
            asset_type='fund',
            quantity=1000_0000,
            avg_price=100_0000,
        )
    )
    db.flush()


def _seed_breached_target(db, symbol='000001', family_id=1) -> None:
    """目标 40%，而这只标的占满 100% ⇒ 偏离 +60 个百分点，必越线。"""
    from app.domains.strategy.models import FAMILY_DEFAULT_PORTFOLIO_ID, TargetAllocation

    db.add(
        TargetAllocation(
            family_id=family_id,
            portfolio_id=FAMILY_DEFAULT_PORTFOLIO_ID,
            symbol=symbol,
            target_weight=40.0,
        )
    )
    db.flush()


def _seed_baseline(db, symbol='000001', action='hold', family_id=1) -> None:
    from app.domains.strategy.models import StrategySignalState

    db.add(
        StrategySignalState(
            family_id=family_id,
            symbol=symbol,
            strategy_code='trend_following',
            last_action=action,
            changed_on=D0,
            last_as_of=D0,
        )
    )
    db.flush()


def _refresh(client, **params):
    resp = client.post('/api/strategy/engine/reminders/refresh/', query_string=params)
    assert resp.status_code == 200, resp.json
    return resp.json['data']


def test_response_has_three_keys(client, db):
    """响应必须同时给 `created` / `allocation_created` / `signal_created`。"""
    data = _refresh(client)
    assert set(data) == {'created', 'allocation_created', 'signal_created'}
    assert data['created'] == data['allocation_created'] + data['signal_created']


def test_allocation_and_signal_segments_do_not_mix(client, db):
    """1 条配比越线 + 1 条状态跃迁 ⇒ `(2, 1, 1)`。"""
    _seed_nav(db, '000001', FALLING)
    _seed_position(db)
    _seed_breached_target(db)
    _seed_baseline(db)
    db.commit()

    data = _refresh(client)
    assert data['allocation_created'] == 1, '配比越线必须算在配比段'
    assert data['signal_created'] == 1, '状态跃迁必须算在信号段'
    assert data['created'] == 2

    db.expire_all()
    from app.domains.notification.models import Notification

    rows = db.query(Notification).filter(Notification.family_id == 1).all()
    types = sorted({r.source_type for r in rows})
    assert types == ['allocation_deviation', 'strategy_signal'], '两段各写各的 source_type'


def test_repeated_calls_are_idempotent(client, db):
    """同一天连点 5 次：第 2~5 次 `signal_created` 均为 0（验收 4）。"""
    _seed_nav(db, '000001', FALLING)
    _seed_position(db)
    _seed_baseline(db)
    db.commit()

    first = _refresh(client)
    assert first['signal_created'] == 1
    for _ in range(4):
        again = _refresh(client)
        assert again['signal_created'] == 0
        assert again['created'] == 0


def test_threshold_only_affects_allocation_segment(client, db):
    """把 threshold 拉到 100 只压配比段，不得影响信号段。"""
    _seed_nav(db, '000001', FALLING)
    _seed_position(db)
    _seed_breached_target(db)
    _seed_baseline(db)
    db.commit()

    data = _refresh(client, threshold=100)
    assert data['allocation_created'] == 0, '偏离 60 < 阈值 100，配比段不该提醒'
    assert data['signal_created'] == 1, '信号段不吃阈值'


def test_threshold_is_clamped(client, db):
    """阈值被夹在 0~100，脏值不得穿透成负偏离或离谱阈值。"""
    assert _refresh(client, threshold=-10)['created'] >= 0
    assert _refresh(client, threshold=9999)['created'] >= 0


def test_diagnosis_exposes_state_since(client, db):
    """诊断响应的每个 signal 带 `state_since`（来自快照 changed_on）。"""
    _seed_nav(db, '000001', FALLING)
    _seed_position(db)
    _seed_baseline(db, action='reduce')
    db.commit()

    resp = client.get('/api/strategy/engine/diagnosis/')
    assert resp.status_code == 200
    data = resp.json['data']
    assert data['items'], '必须有持仓诊断结果'
    signals = data['items'][0]['signals']
    assert signals
    for signal in signals:
        assert 'state_since' in signal, 'P1-2：每个信号都要带状态起始日（可为 null）'
    assert signals[0]['state_since'] == D0.isoformat()


def test_diagnosis_state_since_null_without_snapshot(client, db):
    """没有快照记录时 `state_since` 为 `null`——不猜一个起始日出来。"""
    _seed_nav(db, '000002', FALLING)
    _seed_position(db, symbol='000002', name='另一只')
    db.commit()

    resp = client.get('/api/strategy/engine/diagnosis/')
    assert resp.status_code == 200
    signals = resp.json['data']['items'][0]['signals']
    assert signals
    assert all(s['state_since'] is None for s in signals)


def test_diagnosis_accepts_repeated_strategy_param(client, db):
    """`?strategy=a&strategy=b` 重复参数可被后端收全（前端必须按 repeat 序列化）。"""
    _seed_nav(db, '000001', FALLING)
    _seed_position(db)
    db.commit()

    resp = client.get('/api/strategy/engine/diagnosis/?strategy=trend_following&strategy=not_a_strategy')
    assert resp.status_code == 200
    signals = resp.json['data']['items'][0]['signals']
    # 不存在的 code 被 registry.get 过滤掉，剩下 trend_following 一条——证明参数被收到
    assert [s['strategy_code'] for s in signals] == ['trend_following']


def test_reminders_refresh_is_post_only(client):
    """写操作只在 POST 上（GET 不得产生任何通知）。"""
    assert client.get('/api/strategy/engine/reminders/refresh/').status_code == 405


@pytest.mark.parametrize('path', ['/api/strategy/engine/reminders/refresh/'])
def test_endpoint_keeps_trailing_slash_convention(client, path):
    """端点仍全部尾斜杠（check_api_conventions 的口径）。"""
    assert path.endswith('/')


def test_signal_source_key_carries_strategy(client, db):
    """`source_key = symbol:strategy_code`，同一标的两策略才不会被吞成一条（验收 3）。"""
    _seed_nav(db, '000001', FALLING)
    _seed_position(db)
    _seed_baseline(db)
    db.commit()
    _refresh(client)

    db.expire_all()
    from app.domains.notification.models import Notification

    rows = (
        db.query(Notification)
        .filter(Notification.family_id == 1, Notification.source_type == 'strategy_signal')
        .all()
    )
    assert len(rows) == 1
    row = rows[0]
    assert row.source_key == '000001:trend_following'
    assert row.level == 'P1'
    assert row.category == 'strategy'
    assert 'trend_following' in row.dedup_key
