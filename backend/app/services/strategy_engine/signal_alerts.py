# -*- coding: utf-8 -*-
"""策略状态跃迁的站内提醒（#2225 P1）：跃迁 → 通知候选 → `emit_many` + 快照 upsert。

WHY 与 `diagnosis.py` / `signal_state.py` 分家
    - `diagnosis.py` 只「算」：无状态、只读、不落库；
    - `signal_state.py` 只「记」：快照读写 + 跃迁判定纯函数；
    - 本模块只「说」：措辞、去重键、通知候选，以及把上面两者串成一次扫描。

**复用 `diagnose_holdings()`，不重写规则。** 这是「通知与页面永不分叉」的唯一保证：
若各写一套，界面上是 reduce、消息里是 sell 只是时间问题（设计 §4 补充说明）。

口径契约
    1. **只在跃迁那天说一句**：`reduce` 持续 10 天仍然只有 1 条；状态没变就不再提。
    2. **措辞只陈述事实**：「按 D 的净值判定，由『持有区间』变为『减仓区间』」。
       全链路禁止「建议买入 / 建议卖出 / 应该买 / 应该卖 / 赶紧」类祈使表达；
       正文固定含「这是规则触发的状态变化，不是买卖建议」。
    3. **一个标的两个策略 = 两条提醒**：`source_key = f'{symbol}:{strategy_code}'`，
       共用 `symbol` 会让第二个策略的消息被按日去重静默吞掉（验收 3）。
    4. **先写消息、后推快照**：任一步失败整体回滚 ⇒ 快照仍是旧值 ⇒ 下一轮重算仍会
       重新产生同一次跃迁（同日仍只有一条）。反过来若先推快照，中途 `commit()` 就会
       让这次跃迁永久消失（设计 §2.3）。
    5. **只 flush，绝不 commit**：请求路径由 `teardown_request_session` 提交，
       调度路径由 job 逐家庭提交。

去重键长度（`notifications.dedup_key` 列宽 120）
    `strategy_signal`(15) + `:` + symbol(32) + `:` + strategy_code(48) + `:` + `2026-12-01`(10)
    = 108 ≤ 120。若将来 `strategy_code` 真的超过 42 字符（108 - 15 - 32 - 10 - 3 = 48 的
    实际可用量），就得把 code 换成 `sha1(code)[:12]`——改之前先算一遍这个式子。
    另注：`source_key` 列宽 80，而 `symbol(32) + ':' + code(48) = 81` 理论上越界，
    现实里的 code 只有 `trend_following`(15) 这个量级；策略 code 变长时要同步加宽该列。
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Mapping, Sequence

from sqlalchemy.orm import Session

from app.core.notification_categories import NotificationCategory, NotificationSourceType
from app.core.time_utils import today_shanghai
from app.services.notification_service import build_dedup_key, emit_many
from app.services.strategy_engine.data_provider import DataProvider
from app.services.strategy_engine.diagnosis import diagnose_holdings, list_strategies
from app.services.strategy_engine.signal_state import (
    SKIP_SAME_AS_OF,
    SignalStateRow,
    TransitionDecision,
    apply_state_writes,
    decide_transition,
    load_state_rows,
)

SOURCE_TYPE = NotificationSourceType.STRATEGY_SIGNAL.value
#: 提醒级别：P1（消息盒，与配比偏离同档）。不占首页横栏（P0）——横栏会挤掉真正紧急的。
REMINDER_LEVEL = 'P1'
#: 动作 → 中性状态词。与前端 `diagnosisModel.ts` 的 `ACTION_LABELS` **必须逐字一致**
#: （跨语言契约测试 `test_signal_alerts_copy.py` 会读前端文件比对）。
ACTION_LABELS: dict[str, str] = {
    'buy': '买入区间',
    'hold': '持有区间',
    'reduce': '减仓区间',
    'sell': '离场区间',
    'watch': '观望',
}

#: 正文里固定的合规声明（PRD 5.2 逐字）。
_DISCLAIMER = '这是规则触发的状态变化，不是买卖建议；该状态持续期间不会重复提醒。'


def strategy_names(db: Session | None = None) -> dict[str, str]:
    """`{strategy_code: 策略名}`，取自 `diagnosis.list_strategies()`。

    不硬编码「趋势跟踪」：多策略上线后，硬编码的标题会把第二个策略的消息写成第一个
    策略的名字——一种不报错的错。`db` 参数当前不参与取数（策略清单来自注册表），
    保留它是为了让调用形状与设计文档一致，将来若策略名要读库不必改签名。
    """
    del db
    return {str(item['code']): str(item['name']) for item in list_strategies()}


def _label(action: str) -> str:
    """动作 → 状态词。未收录原样退回，不猜、不编。"""
    return ACTION_LABELS.get(action, action)


def _as_date(value: Any, fallback: date) -> date:
    """把 `signal.as_of` 解析成 `date`；缺失/脏值退回运行日。

    `as_of = signal.as_of or run_day` 是刻意口径（设计 §10-3）：写快照与正文用
    「用的哪一天的净值」，去重键用「今天跑的」。两者不同源，不要统一。

    `datetime` 必须先于 `date` 判断（前者是后者的子类）：直接把 `datetime` 落进
    一个 `Date` 列，SQLite 会静默存下带时间的串，之后 `last_as_of >= as_of` 的比较
    就会在两个 `datetime` 之间做，跨零点的判定从此不稳。
    """
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str) and value:
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            return fallback
    return fallback


def build_signal_message(
    *,
    name: str,
    symbol: str,
    strategy_name: str,
    from_action: str,
    to_action: str,
    as_of: date,
) -> tuple[str, str]:
    """产出 `(title, body)`。标题 ≤120 字、正文 ≤500 字（两列列宽）。

    措辞只陈述「规则把这只标的从哪个区间挪到了哪个区间」，不出现任何方向性动词。
    标的名可能为空（老持仓无名称）：退回 symbol，绝不拼出「（）：」这种残句。
    """
    display = name or symbol
    from_label = _label(from_action)
    to_label = _label(to_action)
    title = f'{strategy_name}：{display} 进入{to_label}'
    body = (
        f'按 {as_of.isoformat()} 的净值判定，「{display}（{symbol}）」在「{strategy_name}」规则下'
        f'由「{from_label}」变为「{to_label}」。{_DISCLAIMER}'
    )
    return title, body


def _candidate_for(
    *,
    item: Mapping[str, Any],
    signal: Mapping[str, Any],
    decision: TransitionDecision,
    from_action: str,
    strategy_names: Mapping[str, str],
    run_day: date,
) -> dict[str, Any]:
    """把一个「判定为要通知」的信号变成一条通知候选（纯拼装，不做判定）。"""
    symbol = str(item.get('symbol') or '')
    code = str(signal.get('strategy_code') or '')
    source_key = f'{symbol}:{code}'
    title, body = build_signal_message(
        name=str(item.get('name') or ''),
        symbol=symbol,
        strategy_name=strategy_names.get(code, code),
        from_action=from_action,
        to_action=decision.resolved_action,
        as_of=_as_date(signal.get('as_of'), run_day),
    )
    return {
        'level': REMINDER_LEVEL,
        'category': NotificationCategory.STRATEGY.value,
        'title': title,
        'body': body,
        'dedup_key': build_dedup_key(SOURCE_TYPE, source_key, run_day),
        'source_type': SOURCE_TYPE,
        'source_key': source_key,
    }


def collect_transitions(
    *,
    items: Sequence[Mapping[str, Any]],
    decisions: Mapping[tuple[str, str], TransitionDecision],
    states: Mapping[tuple[str, str], SignalStateRow],
    strategy_names: Mapping[str, str],
    run_day: date,
) -> list[dict[str, Any]]:
    """把「判定为要通知」的那些信号转成通知候选（不写库）。

    三个刻意的过滤：

    - `decision` 不存在 ⇒ 跳过：拿不到判定就不该凭空造一条消息；
    - `should_notify is False` ⇒ 跳过：这是绝大多数情况（持续状态 / 首次基线 / watch）；
    - 同一 `dedup_key` 只留第一条：多账户持同一标的会产出两条一模一样的键，
      一起塞进 `emit_many` 会撞 `uq_notification_family_dedup` 把整批 rollback。

    `from_action` 取快照旧值经 `ACTION_LABELS` 翻译；旧值缺失时**不造**这条消息
    （没有「由 X 变为 Y」就不该硬拼一个出来），那种情况 `decide_transition`
    已经判成「首次」，本来也走不到这里。
    """
    candidates: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in items:
        symbol = str(item.get('symbol') or '')
        for signal in item.get('signals') or []:
            key = (symbol, str(signal.get('strategy_code') or ''))
            decision = decisions.get(key)
            from_action = states[key].last_action if key in states else None
            if not symbol or not key[1] or decision is None or not decision.should_notify or from_action is None:
                continue
            candidate = _candidate_for(
                item=item,
                signal=signal,
                decision=decision,
                from_action=from_action,
                strategy_names=strategy_names,
                run_day=run_day,
            )
            if candidate['dedup_key'] in seen:
                continue
            seen.add(candidate['dedup_key'])
            candidates.append(candidate)
    return candidates


def _signal_keys(items: Sequence[Mapping[str, Any]]) -> list[tuple[str, str]]:
    """枚举本轮要判定的 `(symbol, strategy_code)` 键（供一次批量读快照）。"""
    keys: list[tuple[str, str]] = []
    for item in items:
        symbol = str(item.get('symbol') or '')
        if not symbol:
            continue
        for signal in item.get('signals') or []:
            code = str(signal.get('strategy_code') or '')
            if code:
                keys.append((symbol, code))
    return keys


def _decide_all(
    items: Sequence[Mapping[str, Any]],
    states: Mapping[tuple[str, str], SignalStateRow],
    run_day: date,
) -> tuple[dict[tuple[str, str], TransitionDecision], list[dict[str, Any]], int]:
    """对每个信号跑一次 `decide_transition`，返回（判定表、待写入列表、同净值跳过数）。

    判定与写库分离：判定是纯函数，写库在拿到通知结果之后（顺序不可换，见模块头第 4 条）。
    """
    decisions: dict[tuple[str, str], TransitionDecision] = {}
    writes: list[dict[str, Any]] = []
    skipped_same_asof = 0
    for item in items:
        symbol = str(item.get('symbol') or '')
        if not symbol:
            continue
        for signal in item.get('signals') or []:
            code = str(signal.get('strategy_code') or '')
            if not code:
                continue
            key = (symbol, code)
            as_of = _as_date(signal.get('as_of'), run_day)
            decision = decide_transition(
                prev=states.get(key),
                action=str(signal.get('action') or ''),
                as_of=as_of,
                run_day=run_day,
            )
            decisions[key] = decision
            if decision.skip_reason == SKIP_SAME_AS_OF:
                skipped_same_asof += 1
            if decision.write_state:
                writes.append(
                    {
                        'symbol': symbol,
                        'strategy_code': code,
                        'action': decision.resolved_action,
                        'changed_on': decision.changed_on,
                        'as_of': as_of,
                    }
                )
    return decisions, writes, skipped_same_asof


def refresh_signal_alerts(
    db: Session,
    family_id: int,
    *,
    data: dict[str, Any] | None = None,
    run_day: date | None = None,
) -> dict[str, int]:
    """跑一次跃迁扫描：读快照 → 判跃迁 → 写通知（flush）→ 推快照（flush）。

    返回 `{'created': int, 'skipped_same_asof': int, 'states_written': int}`：

    - `created` 只数**真正新建**的通知（被 `dedup_key` 吞掉的不计）；
    - `skipped_same_asof` 是「同一份净值、本轮不重复判定」的条数（幂等第一层）；
    - `states_written` 与 `created` 对照即可分辨「写了通知没推快照」与
      「推了快照没写通知」这类排障问题（设计 §3.2 读路径 3）。

    `data` 传入时复用调用方刚算好的诊断结果（请求路径一次诊断同时服务配比段与信号段）；
    不传则内部调 `diagnose_holdings()`（不传 `strategy_codes` ⇒ 全部可运行策略，
    与页面同源）。空持仓直接返回全 0，不重复查 holdings。
    """
    day = run_day or today_shanghai()
    if data is None:
        data = diagnose_holdings(DataProvider(db), family_id)
    items = data.get('items') or []
    if not items:
        return {'created': 0, 'skipped_same_asof': 0, 'states_written': 0}

    # 一次批量读：ORM 行既供判定（转 dataclass）也供写入（原地改，不再逐行查）
    rows = load_state_rows(db, family_id, _signal_keys(items))
    states = {
        key: SignalStateRow(
            symbol=row.symbol,
            strategy_code=row.strategy_code,
            last_action=row.last_action,
            changed_on=row.changed_on,
            last_as_of=row.last_as_of,
        )
        for key, row in rows.items()
    }

    decisions, writes, skipped_same_asof = _decide_all(items, states, day)
    candidates = collect_transitions(
        items=items,
        decisions=decisions,
        states=states,
        strategy_names=strategy_names(db),
        run_day=day,
    )
    # 顺序不可换：先消息、后快照（设计 §2.3）。emit_many 与本函数都只 flush。
    created = emit_many(db, family_id, candidates)
    states_written = apply_state_writes(db, family_id, writes, rows=rows)
    return {'created': created, 'skipped_same_asof': skipped_same_asof, 'states_written': states_written}
