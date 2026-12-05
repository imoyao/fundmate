# -*- coding: utf-8 -*-
"""策略状态快照与跃迁判定单测（#2225 P1 / PRD 5.3 的 8 个「不通知」场景）。

断言口径全部来自设计文档 §4 的判定序列表：
    1 `watch` 短路 → 2 首次出现 → 3 同一份净值 → 4 状态未变 → 5 跨进 reduce/sell
    → 6 其余（buy/hold 变化：不通知但写快照）

序号与 PRD 5.3 的条目号对应，便于逐条勾验收。
"""

from datetime import date

import pytest

from app.domains.strategy.models import StrategySignalState
from app.services.strategy_engine import signal_state as ss

D1 = date(2026, 11, 26)
D2 = date(2026, 11, 27)
D3 = date(2026, 11, 28)
RUN = date(2026, 11, 28)


def _prev(action='hold', changed_on=D1, last_as_of=D1) -> ss.SignalStateRow:
    return ss.SignalStateRow(
        symbol='000300',
        strategy_code='trend_following',
        last_action=action,
        changed_on=changed_on,
        last_as_of=last_as_of,
    )


# ── PRD 5.3-1：同一状态持续 → 0 条 ─────────────────────────────────────────


def test_prd_5_3_1_same_action_notifies_nothing_but_advances_as_of():
    """`reduce` 持续 10 天 → 0 条；快照只推进 last_as_of，changed_on 不动。"""
    d = ss.decide_transition(prev=_prev('reduce', changed_on=D1, last_as_of=D1), action='reduce', as_of=D2, run_day=D2)
    assert d.should_notify is False
    assert d.write_state is True
    assert d.resolved_action == 'reduce'
    # 起始日不能被「状态没变」的推进刷新，否则页面上的「自 X 日起」永远是今天
    assert d.changed_on == D1
    assert d.skip_reason == ss.SKIP_UNCHANGED


# ── PRD 5.3-2：buy ↔ hold → 0 条 ──────────────────────────────────────────


@pytest.mark.parametrize(('prev_action', 'action'), [('buy', 'hold'), ('hold', 'buy')])
def test_prd_5_3_2_buy_hold_swings_never_notify(prev_action, action):
    d = ss.decide_transition(prev=_prev(prev_action), action=action, as_of=D2, run_day=D2)
    assert d.should_notify is False
    assert d.write_state is True
    assert d.skip_reason == ss.SKIP_NOT_ALERT_ACTION


# ── PRD 5.3-3 / 验收 5：从 reduce/sell 回到 hold/buy → 0 条但必须写快照 ────


@pytest.mark.parametrize(('prev_action', 'action'), [('reduce', 'hold'), ('sell', 'hold'), ('sell', 'buy')])
def test_prd_5_3_3_recovery_notifies_nothing_but_updates_snapshot(prev_action, action):
    """回到安全区不通知，但**必须**把快照更新为 hold/buy。

    否则「sell → hold → 又 reduce」的第三次会被当成「一直没变」而漏报（验收 5）。
    """
    d = ss.decide_transition(prev=_prev(prev_action), action=action, as_of=D2, run_day=D2)
    assert d.should_notify is False
    assert d.write_state is True, '恢复不通知，但快照必须前进——否则下次再跌回会被吞掉'
    assert d.resolved_action == action
    assert d.changed_on == D2


# ── PRD 5.3-4 / 验收 6：首次出现 → 只落基线 ────────────────────────────────


def test_prd_5_3_4_first_seen_only_seeds_baseline():
    d = ss.decide_transition(prev=None, action='reduce', as_of=D1, run_day=D1)
    assert d.should_notify is False, '没有「上次」就不存在跃迁，首次不得提醒'
    assert d.write_state is True
    assert d.resolved_action == 'reduce'
    assert d.changed_on == D1
    assert d.skip_reason == ss.SKIP_FIRST_SEEN


# ── PRD 5.3-5 / 验收 7：watch 不参与判定、不覆盖快照 ────────────────────────


def test_prd_5_3_5_watch_never_writes_nor_notifies():
    """进入 watch 不通知；更关键的是**不覆盖**已有快照。"""
    with_prev = ss.decide_transition(prev=_prev('reduce'), action='watch', as_of=D2, run_day=D2)
    assert (with_prev.should_notify, with_prev.write_state) == (False, False)
    assert with_prev.skip_reason == ss.SKIP_WATCH

    without_prev = ss.decide_transition(prev=None, action='watch', as_of=D2, run_day=D2)
    assert (without_prev.should_notify, without_prev.write_state) == (False, False), 'watch 也不该落基线'


def test_prd_5_3_5_leaving_watch_notifies_nothing():
    """长期 watch 后第一次真正判定：快照里没有记录 ⇒ 按「首次」处理，仍不通知。"""
    d = ss.decide_transition(prev=None, action='sell', as_of=D2, run_day=D2)
    assert d.should_notify is False
    assert d.write_state is True


# ── PRD 5.3-8 / 验收 4、8：同一份净值不重复判定（`>=` 不是 `==`）───────────


def test_prd_5_3_8_same_as_of_skips_whole_round():
    d = ss.decide_transition(prev=_prev('hold', last_as_of=D2), action='reduce', as_of=D2, run_day=D2)
    assert d.should_notify is False
    assert d.write_state is False, '同一份净值不重新判定，也不写快照'
    assert d.skip_reason == ss.SKIP_SAME_AS_OF


