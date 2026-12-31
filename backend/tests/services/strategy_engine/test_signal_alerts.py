# -*- coding: utf-8 -*-
"""策略状态跃迁的消息生产单测（#2225 P1 / PRD 五、验收 3 / 15）。

三类断言：
1. **消息字段逐项**：标题含标的名与策略名、正文含 `as_of` / 前后状态 /「不是买卖建议」；
2. **一个标的两策略 = 两条**：`source_key` / `dedup_key` 都带策略维度，
   不得被吞成一条（验收 3）；
3. **同一 key 的重复候选只留一条**：多账户持同一标的会产出两条一模一样的
   `dedup_key`，一起写会撞唯一约束把整批回滚。
"""

from datetime import date

from app.core.notification_categories import NotificationCategory, NotificationSourceType
from app.domains.notification.models import Notification
from app.domains.strategy.models import StrategySignalState
from app.services.strategy_engine import signal_alerts as sa
from app.services.strategy_engine.signal_state import (
    SignalStateRow,
    TransitionDecision,
)

D0 = date(2026, 11, 20)
D1 = date(2026, 11, 28)


def _notify_decision(action='reduce', changed_on=D1) -> TransitionDecision:
    return TransitionDecision(
        should_notify=True,
        write_state=True,
        resolved_action=action,
        changed_on=changed_on,
        skip_reason=None,
    )


def _skip_decision(action='hold') -> TransitionDecision:
    return TransitionDecision(
        should_notify=False,
        write_state=True,
        resolved_action=action,
        changed_on=D1,
        skip_reason='not_alert_action',
    )


def _state(action='hold') -> SignalStateRow:
    return SignalStateRow(
        symbol='000300',
        strategy_code='trend_following',
        last_action=action,
        changed_on=D0,
        last_as_of=D0,
    )


def _item(signals, symbol='000300', name='沪深300') -> dict:
    return {'symbol': symbol, 'name': name, 'signals': signals}


def _signal(code='trend_following', action='reduce', as_of='2026-11-28', symbol='000300') -> dict:
    return {'strategy_code': code, 'action': action, 'as_of': as_of, 'symbol': symbol}


# ── 消息字段（验收 15）────────────────────────────────────────────────────


def test_build_signal_message_fields():
    """标题含标的名 + 策略名 + 目标状态（显示名）；正文含 as_of、前后状态与合规声明。"""
    title, body = sa.build_signal_message(
        name='沪深300',
        symbol='000300',
        strategy_name='趋势跟踪',
        from_action='hold',
        to_action='reduce',
        as_of=D1,
    )
    assert title == '趋势跟踪：沪深300 跌破短期线、趋势走弱'
    assert '按 2026-11-28 的净值判定' in body
    assert '沪深300（000300）' in body
    assert '「趋势跟踪」规则下' in body
    assert '由「站上短期线、趋势待确认」变为「跌破短期线、趋势走弱」' in body
    # 规则解释（与页面 ACTION_EXPLAINS 同一句）必须带出来，用户才能自己复算
    assert '跌破 20 日线仍在 60 日线上，或连续跌破 60 日线未满 5 日' in body
    assert '不是买卖建议' in body
    assert '同一状态持续期间不再重复提醒' in body
    # 页面指路：消息点不进去时，至少告诉用户去哪看现场
    assert '「策略配置」页查看' in body
    # 列宽约束：title 120 / body 500
    assert len(title) <= 120
    assert len(body) <= 500


def test_build_signal_message_carries_nav_and_slow_ma():
    """带 metrics 时正文写出净值与最长均线两个数——用户能拿页面上的数字对上。"""
    title, body = sa.build_signal_message(
        name='中证500',
        symbol='000905',
        strategy_name='趋势跟踪',
        from_action='reduce',
        to_action='sell',
        as_of=D1,
        facts=' 1.1234（60 日线 1.1567）',
    )
    assert '按 2026-11-28 的净值 1.1234（60 日线 1.1567）' in body
    # 带 facts 时不再出现「净值判定」这种不含数字的句式
    assert '净值判定' not in body
    assert '净值连续 5 日低于 60 日线，该规则认定原趋势结束' in body
    assert len(body) <= 500


def test_nav_facts_picks_longest_window_and_rejects_dirty_values():
    """`_nav_facts`：取最大窗口的均线；缺净值/全脏值返回空串，不渲染任何数字。"""
    assert sa._nav_facts({'nav': 1.1234, 'ma20': 1.2, 'ma60': 1.1567}) == ' 1.1234（60 日线 1.1567）'
    # 只有净值、没有任何均线：仍给出净值，但不说「X 日线」
    assert sa._nav_facts({'nav': 1.1234}) == ' 1.1234'
    # 脏值：bool 是 int 子类，最容易被静默渲染成 1.0000
    assert sa._nav_facts({'nav': True, 'ma60': 1.1567}) == ''
    assert sa._nav_facts({'nav': '1.12', 'ma60': 1.1567}) == ''
    assert sa._nav_facts({'nav': 1.1234, 'ma60': True}) == ' 1.1234'
    assert sa._nav_facts(None) == ''
    assert sa._nav_facts({}) == ''


def test_sell_title_uses_display_name_not_contract_word():
    """标题用显示名「跌破长期线」，不是契约词「离场区间」（后者页面搜不到）。"""
    title, body = sa.build_signal_message(
        name='中证500',
        symbol='000905',
        strategy_name='趋势跟踪',
        from_action='reduce',
        to_action='sell',
        as_of=D1,
    )
    assert title == '趋势跟踪：中证500 跌破长期线'
    assert '离场区间' not in title and '离场区间' not in body
    assert '由「跌破短期线、趋势走弱」变为「跌破长期线」' in body


def test_build_signal_message_falls_back_to_symbol_when_name_missing():
    """没有名称的老持仓：退回 symbol，不拼出「（）：」这种残句。"""
    title, body = sa.build_signal_message(
        name='',
        symbol='000300',
        strategy_name='趋势跟踪',
        from_action='hold',
        to_action='reduce',
        as_of=D1,
    )
    assert '000300' in title
    assert '（）：' not in body
    assert '（）' not in body


def test_message_has_no_imperative_wording():
    """禁词 grep（PRD 5.3 / 7.14）：产物里命中 0。"""
    title, body = sa.build_signal_message(
        name='沪深300',
        symbol='000300',
        strategy_name='趋势跟踪',
        from_action='hold',
        to_action='sell',
        as_of=D1,
    )
    for banned in ('建议买入', '建议卖出', '应该买', '应该卖', '赶紧', '赶快'):
        assert banned not in title
        assert banned not in body


# ── 一个标的两策略 = 两条（验收 3）─────────────────────────────────────────


def test_two_strategies_on_same_symbol_yield_two_candidates():
    """同一标的被两个策略判为 reduce ⇒ 2 条候选，`dedup_key` 不同。"""
    states = {
        ('000300', 'trend_following'): _state('hold'),
        ('000300', 'swing_trading'): SignalStateRow(
            symbol='000300',
            strategy_code='swing_trading',
            last_action='hold',
            changed_on=D0,
            last_as_of=D0,
        ),
    }
    decisions = {
        ('000300', 'trend_following'): _notify_decision(),
        ('000300', 'swing_trading'): _notify_decision(),
    }
    items = [
        _item(
            [
                _signal('trend_following'),
                _signal('swing_trading'),
            ]
        )
    ]
    candidates = sa.collect_transitions(
        items=items,
        decisions=decisions,
        states=states,
        strategy_names={'trend_following': '趋势跟踪', 'swing_trading': '波段交易'},
        run_day=D1,
    )
    assert len(candidates) == 2, '两个策略必须是两条，不得被吞成一条'
    keys = {c['dedup_key'] for c in candidates}
    assert len(keys) == 2
    assert {c['source_key'] for c in candidates} == {'000300:trend_following', '000300:swing_trading'}
    assert all(c['dedup_key'].endswith('2026-11-28') for c in candidates)
    assert all(c['level'] == 'P1' for c in candidates)
    assert all(c['category'] == NotificationCategory.STRATEGY.value for c in candidates)
    assert all(c['source_type'] == NotificationSourceType.STRATEGY_SIGNAL.value for c in candidates)
    # 标题必须带各自的策略名且用各自策略文案，否则两条消息看起来一模一样/张冠李戴
    titles = {c['title'] for c in candidates}
    assert titles == {
        '趋势跟踪：沪深300 跌破短期线、趋势走弱',
        '波段交易：沪深300 高于区间上沿',
    }


def test_duplicate_signal_for_same_key_is_deduped():
    """同一标的多账户 ⇒ 两条一模一样的信号，候选只留一条（否则撞唯一约束整批回滚）。"""
    decisions = {('000300', 'trend_following'): _notify_decision()}
    states = {('000300', 'trend_following'): _state('hold')}
    items = [_item([_signal()]), _item([_signal()])]
    candidates = sa.collect_transitions(
        items=items,
        decisions=decisions,
        states=states,
        strategy_names={'trend_following': '趋势跟踪'},
        run_day=D1,
    )
    assert len(candidates) == 1