def test_last_as_of_uses_greater_equal_not_equal():
    """快照的 last_as_of **更新**于 signal.as_of（净值回退一格）时也要跳过。

    用 `==` 漏掉这一档，一次数据源回退就会重放一遍昨天的跃迁提醒。
    """
    d = ss.decide_transition(prev=_prev('hold', last_as_of=D3), action='reduce', as_of=D2, run_day=D3)
    assert d.should_notify is False
    assert d.write_state is False
    assert d.skip_reason == ss.SKIP_SAME_AS_OF


# ── 验收 2/3：跨进 reduce / sell → 1 条 ────────────────────────────────────


@pytest.mark.parametrize('action', ['reduce', 'sell'])
def test_entering_alert_zone_notifies(action):
    d = ss.decide_transition(prev=_prev('hold', changed_on=D1, last_as_of=D1), action=action, as_of=D2, run_day=D2)
    assert d.should_notify is True
    assert d.write_state is True
    assert d.resolved_action == action
    assert d.changed_on == D2
    assert d.skip_reason is None


def test_reduce_to_sell_notifies_again():
    """`reduce` → `sell` 是两次不同的跃迁，第二次仍要提醒（状态确实变了）。"""
    d = ss.decide_transition(prev=_prev('reduce', last_as_of=D1), action='sell', as_of=D2, run_day=D2)
    assert d.should_notify is True


def test_unknown_action_is_treated_as_watch():
    """未登记动作（未来新增策略的脏值）一律按 watch 处理：不写库、不通知。"""
    d = ss.decide_transition(prev=_prev('hold'), action='moon', as_of=D2, run_day=D2)
    assert (d.should_notify, d.write_state) == (False, False)


# ── 仓储：写入 / 读取 / 唯一键 / 模块级铁律 ───────────────────────────────


def _seed_state(db, family_id=1, symbol='000300', action='hold', changed_on=D1, last_as_of=D1):
    db.add(
        StrategySignalState(
            family_id=family_id,
            symbol=symbol,
            strategy_code='trend_following',
            last_action=action,
            changed_on=changed_on,
            last_as_of=last_as_of,
        )
    )
    db.flush()


def test_load_states_batch_reads_only_requested_keys(app, db):
    _seed_state(db, symbol='000300')
    _seed_state(db, symbol='110020', action='reduce')
    _seed_state(db, family_id=2, symbol='000300', action='sell')

    states = ss.load_states(db, 1, [('000300', 'trend_following'), ('999999', 'trend_following')])
    assert set(states) == {('000300', 'trend_following')}
    assert states[('000300', 'trend_following')].last_action == 'hold'
    # 家庭隔离：同一个 symbol 在别家是另一个状态
    assert ss.load_states(db, 2, [('000300', 'trend_following')])[('000300', 'trend_following')].last_action == 'sell'
    assert ss.load_states(db, 1, []) == {}


def test_upsert_state_inserts_then_updates(app, db):
    assert (
        ss.upsert_state(
            db,
            1,
            symbol='000300',
            strategy_code='trend_following',
            action='hold',
            changed_on=D1,
            as_of=D1,
        )
        == 'inserted'
    )
    assert (
        ss.upsert_state(
            db,
            1,
            symbol='000300',
            strategy_code='trend_following',
            action='reduce',
            changed_on=D2,
            as_of=D2,
        )
        == 'updated'
    )
    assert (
        ss.upsert_state(
            db,
            1,
            symbol='000300',
            strategy_code='trend_following',
            action='reduce',
            changed_on=D2,
            as_of=D2,
        )
        == 'unchanged'
    )

    row = db.query(StrategySignalState).filter(StrategySignalState.family_id == 1).one()
    assert (row.last_action, row.changed_on, row.last_as_of) == ('reduce', D2, D2)


def test_upsert_state_rejects_watch(app, db):
    """`watch` 永不入表：写库入口自己也要拦，不能只靠判定函数。"""
    with pytest.raises(ValueError, match='watch'):
        ss.upsert_state(
            db, 1, symbol='000300', strategy_code='trend_following', action='watch', changed_on=D1, as_of=D1
        )


def test_apply_state_writes_counts_real_changes(app, db):
    _seed_state(db, symbol='000300', action='hold')
    keys = [('000300', 'trend_following'), ('110020', 'trend_following')]
    rows = ss.load_state_rows(db, 1, keys)
    written = ss.apply_state_writes(
        db,
        1,
        [
            {'symbol': '000300', 'strategy_code': 'trend_following', 'action': 'reduce', 'changed_on': D2, 'as_of': D2},
            {'symbol': '110020', 'strategy_code': 'trend_following', 'action': 'buy', 'changed_on': D2, 'as_of': D2},
        ],
        rows=rows,
    )
    assert written == 2
    by_symbol = {r.symbol: r.last_action for r in db.query(StrategySignalState).all()}
    assert by_symbol == {'000300': 'reduce', '110020': 'buy'}


def test_attach_state_since_injects_changed_on(app, db):
    _seed_state(db, symbol='000300', action='reduce', changed_on=D2)
    data = {
        'items': [
            {'symbol': '000300', 'signals': [{'strategy_code': 'trend_following', 'action': 'reduce'}]},
            {'symbol': '110020', 'signals': [{'strategy_code': 'trend_following', 'action': 'watch'}]},
        ]
    }
    out = ss.attach_state_since(db, 1, data)
    assert out['items'][0]['signals'][0]['state_since'] == D2.isoformat()
    # 没有快照就是 null——不猜一个起始日出来
    assert out['items'][1]['signals'][0]['state_since'] is None


def test_last_actions_excludes_watch():
    assert 'watch' not in ss.LAST_ACTIONS
    assert ss.ALERT_ACTIONS == frozenset({'reduce', 'sell'})