def test_non_notifying_decisions_produce_nothing():
    """持续状态 / 回到安全区 / watch 都不产生候选。"""
    decisions = {('000300', 'trend_following'): _skip_decision()}
    states = {('000300', 'trend_following'): _state('hold')}
    candidates = sa.collect_transitions(
        items=[_item([_signal(action='hold')])],
        decisions=decisions,
        states=states,
        strategy_names={'trend_following': '趋势跟踪'},
        run_day=D1,
    )
    assert candidates == []


def test_missing_decision_or_state_is_skipped():
    """拿不到判定 / 拿不到旧值 ⇒ 不造消息（不猜一个「由 X 变为」出来）。"""
    items = [_item([_signal()])]
    assert sa.collect_transitions(items=items, decisions={}, states={}, strategy_names={}, run_day=D1) == []
    assert (
        sa.collect_transitions(
            items=items,
            decisions={('000300', 'trend_following'): _notify_decision()},
            states={},
            strategy_names={},
            run_day=D1,
        )
        == []
    )


# ── refresh_signal_alerts 的编排与计数 ────────────────────────────────────


def _seed_baseline(db, family_id=1, symbol='000300', code='trend_following', action='hold'):
    db.add(
        StrategySignalState(
            family_id=family_id,
            symbol=symbol,
            strategy_code=code,
            last_action=action,
            changed_on=D0,
            last_as_of=D0,
        )
    )
    db.flush()


def test_refresh_with_explicit_data_creates_notifications(app, db):
    """传入现成诊断结果时不重复查持仓，直接判定 + 写入。"""
    _seed_baseline(db)
    data = {'items': [_item([_signal()])]}

    result = sa.refresh_signal_alerts(db, 1, data=data, run_day=D1)

    assert result == {'created': 1, 'skipped_same_asof': 0, 'states_written': 1}
    rows = db.query(Notification).filter(Notification.family_id == 1).all()
    assert len(rows) == 1
    assert rows[0].dedup_key == 'strategy_signal:000300:trend_following:2026-11-28'
    state = db.query(StrategySignalState).filter(StrategySignalState.family_id == 1).one()
    assert (state.last_action, state.changed_on, state.last_as_of) == ('reduce', D1, D1)


def test_refresh_with_empty_items_returns_zeros(app, db):
    """空持仓直接返回全 0，不重复查 holdings。"""
    assert sa.refresh_signal_alerts(db, 1, data={'items': []}, run_day=D1) == {
        'created': 0,
        'skipped_same_asof': 0,
        'states_written': 0,
    }


def test_refresh_is_idempotent_on_same_as_of(app, db):
    """同一份净值第二轮：不判定、不写入、计数落在 `skipped_same_asof`。"""
    _seed_baseline(db)
    data = {'items': [_item([_signal()])]}
    first = sa.refresh_signal_alerts(db, 1, data=data, run_day=D1)
    assert first['created'] == 1

    second = sa.refresh_signal_alerts(db, 1, data=data, run_day=D1)
    assert second['created'] == 0
    assert second['states_written'] == 0
    assert second['skipped_same_asof'] == 1
    assert db.query(Notification).filter(Notification.family_id == 1).count() == 1


def test_refresh_seeds_baseline_on_first_run(app, db):
    """首次运行：0 条通知，但快照落基线（验收 6）。"""
    data = {'items': [_item([_signal()])]}
    result = sa.refresh_signal_alerts(db, 1, data=data, run_day=D1)
    assert result['created'] == 0
    assert result['states_written'] == 1
    assert db.query(Notification).filter(Notification.family_id == 1).count() == 0


def test_refresh_writes_notification_before_snapshot(app, db, monkeypatch):
    """顺序不可换：先 `emit_many` 后 `upsert`（设计 §2.3）。

    若先推快照，一旦有人在中间插了 `commit()`，「快照已前进、消息没写」会让这次跃迁
    永久消失。这里通过记录调用顺序钉住。
    """
    order: list[str] = []
    real_emit = sa.emit_many
    real_apply = sa.apply_state_writes

    def spy_emit(*args, **kwargs):
        order.append('emit')
        return real_emit(*args, **kwargs)

    def spy_apply(*args, **kwargs):
        order.append('state')
        return real_apply(*args, **kwargs)

    monkeypatch.setattr(sa, 'emit_many', spy_emit)
    monkeypatch.setattr(sa, 'apply_state_writes', spy_apply)

    _seed_baseline(db)
    sa.refresh_signal_alerts(db, 1, data={'items': [_item([_signal()])]}, run_day=D1)
    assert order == ['emit', 'state']


def test_refresh_never_commits(app, db, monkeypatch):
    """服务层禁止 commit：提交权只在请求收尾 / job 手里。"""
    called = {'commit': 0}
    real_commit = db.commit

    def spy_commit():
        called['commit'] += 1
        return real_commit()

    monkeypatch.setattr(db, 'commit', spy_commit)
    _seed_baseline(db)
    sa.refresh_signal_alerts(db, 1, data={'items': [_item([_signal()])]}, run_day=D1)
    assert called['commit'] == 0


# ── 常量与命名（跨文件约定）───────────────────────────────────────────────


def test_module_constants_match_design():
    assert sa.SOURCE_TYPE == 'strategy_signal'
    assert sa.REMINDER_LEVEL == 'P1'
    assert sa.ACTION_LABELS == {
        'buy': '买入区间',
        'hold': '持有区间',
        'reduce': '减仓区间',
        'sell': '离场区间',
        'watch': '观望',
    }
    # 消息用的是显示名（与前端 ACTION_DISPLAY/ACTION_EXPLAINS 逐字一致，由跨语言测试钉住）
    assert sa.ACTION_DISPLAY['sell'] == '跌破长期线'
    assert sa.ACTION_DISPLAY['reduce'] == '跌破短期线、趋势走弱'
    assert '60 日线' in sa.ACTION_EXPLAINS['sell']


def test_strategy_names_are_not_hardcoded():
    """策略名取自注册表，不硬编码——多策略上线后硬编码会把消息写成第一个策略的名字。"""
    names = sa.strategy_names(None)
    assert names.get('trend_following') == '趋势跟踪'


def test_dedup_key_fits_column_width():
    """`dedup_key` 列宽 120：`strategy_signal`(15)+symbol(32)+code(48)+day(10)+3 = 108。"""
    # `strategy_signal`(15) + ':' + symbol(32) + ':' + code(48) + ':' + '2026-12-01'(10)
    longest = len(sa.SOURCE_TYPE) + 1 + 32 + 1 + 48 + 1 + len('2026-12-01')
    assert longest == 108
    assert longest <= 120


def test_as_of_falls_back_to_run_day():
    """`signal.as_of` 缺失 ⇒ 用运行日（写快照与正文），不留下空日期。"""
    assert sa._as_date(None, D1) == D1
    assert sa._as_date('', D1) == D1
    assert sa._as_date('2026-11-20', D1) == D0


# ── 多策略文案（策略 × 动作）──────────────────────────────────────────────


def test_value_investing_message_uses_valuation_basis_and_copy():
    """价值投资消息用估值口径 + 策略文案，不继承趋势策略的「净值跌破均线」。"""
    title, body = sa.build_signal_message(
        name='沪深300ETF',
        symbol='510300',
        strategy_name='价值投资',
        from_action='hold',
        to_action='reduce',
        as_of=D1,
        facts=sa._metric_facts('value_investing', {'pe': 12.345, 'pe_percentile': 72.34}),
        strategy_code='value_investing',
    )
    assert title == '价值投资：沪深300ETF 估值处于高分位'
    assert '按 2026-11-28 的估值（PE 12.35，分位 72.3%）' in body
    assert '由「估值处于中间分位」变为「估值处于高分位」' in body
    assert '指数 PE 分位不低于 70%' in body
    assert '净值跌破' not in body
    assert '不是买卖建议' in body
    assert len(title) <= 120 and len(body) <= 500


def test_unknown_strategy_code_falls_back_to_contract_word_not_trend_copy():
    """未知策略不借用趋势策略文案（避免张冠李戴），退回契约词、无解释。"""
    assert sa._display('reduce', 'no_such_strategy') == '减仓区间'
    assert sa._explain('reduce', 'no_such_strategy') == ''
    title, body = sa.build_signal_message(
        name='沪深300',
        symbol='000300',
        strategy_name='新策略',
        from_action='hold',
        to_action='reduce',
        as_of=D1,
        strategy_code='no_such_strategy',
    )
    assert title == '新策略：沪深300 减仓区间'
    assert '跌破短期线' not in body


def test_metric_facts_value_investing_tolerates_missing_pe():
    assert sa._metric_facts('value_investing', {'pe': 12.3, 'pe_percentile': 20.0}) == '（PE 12.30，分位 20.0%）'
    assert sa._metric_facts('value_investing', {'pe_percentile': 20.0}) == '（分位 20.0%）'
    assert sa._metric_facts('value_investing', {'pe': 12.3}) == '（PE 12.30）'
    assert sa._metric_facts('value_investing', {'pe': True, 'pe_percentile': None}) == ''
    assert sa._metric_facts('value_investing', None) == ''
